"""Rounding, display amounts, ISO weeks and the Lithuanian collation key."""

import math
import re
import unicodedata
from datetime import date, timedelta

LT_ALPHABET = "aąbcčdeęėfghiįyjklmnoprsštuųūvzž"
_LT_INDEX = {ch: i for i, ch in enumerate(LT_ALPHABET)}
WEEK_RE = re.compile(r"([0-9]{4})-W([0-9]{2})")
YEARS = range(2000, 2101)  # every date the app accepts (week keys, logs, workouts)
TO_TASTE_IDS = frozenset({"salt", "black-pepper"})
EPS = 1e-9


def round_to(x: float, step: float) -> float:
    """Half up to a multiple of ``step``."""
    return step * math.floor(x / step + 0.5 + EPS)


def floor_to(x: float, step: float) -> float:
    return step * math.floor(x / step + EPS)


def ceil_to(x: float, step: float) -> float:
    return step * math.ceil(x / step - EPS)


def q(x: float) -> float:
    """Round engine floats to 1e-9 before comparisons, so ties are stable across platforms."""
    return round(x, 9)


def display_amount(amount: float, unit: str) -> float:
    """Scaled recipe amount rounded for display (and for counting: what you see is counted).

    g/ml: < 10 -> 1; 10-100 -> 5; 100-1000 -> 10; > 1000 -> 50. pcs: whole, half up, min 1.
    """
    if amount <= 0:
        return 0.0
    if unit == "pcs":
        return max(1.0, round_to(amount, 1))
    if amount < 10:
        return max(1.0, round_to(amount, 1))
    if amount < 100:
        return round_to(amount, 5)
    if amount <= 1000:
        return round_to(amount, 10)
    return round_to(amount, 50)


def _num(x: float) -> str:
    text = f"{x:.1f}"
    return text[:-2] if text.endswith(".0") else text


def format_amount(amount: float, unit: str, ingredient_id: str = "") -> str:
    """ "850 g", "1.2 kg", "250 ml", "1.5 l", "3 pcs", "to taste" (salt, pepper <= 3 g)."""
    if ingredient_id in TO_TASTE_IDS and amount <= 3:
        return "to taste"
    if unit == "pcs":
        n = int(amount)
        return f"{n} pc" if n == 1 else f"{n} pcs"
    big = {"g": "kg", "ml": "l"}[unit]
    if amount >= 1000:
        return f"{_num(amount / 1000)} {big}"
    return f"{round(amount)} {unit}"


def pack_label(amount: float, unit: str) -> str:
    return format_amount(amount, unit)


def lt_key(text: str) -> tuple[int, ...]:
    """Sort key in Lithuanian alphabetical order (a ą b c č ... y after į, ž last).

    Spaces first, then digits, then letters; letters outside the alphabet (q, w, x, ö) sort as
    their base letter when it has one, else after ž.
    """
    key: list[int] = []
    for ch in text.lower():
        if ch in _LT_INDEX:
            key.append(_LT_INDEX[ch] + 20)
        elif ch.isspace():
            key.append(0)
        elif ch.isdigit():
            key.append(2 + int(ch))
        else:
            base = fold(ch)
            key.append(_LT_INDEX[base] + 20 if base in _LT_INDEX else 100 + ord(ch))
    return tuple(key)


def fold(text: str) -> str:
    """Accent-insensitive form for search ("ž" -> "z", "Ė" -> "e")."""
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in norm if not unicodedata.combining(c))


def iso_week(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def parse_week(week: str) -> date:
    """Monday of an ISO week ``YYYY-Www``; ValueError if malformed."""
    m = WEEK_RE.fullmatch(week)
    if not m or int(m.group(1)) not in YEARS:
        raise ValueError(f"bad week {week!r}")
    return date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)


def week_days(week: str) -> list[date]:
    monday = parse_week(week)
    return [monday + timedelta(days=i) for i in range(7)]


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())
