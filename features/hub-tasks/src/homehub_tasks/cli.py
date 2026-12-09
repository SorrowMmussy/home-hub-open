"""Command line for agents: sync a ``roadmap.yaml`` and report progress on it.

    python -m homehub_tasks roadmap sync roadmap.yaml
    python -m homehub_tasks roadmap tick my-project AC-07 AC-08 --by "lane t1" --link <url>

The token comes from the environment (``HUB_AGENT_TOKEN``) and is never printed. The Hub address is
``HUB_URL`` (default ``http://127.0.0.1:8100``). Exit code 0 = done, 1 = the Hub said no,
2 = bad arguments, file or environment.
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import yaml
from pydantic import ValidationError

from homehub_tasks.auth import ENV_VAR
from homehub_tasks.media import MAX_MEDIA_BYTES
from homehub_tasks.roadmaps.schemas import SLUG_PATTERN, SyncBody

DEFAULT_URL = "http://127.0.0.1:8100"
API = "/api/agent/tasks/roadmaps"
TIMEOUT = 30
MAX_IMAGE_BYTES = 2 * 1024 * 1024

# (method, url, headers, body) -> (status, response body)
Transport = Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]]


class CliError(Exception):
    """A message for the user and the exit code to end with."""

    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


def _urllib_transport(
    method: str, url: str, headers: dict[str, str], body: bytes | None
) -> tuple[int, bytes]:
    if urlsplit(url).scheme not in ("http", "https"):
        raise CliError(f"HUB_URL must start with http:// or https:// (got {url!r})")
    request = urllib.request.Request(url, data=body, headers=headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise CliError(f"could not reach the Hub at {url}: {error}", code=1) from None


class Hub:
    def __init__(self, env: Mapping[str, str], transport: Transport) -> None:
        self.base = env.get("HUB_URL", "").strip().rstrip("/") or DEFAULT_URL
        self.token = env.get(ENV_VAR, "").strip()
        if not self.token:
            raise CliError(f"{ENV_VAR} is not set")
        self.transport = transport

    def call(
        self,
        method: str,
        path: str,
        body: object = None,
        *,
        raw: bytes | None = None,
        query: Mapping[str, str | None] | None = None,
    ) -> tuple[int, Any]:
        url = f"{self.base}{API}{path}"
        params = {k: v for k, v in (query or {}).items() if v}
        if params:
            url += "?" + urlencode(params)
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        data = raw
        if raw is not None:
            headers["Content-Type"] = "application/octet-stream"
        elif body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        status, payload = self.transport(method, url, headers, data)
        try:
            parsed = json.loads(payload) if payload else None
        except ValueError:
            parsed = None
        if status >= 400:
            raise CliError(f"the Hub answered {status}: {_detail(parsed)}", code=1)
        return status, parsed


def _detail(parsed: object) -> str:
    detail = parsed.get("detail") if isinstance(parsed, dict) else None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        lines = []
        for entry in detail:
            if isinstance(entry, dict):
                where = ".".join(str(p) for p in entry.get("loc", ()) if p != "body")
                lines.append(f"{where}: {entry.get('msg')}" if where else str(entry.get("msg")))
        if lines:
            return "; ".join(lines)
    return "no details"


def _seg(value: str) -> str:
    return quote(value, safe="")


# --------------------------------------------------------------------------- the roadmap file


def load_roadmap(path: Path) -> tuple[str, SyncBody]:
    """Read and check a roadmap file. Returns the project slug and the body to send."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise CliError(f"cannot read {path}: {error.strerror or error}") from None
    except yaml.YAMLError as error:
        raise CliError(f"{path} is not valid YAML: {error}") from None
    if not isinstance(data, dict):
        raise CliError(f"{path}: expected a mapping with project, name and milestones")
    slug = data.pop("project", None)
    if not isinstance(slug, str) or not _is_slug(slug):
        raise CliError(f"{path}: 'project' must be a slug like my-project (a-z, 0-9, dashes)")
    try:
        return slug, SyncBody.model_validate(data)
    except ValidationError as error:
        lines = [
            f"  {'.'.join(str(p) for p in e['loc']) or '(file)'}: {e['msg']}"
            for e in error.errors()
        ]
        raise CliError(f"{path} does not match the roadmap schema:\n" + "\n".join(lines)) from None


