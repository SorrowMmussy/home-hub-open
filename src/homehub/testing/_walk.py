"""Helpers shared by the kit: path templates, answers, short value-free diffs.

Nothing here prints a row value. Messages carry route names, table names, JSON paths made of
field names, and counts only.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from httpx import Response

Route = tuple[str, str]
SAFE = frozenset({"GET", "HEAD", "OPTIONS"})
_PARAM = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::([A-Za-z_]+))?\}")
_FIELD = re.compile(r"^[a-z_][a-z0-9_]{0,40}$")


def name(route: Route) -> str:
    return f"{route[0]} {route[1]}"


def params_of(path: str) -> list[str]:
    """The path parameter names of a route template, in order."""
    return [m.group(1) for m in _PARAM.finditer(path)]


def fill(path: str, values: Mapping[str, Any]) -> str:
    """The template with every ``{name}`` replaced by ``values[name]``, URL-quoted."""

    def one(m: re.Match[str]) -> str:
        safe = "/" if m.group(2) == "path" else ""
        return quote(str(values[m.group(1)]), safe=safe)

    return _PARAM.sub(one, path)


def fail(title: str, lines: Iterable[str], limit: int = 20) -> AssertionError:
    items = list(lines)
    shown = [f"  - {line}" for line in items[:limit]]
    if len(items) > limit:
        shown.append(f"  ... and {len(items) - limit} more")
    return AssertionError("\n".join([title, *shown]))


def decode(response: Response) -> Any:
    """JSON when the answer is JSON, else the text, else the SHA-256 of the bytes."""
    ctype = response.headers.get("content-type", "")
    if "json" in ctype:
        try:
            return response.json()
        except ValueError:
            pass
    if ctype.startswith("text/"):
        return response.text
    return "sha256:" + hashlib.sha256(response.content).hexdigest()


def json_or_none(response: Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def call(
    client: TestClient,
    route: Route,
    values: Mapping[str, Any],
    *,
    body: Any = None,
    query: Mapping[str, Any] | None = None,
) -> Response:
    method, path = route
    kwargs: dict[str, Any] = {}
    if query:
        kwargs["params"] = dict(query)
    if body is not None:
        kwargs["json"] = body
    response: Response = client.request(method, fill(path, values), **kwargs)
    return response


def diff(a: Any, b: Any, path: str = "$") -> str:
    """Where two answers first differ, without their values."""
    if type(a) is not type(b):
        return f"{path}: {type(a).__name__} != {type(b).__name__}"
    if isinstance(a, dict):
        if a.keys() != b.keys():
            return f"{path}: {len(a)} keys != {len(b)} keys"
        for i, key in enumerate(a):
            if a[key] != b[key]:
                label = key if isinstance(key, str) and _FIELD.match(key) else f"<key #{i}>"
                return diff(a[key], b[key], f"{path}.{label}")
    if isinstance(a, list | tuple):
        if len(a) != len(b):
            return f"{path}: {len(a)} items != {len(b)} items"
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            if x != y:
                return diff(x, y, f"{path}[{i}]")
    return f"{path}: value differs"


def contains(value: Any, marker: str) -> bool:
    """True when ``marker`` occurs in any string or bytes inside ``value``."""
    if isinstance(value, str):
        return marker in value
    if isinstance(value, bytes | bytearray | memoryview):
        return marker.encode() in bytes(value)
    if isinstance(value, Mapping):
        return any(contains(k, marker) or contains(v, marker) for k, v in value.items())
    if isinstance(value, list | tuple | set | frozenset):
        return any(contains(v, marker) for v in value)
    return False


def _count(rows: Any) -> object:
    return len(rows) if isinstance(rows, list | tuple) else "?"


def snapshot_changes(before: Any, after: Any) -> list[str]:
    """Table names and row counts of what changed between two snapshots."""
    if isinstance(before, Mapping) and isinstance(after, Mapping):
        lines = []
        for table in sorted({*before, *after}, key=str):
            old, new = before.get(table), after.get(table)
            if old != new:
                lines.append(f"{table}: {_count(old)} rows before, {_count(new)} after")
        return lines
    return [] if before == after else ["the snapshot changed"]


Answers = dict[Route, tuple[int, Any]]
Scrub = Callable[[Any], Any]
