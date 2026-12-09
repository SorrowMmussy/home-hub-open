"""One set of level words on every screen.

The stored values stay ``new``, ``some`` and ``experienced``; people read Beginner, Intermediate
and Advanced. The words live in two tables, one per side: ``services/common.LEVEL_WORDS`` (the
bot, the API field ``experience_label``, later the mail) and ``ui/units.ts: LEVEL_WORDS`` (the
Hub). No screen writes its own.
"""

import re
from pathlib import Path

from homehub_fitness.bot import dialogs
from homehub_fitness.catalog.model import EXPERIENCES
from homehub_fitness.services.common import LEVEL_HELP, LEVEL_WORDS, level_word

ROOT = Path(__file__).resolve().parents[1]
# The words each screen wrote for itself before there was one table.
OLD_WORDS = (
    "'new to training'",
    "'some experience'",
    '("new", "New")',
    '("some", "Some")',
    '("experienced", "Experienced")',
    "label: 'New'",
    "label: 'Some'",
    "label: 'Experienced'",
)
WORD = re.compile(r"""["'](Beginner|Intermediate|Advanced)["']""")
TABLES = {"src/homehub_fitness/services/common.py", "ui/units.ts"}


def sources() -> dict[str, str]:
    """Every source file of the package and of the Hub's screens (their tests too)."""
    out: dict[str, str] = {}
    for folder, patterns in (("src", ("*.py",)), ("ui", ("*.ts", "*.tsx"))):
        for pattern in patterns:
            for path in sorted((ROOT / folder).rglob(pattern)):
                if "node_modules" not in path.parts:
                    out[path.relative_to(ROOT).as_posix()] = path.read_text(encoding="utf-8")
    return out


def test_level_words_are_the_same_everywhere() -> None:
    files = sources()
    assert len(files) > 100 and set(files) >= TABLES
    # 1. The old words are gone from src/ and ui/.
    left = [(name, old) for name, text in files.items() for old in OLD_WORDS if old in text]
    assert left == []
    # 2. One table per side, with the same three words for the same stored values.
    assert LEVEL_WORDS == {"new": "Beginner", "some": "Intermediate", "experienced": "Advanced"}
    assert tuple(LEVEL_WORDS) == EXPERIENCES == tuple(LEVEL_HELP)
    table = re.search(r"export const LEVEL_WORDS = \{([^}]*)\}", files["ui/units.ts"])
    assert table is not None
    ui_words = dict(re.findall(r"(\w+): '([^']+)'", table.group(1)))
    assert ui_words == LEVEL_WORDS
    # 3. Nothing else spells the words out: every other file goes through its side's table.
    # ``ui/fixtures.ts`` holds the API's own answers (``experience_label``, the level
    # suggestion's ``label``): the backend table's words, not a screen's.
    spelled = {name for name, text in files.items() if WORD.search(text)}
    assert spelled - TABLES - {"ui/units.test.ts", "ui/fixtures.ts"} == set()
    # 4. The bot's setup offers exactly the table.
    assert tuple(LEVEL_WORDS.items()) == dialogs.EXPERIENCE
    assert [level_word(e) for e in EXPERIENCES] == ["Beginner", "Intermediate", "Advanced"]
    assert level_word(None) == "" and level_word("else") == "else"