def _is_slug(value: str) -> bool:
    return len(value) <= 40 and re.fullmatch(SLUG_PATTERN, value) is not None


def _count(label: str, counts: Mapping[str, int]) -> str | None:
    marks = (("added", "+"), ("updated", "~"), ("removed", "-"), ("restored", "^"))
    bits = [f"{mark}{counts[name]}" for name, mark in marks if counts.get(name)]
    return f"{label} {' '.join(bits)}" if bits else None


def describe_sync(result: Mapping[str, Any]) -> str:
    slug = result["slug"]
    if result["created"]:
        return (
            f"{slug}: created ({result['milestones']['added']} milestones, "
            f"{result['parts']['added']} parts, {result['items']['added']} items)"
        )
    if not result["changed"]:
        return f"{slug}: no changes"
    bits = [
        _count("milestones", result["milestones"]),
        _count("parts", result["parts"]),
        _count("items", result["items"]),
        f"ticks {result['ticked']}" if result.get("ticked") else None,
    ]
    shown = ", ".join(b for b in bits if b) or "state"
    return f"{slug}: updated ({shown}; + added, ~ changed, - removed, ^ restored)"


# --------------------------------------------------------------------------- commands


def _sync(args: argparse.Namespace, hub: Callable[[], Hub], out: Callable[[str], None]) -> None:
    slug, body = load_roadmap(Path(args.file))
    payload = body.model_dump(mode="json", exclude_unset=True)
    if args.dry_run:
        items = sum(len(p.items) for m in body.milestones for p in m.parts)
        parts = sum(len(m.parts) for m in body.milestones)
        size = f"{len(body.milestones)} milestones, {parts} parts, {items} items"
        out(f"{slug}: file is valid ({size})")
        return
    _, result = hub().call("PUT", f"/{_seg(slug)}", payload)
    out(describe_sync(result))


def _tick(args: argparse.Namespace, hub: Callable[[], Hub], out: Callable[[str], None]) -> None:
    action = "items:reopen" if args.command == "reopen" else "items:done"
    body: dict[str, object] = {"keys": args.keys}
    if args.by:
        body["by"] = args.by
    if getattr(args, "link", None):
        body["link"] = args.link
    _, result = hub().call("POST", f"/{_seg(args.slug)}/{action}", body)
    verb = "reopened" if args.command == "reopen" else "done"
    changed = ", ".join(result["changed"]) or "nothing"
    line = f"{args.slug}: {verb} {changed}"
    if result["unchanged"]:
        line += f" (already so: {', '.join(result['unchanged'])})"
    out(line)


def _next(args: argparse.Namespace, hub: Callable[[], Hub], out: Callable[[str], None]) -> None:
    body: dict[str, object] = {"next": args.text or None}
    if args.by:
        body["by"] = args.by
    hub().call("PATCH", f"/{_seg(args.slug)}", body)
    out(f"{args.slug}: next = {args.text or '(cleared)'}")


def _part(args: argparse.Namespace, hub: Callable[[], Hub], out: Callable[[str], None]) -> None:
    body: dict[str, object] = {}
    if args.status:
        body["status"] = None if args.status == "auto" else args.status
    for name in ("waiting_on", "note", "lane", "lane_state", "proof", "by"):
        value = getattr(args, name)
        if value is not None:
            body[name] = value or None
    if not set(body) - {"by"}:
        raise CliError("nothing to change: give --status, --waiting-on, --note, --lane or --proof")
    hub().call("PATCH", f"/{_seg(args.slug)}/parts/{_seg(args.key)}", body)
    out(f"{args.slug}: part {args.key} updated")


