"""Runs the Hub design check on this module's UI."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCOPE = "morning"


def _core() -> Path | None:
    candidates = [
        os.environ.get("HOMEHUB_CORE"),
        ROOT.parent.parent,  # this module inside core's features/
        ROOT.parent / "home-hub-core",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        web = Path(candidate) / "web"
        # The checker reads TypeScript with the `typescript` package,
        # so core's web packages must be installed.
        if (web / "scripts" / "design-check.ts").is_file() and (
            web / "node_modules" / "typescript"
        ).is_dir():
            return Path(candidate)
    return None


def test_design_check() -> None:
    core = _core()
    node = shutil.which("node")
    if core is None or node is None:
        pytest.skip(
            "home-hub-core with web/scripts/design-check.ts and its packages,"
            " or node, was not found"
        )
    # Fixed arguments: node runs core's own checker on this checkout.
    result = subprocess.run(  # noqa: S603
        [node, "scripts/design-check.ts", "--scope", SCOPE, "--root", str(ROOT)],
        cwd=core / "web",
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
