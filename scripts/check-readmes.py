#!/usr/bin/env python3
"""Check the Hub's READMEs: ``python3 scripts/check-readmes.py [HUB_FOLDER]``. Exits 1 on a problem.

- Every ``features/<folder>/`` has a README.md with the widget headings, and its "Add it to your
  Hub" part clones the widget's own repo into ``features/<folder>``.
- A widget README must read the same in the Hub and in the widget's own repo: its relative links
  stay inside its folder, and they point at files that exist. The main README's links must exist.
- The main README's widget table lists exactly the folders in ``features/``.

Only the standard library, so CI runs it with any Python 3.12.
"""

import re
import sys
from pathlib import Path, PurePosixPath

# The title line of a widget README, then the headings it must have.
TITLE = re.compile(r"^# \S.* — a Home Hub widget$")
HEADINGS = ("## Add it to your Hub", "## Develop", "## Licence")
# Folders whose repo is not named after them; the rest live in ``home-hub-<name>``.
REPOS = {"hub-hello": "home-hub-widget-template"}

FENCE = re.compile(r"^(```|~~~).*?^\1[ \t]*$", re.M | re.S)
INLINE_CODE = re.compile(r"`[^`\n]*`")
LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REF_LINK = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)", re.M)
HTML_LINK = re.compile(r"""<(?:a|img)\b[^>]*?\b(?:href|src)\s*=\s*["']([^"']+)["']""", re.I)
SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
TABLE_FOLDER = re.compile(r"\]\(\s*<?(?:\./)?features/([^/)#\s>]+)/?(?:README\.md)?\s*>?\)")


def repo_of(folder: str) -> str:
    return REPOS.get(folder, "home-hub-" + folder.removeprefix("hub-"))


def links(text: str) -> list[str]:
    """Every link target outside code: Markdown links and images, references, <a> and <img>."""
    prose = INLINE_CODE.sub("", FENCE.sub("", text))
    found = LINK.findall(prose) + REF_LINK.findall(prose) + HTML_LINK.findall(prose)
    return [t for t in found if not SCHEME.match(t) and not t.startswith("#")]


def check_links(readme: Path, root: Path, fence: Path) -> list[str]:
    """Relative links of ``readme`` must stay inside ``fence`` and name an existing file."""
    problems = []
    where = readme.relative_to(root).as_posix()
    for target in links(readme.read_text(encoding="utf-8")):
        path = target.split("#", 1)[0].split("?", 1)[0]
        if not path:
            continue
        if path.startswith("/"):
            problems.append(f"{where}: {target}: starts at the repo root; use a relative link")
            continue
        resolved = (readme.parent / PurePosixPath(path)).resolve()
        if not resolved.is_relative_to(fence.resolve()):
            problems.append(f"{where}: {target}: leaves the widget folder; use a full GitHub URL")
        elif not resolved.exists():
            problems.append(f"{where}: {target}: no such file")
    return problems


def section(text: str, heading: str) -> str:
    """The text under ``heading`` up to the next heading of the same or a higher level."""
    out: list[str] = []
    inside = in_code = False
    for line in text.splitlines():
        if line.startswith(("```", "~~~")):
            in_code = not in_code
        elif not in_code and line.startswith(("# ", "## ")):
            inside = line == heading
            continue
        if inside:
            out.append(line)
    return "\n".join(out)


def check_widget(folder: Path, root: Path) -> list[str]:
    readme = folder / "README.md"
    where = readme.relative_to(root).as_posix()
    if not readme.is_file():
        return [f"{where}: missing"]
    text = readme.read_text(encoding="utf-8")
    problems = []
    if not TITLE.match(text.split("\n", 1)[0]):
        problems.append(f"{where}: the first line must be '# <Name> — a Home Hub widget'")
    lines = set(text.splitlines())
    problems += [f"{where}: no '{h}' heading" for h in HEADINGS if h not in lines]
    repo = repo_of(folder.name)
    clone = re.compile(
        rf"git clone https://github\.com/[\w.-]+/{re.escape(repo)}(?:\.git)? "
        rf"features/{re.escape(folder.name)}/?(?:\s|$)"
    )
    if HEADINGS[0] in lines and not clone.search(section(text, HEADINGS[0])):
        problems.append(f"{where}: '{HEADINGS[0]}' must clone {repo} into features/{folder.name}")
    return problems + check_links(readme, root, folder)


def widget_folders(root: Path) -> list[Path]:
    features = root / "features"
    if not features.is_dir():
        return []
    return sorted(p for p in features.iterdir() if p.is_dir() and not p.name.startswith("."))


def check_main(root: Path, folders: list[Path]) -> list[str]:
    readme = root / "README.md"
    if not readme.is_file():
        return ["README.md: missing"]
    text = readme.read_text(encoding="utf-8")
    rows = [line for line in FENCE.sub("", text).splitlines() if line.lstrip().startswith("|")]
    listed: set[str] = set()
    for row in rows:
        first = row.strip().strip("|").split("|", 1)[0]
        listed.update(TABLE_FOLDER.findall(first))
    have = {p.name for p in folders}
    problems = [f"README.md: the widget table misses features/{n}" for n in sorted(have - listed)]
    problems += [
        f"README.md: the widget table lists features/{n}, which does not exist"
        for n in sorted(listed - have)
    ]
    return problems + check_links(readme, root, root)


def check(root: Path) -> list[str]:
    """Every problem found, one line each; an empty list means all READMEs are fine."""
    folders = widget_folders(root)
    problems = check_main(root, folders)
    for folder in folders:
        problems += check_widget(folder, root)
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else Path(__file__).resolve().parent.parent)
    problems = check(root)
    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"check-readmes: {len(widget_folders(root))} widgets, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