def _exit(args: argparse.Namespace, hub: Callable[[], Hub], out: Callable[[str], None]) -> None:
    body: dict[str, object] = {"exit_met": args.date or True}
    if args.undo:
        body = {"exit_met": False}
    if args.proof:
        body["proof"] = args.proof
    if args.by:
        body["by"] = args.by
    hub().call("PATCH", f"/{_seg(args.slug)}/milestones/{_seg(args.code)}", body)
    out(f"{args.slug}: milestone {args.code} exit {'cleared' if args.undo else 'met'}")


def _shot(args: argparse.Namespace, hub: Callable[[], Hub], out: Callable[[str], None]) -> None:
    path = Path(args.image)
    try:
        data = path.read_bytes()
    except OSError as error:
        raise CliError(f"cannot read {path}: {error.strerror or error}") from None
    if len(data) > MAX_IMAGE_BYTES:
        raise CliError(f"{path} is larger than 2 MB: compress it first")
    group = "parts" if args.kind == "part" else "milestones"
    _, image = hub().call(
        "POST",
        f"/{_seg(args.slug)}/{group}/{_seg(args.key)}/proof-images",
        raw=data,
        query={"label": args.label, "by": args.by},
    )
    out(f"{args.slug}: proof image {image['id']} on {args.kind} {args.key} (kept 30 days)")


def _ask(args: argparse.Namespace, hub: Callable[[], Hub], out: Callable[[str], None]) -> None:
    body: dict[str, object] = {
        "question": args.question,
        "options": args.option,
        "default": args.default,
    }
    for name in ("context", "meanwhile", "by", "chat_url", "part"):
        if getattr(args, name):
            body[name] = getattr(args, name)
    visual = _read_media(args.media) if args.media else None
    client = hub()
    path = f"/{_seg(args.slug)}/decisions/{_seg(args.key)}"
    status, _ = client.call("PUT", path, body)
    if visual is not None:
        client.call("PUT", f"{path}/media", raw=visual)
    # A wrapper script can send a notification when the line starts with "asked".
    out(f"{'asked' if status == 201 else 'unchanged'} {args.slug}/{args.key}: {args.question}")


def _read_media(name: str) -> bytes:
    path = Path(name)
    try:
        data = path.read_bytes()
    except OSError as error:
        raise CliError(f"cannot read {path}: {error.strerror or error}") from None
    if len(data) > MAX_MEDIA_BYTES:
        raise CliError(f"{path} is larger than 8 MB: make it shorter or smaller")
    return data


def _answers(args: argparse.Namespace, hub: Callable[[], Hub], out: Callable[[str], None]) -> None:
    client = hub()
    _, rows = client.call(
        "GET", "/decisions", query={"answered": "unseen", "project": args.project}
    )
    for row in rows:
        out(
            json.dumps(
                {k: row[k] for k in ("id", "project", "key", "question", "answer", "answered_at")}
            )
        )
    if args.mark_seen and rows:
        client.call("POST", "/decisions:seen", {"ids": [row["id"] for row in rows]})


