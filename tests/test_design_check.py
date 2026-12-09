"""The design check as a module's gate calls it.

Every module carries a small pytest that runs core's checker on its own checkout with ``--root``.
This proves that path once, on a made-up module, and guards core's own baseline: it stays empty.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1]
WEB = CORE / "web"

# Two findings of the rule ``token-opacity``: a colour token with an opacity of its own.
BAD = 'export const Chip = () => <div className="bg-fg/[0.07] text-fg/60">x</div>\n'
GOOD = 'export const Chip = () => <div className="bg-hover text-fg-3">x</div>\n'
EMPTY_BASELINE = '{ "version": 1, "allowed": {} }\n'


def _node() -> str | None:
    """Node that runs TypeScript files as they are, with core's web packages installed."""
    node = shutil.which("node")
    if node is None or not (WEB / "node_modules" / "typescript").is_dir():
        return None
    probe = subprocess.run(  # noqa: S603
        [node, "-e", "process.exit(process.features.typescript ? 0 : 1)"],
        capture_output=True,
        timeout=60,
        check=False,
    )
    return node if probe.returncode == 0 else None


def _check(module: Path) -> subprocess.CompletedProcess[str]:
    node = _node()
    if node is None:
        pytest.skip("node that runs TypeScript, or web/node_modules, was not found")
    return subprocess.run(  # noqa: S603
        [node, "scripts/design-check.ts", "--scope", "budget", "--root", str(module)],
        cwd=WEB,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.fixture
def module(tmp_path: Path) -> Path:
    (tmp_path / "ui").mkdir()
    return tmp_path


def test_a_module_without_a_baseline_is_only_reported(module: Path) -> None:
    (module / "ui" / "chip.tsx").write_text(BAD)
    result = _check(module)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "token-opacity" in result.stdout
    assert "ui/chip.tsx:1" in result.stdout
    assert "Report only" in result.stdout


def test_a_module_with_an_empty_baseline_fails_on_any_finding(module: Path) -> None:
    (module / "ui" / "chip.tsx").write_text(BAD)
    (module / "design-check.baseline.json").write_text(EMPTY_BASELINE)
    result = _check(module)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "ui/chip.tsx:1" in result.stdout
    assert "FAIL" in result.stdout


def test_a_clean_module_with_an_empty_baseline_passes(module: Path) -> None:
    (module / "ui" / "chip.tsx").write_text(GOOD)
    (module / "design-check.baseline.json").write_text(EMPTY_BASELINE)
    result = _check(module)
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_check_reads_the_given_folder_not_the_module_inside_core(module: Path) -> None:
    """``--root`` is what lets a module check its own checkout: nothing under features/ is read."""
    (module / "ui" / "only-here.tsx").write_text(BAD)
    result = _check(module)
    assert "ui/only-here.tsx:1" in result.stdout
    assert "2 findings in 1 files" in result.stdout


def test_core_is_enforced_and_its_baseline_stays_empty() -> None:
    """Nobody adds numbers to core's baseline to get a gate through: core must be clean."""
    baseline = json.loads((WEB / "design-check.baseline.json").read_text())
    assert baseline == {"version": 1, "allowed": {}}
    lint = json.loads((WEB / "package.json").read_text())["scripts"]["lint"]
    assert "pnpm design-check" in lint