COMMANDS: dict[str, Callable[[argparse.Namespace, Callable[[], Hub], Callable[[str], None]], None]]
COMMANDS = {
    "sync": _sync,
    "tick": _tick,
    "reopen": _tick,
    "next": _next,
    "part": _part,
    "exit": _exit,
    "shot": _shot,
    "ask": _ask,
    "answers": _answers,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m homehub_tasks",
        description="Report to the Hub's Tasks module. Needs HUB_AGENT_TOKEN; HUB_URL is optional.",
    )
    groups = parser.add_subparsers(dest="group", required=True)
    roadmap = groups.add_parser("roadmap", help="sync and update a project roadmap")
    sub = roadmap.add_subparsers(dest="command", required=True)

    def add(name: str, summary: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=summary, description=summary)

    def who(p: argparse.ArgumentParser) -> None:
        p.add_argument("--by", help='who did it, for the history (for example "lane t1")')

    p = add(
        "sync",
        "Push a roadmap.yaml: creates or updates by slug and key, never duplicates. "
        "Optional 'needs: [key, ...]' on a part (other part keys) or a milestone (milestone "
        "codes) says what must be done first; unknown keys and circles are refused.",
    )
    p.add_argument("file")
    p.add_argument("--dry-run", action="store_true", help="check the file only, send nothing")

    p = add("tick", "Mark items done.")
    p.add_argument("slug")
    p.add_argument("keys", nargs="+", metavar="KEY")
    p.add_argument("--link", help="commit, pull request or lane link")
    who(p)

    p = add("reopen", "Undo a tick.")
    p.add_argument("slug")
    p.add_argument("keys", nargs="+", metavar="KEY")
    who(p)

    p = add("next", 'Set the "Next:" line of a project (empty text clears it).')
    p.add_argument("slug")
    p.add_argument("text")
    who(p)

    p = add("part", "Set a part's status, lane or proof.")
    p.add_argument("slug")
    p.add_argument("key")
    p.add_argument("--status", choices=["idle", "in_progress", "stuck", "done", "auto"])
    p.add_argument("--waiting-on", help="required with --status stuck: who or what it waits for")
    p.add_argument("--note", help="one line: what is left")
    p.add_argument("--lane")
    p.add_argument("--lane-state", choices=["checked", "running", "queued"])
    p.add_argument("--proof", help='one line with real numbers, for example "58 tests pass"')
    who(p)

    p = add("exit", "Mark a milestone's exit as met. Needs proof.")
    p.add_argument("slug")
    p.add_argument("code")
    p.add_argument("--proof", help='one line with real numbers, for example "58 tests pass"')
    p.add_argument("--date", help="YYYY-MM-DD (default: now)")
    p.add_argument("--undo", action="store_true", help="clear the exit instead")
    who(p)

    p = add("shot", "Attach a proof screenshot (PNG, JPEG or WebP, up to 2 MB, kept 30 days).")
    p.add_argument("slug")
    p.add_argument("kind", choices=["part", "milestone"])
    p.add_argument("key", help="part key or milestone code")
    p.add_argument("image")
    p.add_argument("--label", help="for example light or dark")
    who(p)

    p = add("ask", 'Ask the owner a decision ("Needs you").')
    p.add_argument("slug")
    p.add_argument("key")
    p.add_argument("--question", required=True)
    p.add_argument("--option", action="append", required=True, help="2 to 4 times")
    p.add_argument("--default", type=int, default=0, help="index of the default option (0 = first)")
    p.add_argument("--meanwhile", help="what the agents do until it is answered")
    p.add_argument("--context", help="one line of background")
    p.add_argument(
        "--chat", dest="chat_url", help="link to the chat that asks (https://claude.ai/…)"
    )
    p.add_argument("--media", help="picture or ≤30 s video that shows the question (≤ 8 MB)")
    p.add_argument(
        "--part", help="key of the part that waits for the answer (it shows as blocked until then)"
    )
    who(p)

    p = add(
        "answers", "Print the owner's answers that agents have not read yet, one JSON per line."
    )
    p.add_argument("--project", help="only this project (slug)")
    p.add_argument("--mark-seen", action="store_true", help="mark them as read afterwards")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    transport: Transport | None = None,
    out: Callable[[str], None] = print,
) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return int(stop.code or 0)
    environment = os.environ if env is None else env

    def hub() -> Hub:
        return Hub(environment, transport or _urllib_transport)

    try:
        COMMANDS[args.command](args, hub, out)
    except CliError as error:
        print(f"roadmap {args.command}: {error}", file=sys.stderr)
        return error.code
    return 0
