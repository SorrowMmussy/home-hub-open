"""Message text to log items, with no AI.

A message is a log only if every non-empty line parses and is fully consumed: one item per line,
at most 12 lines. Anything unclear becomes a question (``Ask``) or nothing (``NoMatch``); the
grammar never guesses. Pure: no database, clock, network or Telegram types.

    journal   journal: slept badly · j knee hurts · dienoraštis: gerai
    weight    82.4 kg · 82,4kg · weight 82.4 · svoris: 82,4
    lift      <exercise> <group> { , ; + <group> }
      loaded      100x5 · 100x5x3 · 140 3x5 · 3x5 @ 140 · 3x5x140 · 225lb x 5
      bodyweight  3x8 · 8,8,6 · 12            (assisted machines too, as in the Hub's logger)
      timed       60s · 3x45s · 1:30 · 3x1:30  (no weight, as in the Hub's logger)

Number rules (they settle the unclear cases):
- ``A x B`` on a loaded exercise is weight × reps; with the unit on ``B`` (``5x100kg``) or a
  decimal ``B`` (``5x82.5``) it is reps × weight. ``A ≤ 10`` and ``B > 30`` with no unit: ask.
- ``A x B x C``: the weight is the end with a unit or a decimal, or the end above 10 while the
  other end is 10 or less. Neither or both: ask. The middle is always reps.
- ``82,5`` is 82.5 only when a unit or an ``x`` follows (or it comes after ``@``) and the 82 is not
  the reps of a finished group: ``bench 100x5,95x6`` is two sets, ``pullups 8,8,6`` three.
- One line may be unclear per message; when several groups of that line are, the options read them
  all the same way. More than 3 readings, or two unclear lines: ``NoMatch``.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from types import MappingProxyType

from homehub_fitness.bot.aliases import (
    JOURNAL_WORDS,
    MAX_OPTIONS,
    MAX_WORDS,
    AliasTable,
    ExerciseInfo,
    normal,
)
from homehub_fitness.engine.units import fold

MAX_LINES = 12
MAX_LINE = 120  # characters of a lift or weight line
MAX_JOURNAL = 2000  # characters of a journal note
MAX_SETS = 20  # sets in one lift line
LOAD_KG = (Decimal(1), Decimal(500))
BODY_KG = (Decimal(35), Decimal(300))
REPS = (1, 50)
SETS = (1, 10)  # the count of one group ("3x5")
SECONDS = (5, 3600)
LB_KG = Decimal("0.45359237")
QUARTER = Decimal("0.25")
SMALL, BIG = 10, 30  # "A ≤ 10 and B > 30" in the number rules
EMPTY: Mapping[str, str] = MappingProxyType({})

ASK_EXERCISE = "Which exercise did you mean?"
ASK_ONE = "Did you mean this?"
ASK_MANY = "Which did you mean?"


# ------------------------------------------------------------------------------------- items


@dataclass(frozen=True)
class SetSpec:
    weight_kg: Decimal | None
    reps: int | None
    seconds: int | None


@dataclass(frozen=True)
class Lift:
    exercise_id: str
    sets: tuple[SetSpec, ...]


@dataclass(frozen=True)
class Weight:
    kg: Decimal


@dataclass(frozen=True)
class Journal:
    text: str


Item = Lift | Weight | Journal


@dataclass(frozen=True)
class Parsed:
    items: tuple[Item, ...]


@dataclass(frozen=True)
class Option:
    """One reading of an unclear message: a button label and the whole message parsed.

    ``remember`` is ``(alias, exercise id)`` when the question was which exercise a word names:
    store it as the member's choice and pass it back in ``member_aliases`` (the alias is already
    in normal form; do not normalise it again).
    """

    label: str
    parsed: Parsed
    remember: tuple[str, str] | None = None


@dataclass(frozen=True)
class Ask:
    question: str
    options: tuple[Option, ...]


@dataclass(frozen=True)
class NoMatch:
    """Not a log. ``reason`` is a code (never message text): ``empty``, ``too_many_lines``,
    ``too_long``, ``bad_text``, ``not_a_log``, ``bad_numbers``, ``out_of_bounds``, ``unclear``.
    ``line`` is the 1-based non-empty line that failed."""

    reason: str
    line: int | None = None


Result = Parsed | Ask | NoMatch


# ---------------------------------------------------------------------------------- numbers


@dataclass(frozen=True)
class _Num:
    value: Decimal
    frac: bool  # written with a decimal part
    unit: str | None  # kg | lb


@dataclass(frozen=True)
class _Sec:
    seconds: int


_Tok = _Num | _Sec | str  # str: "x", "@" or "," (any group separator)
_Sets = tuple[SetSpec, ...]

CYRILLIC_X = "\u0445"  # looks like x; people type it on a Russian layout
X_SIGNS = "x×*" + CYRILLIC_X
_DIGIT = re.compile(r"[0-9]")
_INT = re.compile(r"[0-9]+")
_FRAC = re.compile(r"[0-9]{1,2}(?![0-9])")
_CLOCK = re.compile(r":([0-5][0-9])(?![0-9])")
_LETTER_AFTER = rf"(?![^\W\d_x{CYRILLIC_X}])"  # a unit may touch an "x", not another letter
_UNIT = re.compile(rf" ?(lbs|lb|kg|sec|sek|s){_LETTER_AFTER}")
_UNIT_AHEAD = re.compile(rf" ?(?:lbs|lb|kg){_LETTER_AFTER}")
_X_AHEAD = re.compile(rf" ?[{X_SIGNS}]")
_WEIGHT = re.compile(
    r"(?:(?P<kw>weight|bw|svoris|sveriu)(?: ?: ?| ))?"
    r"(?P<int>[0-9]+)(?:[.,](?P<frac>[0-9]{1,2}))?"
    r"(?: ?(?P<unit>kg|kilos|kilo))?"
)
_JOURNAL = re.compile(r"(?P<kw>#?[^\W\d_]+)(?:\s*:\s*|\s+)(?P<text>\S.*)", re.S)
_JOURNAL_WORDS = frozenset(fold(w) for w in JOURNAL_WORDS)
# Control characters and line breaks (a journal note is one line, like every item).
_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f\u2028\u2029]")
# Emoji and their joiners and modifiers.
_TAIL = frozenset(["So", "Sk", "Me", "Mn", "Cf", "Cn", "Co"])


def _comma_is_decimal(out: list[_Tok], s: str, after: int) -> bool:
    prev = out[-1] if out else None
    if prev == "@" or _UNIT_AHEAD.match(s, after):
        return True
    return bool(_X_AHEAD.match(s, after)) and prev != "x"


def _scan(s: str) -> list[_Tok] | None:
    """Tokens of the numbers part of a lift line (single spaces, lowercase), or None."""
    out: list[_Tok] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == " ":
            i += 1
        elif "0" <= c <= "9":
            m = _INT.match(s, i)
            assert m is not None  # noqa: S101 (c is a digit)
            whole, j = m.group(), m.end()
            if s.startswith(":", j):
                clock = _CLOCK.match(s, j)
                if clock is None:
                    return None
                out.append(_Sec(int(whole) * 60 + int(clock.group(1))))
                i = clock.end()
                continue
            frac = ""
            if s.startswith(".", j):
                f = _FRAC.match(s, j + 1)
                if f is None:
                    return None
                frac, j = f.group(), f.end()
            elif s.startswith(",", j):
                f = _FRAC.match(s, j + 1)
                if f is not None and _comma_is_decimal(out, s, f.end()):
                    frac, j = f.group(), f.end()
            unit = _UNIT.match(s, j)
            if unit is not None and unit.group(1)[0] == "s":
                if frac:
                    return None
                out.append(_Sec(int(whole)))
            else:
                kind = None if unit is None else unit.group(1)[:2]
                out.append(_Num(Decimal(f"{whole}.{frac}" if frac else whole), bool(frac), kind))
            i = j if unit is None else unit.end()
        elif c in X_SIGNS:
            out.append("x")
            i += 1
        elif c == "@":
            out.append("@")
            i += 1
        elif c in ",;+":
            out.append(",")
            i += 1
        else:
            return None
    return out


def _clean(d: Decimal) -> Decimal:
    """No exponent and no trailing zeros: 102.00 -> 102, 82.50 -> 82.5 (bounded values only)."""
    return d.quantize(Decimal(1)) if d == d.to_integral_value() else d.normalize()


def _kg(t: _Tok) -> Decimal | None:
    if not isinstance(t, _Num):
        return None
    v = t.value
    if t.unit == "lb":
        v = (v * LB_KG / QUARTER).to_integral_value(ROUND_HALF_UP) * QUARTER
    return _clean(v) if LOAD_KG[0] <= v <= LOAD_KG[1] else None


def _int(t: _Tok, bounds: tuple[int, int]) -> int | None:
    if not isinstance(t, _Num) or t.unit or t.frac:
        return None
    v = int(t.value)
    return v if bounds[0] <= v <= bounds[1] else None


def _secs(t: _Tok) -> int | None:
    if not isinstance(t, _Sec):
        return None
    return t.seconds if SECONDS[0] <= t.seconds <= SECONDS[1] else None


def _make(count: int | None, kg: Decimal | None, reps: int | None) -> _Sets | None:
    if count is None or kg is None or reps is None:
        return None
    return (SetSpec(kg, reps, None),) * count


def _marked(t: _Num) -> bool:
    return t.unit is not None or t.frac


def _two(a: _Num, b: _Num) -> list[_Sets | None]:
    if a.unit and b.unit:
        return [None]
    if b.unit or (b.frac and not a.unit):  # 5x100kg, 5x82.5: reps × weight
        return [_make(1, _kg(b), _int(a, REPS))]
    if _marked(a) or not (a.value <= SMALL and b.value > BIG):
        return [_make(1, _kg(a), _int(b, REPS))]
    return [_make(1, _kg(b), _int(a, REPS)), _make(1, _kg(a), _int(b, REPS))]


def _three(a: _Num, b: _Num, c: _Num) -> list[_Sets | None]:
    first = _make(_int(c, SETS), _kg(a), _int(b, REPS))  # weight × reps × sets
    last = _make(_int(a, SETS), _kg(c), _int(b, REPS))  # sets × reps × weight
    ma, mc = _marked(a), _marked(c)
    if ma != mc:
        return [first if ma else last]
    if not ma:
        if a.value > SMALL and c.value <= SMALL:
            return [first]
        if c.value > SMALL and a.value <= SMALL:
            return [last]
    return [first, last]


def _shape(t: _Tok) -> str:
    if isinstance(t, _Num):
        return "u" if t.unit else "n"
    if isinstance(t, _Sec):
        return "t"
    return t


def _group(toks: list[_Tok], ex: ExerciseInfo) -> list[_Sets | None] | None:
    """Readings of one group (two when it is unclear), None inside for out of bounds; None for
    a shape the exercise does not take."""
    shape = "".join(map(_shape, toks))
    if ex.measure == "seconds":
        if shape == "t":
            s = _secs(toks[0])
            return [None if s is None else (SetSpec(None, None, s),)]
        if shape == "nxt":
            count, s = _int(toks[0], SETS), _secs(toks[2])
            return [None if count is None or s is None else (SetSpec(None, None, s),) * count]
        return None
    if ex.load != "external":
        if shape == "n":
            reps = _int(toks[0], REPS)
            return [None if reps is None else (SetSpec(None, reps, None),)]
        if shape == "nxn":
            count, reps = _int(toks[0], SETS), _int(toks[2], REPS)
            return [None if count is None or reps is None else (SetSpec(None, reps, None),) * count]
        return None
    nums = [t for t in toks if isinstance(t, _Num)]
    if shape in ("nxn", "uxn", "nxu", "uxu"):
        return _two(nums[0], nums[1])
    if shape in ("nxnxn", "uxnxn", "nxnxu", "uxnxu"):
        return _three(nums[0], nums[1], nums[2])
    if shape in ("nnxn", "unxn"):  # 140 3x5
        return [_make(_int(toks[1], SETS), _kg(toks[0]), _int(toks[3], REPS))]
    if shape in ("nxn@n", "nxn@u"):  # 3x5 @ 140
        return [_make(_int(toks[0], SETS), _kg(toks[4]), _int(toks[2], REPS))]
    return None


def _read_sets(rest: str, ex: ExerciseInfo) -> tuple[list[_Sets], bool] | str:
    """The readings of a lift line's numbers for one exercise and whether to ask, or a reason."""
    toks = _scan(rest)
    if not toks:
        return "bad_numbers"
    groups: list[list[_Tok]] = [[]]
    for t in toks:
        if t == ",":
            groups.append([])
        else:
            groups[-1].append(t)
    per: list[list[_Sets | None]] = []
    for g in groups:
        r = _group(g, ex) if g else None
        if r is None:
            return "bad_numbers"
        per.append(r)
    ask = any(len(r) > 1 for r in per)
    readings: list[_Sets] = []
    for mode in (0, 1) if ask else (0,):
        picked = [r[mode] if len(r) > 1 else r[0] for r in per]
        if any(p is None for p in picked):
            continue
        sets = tuple(s for p in picked if p is not None for s in p)
        if len(sets) <= MAX_SETS and sets not in readings:
            readings.append(sets)
    return (readings, ask) if readings else "out_of_bounds"


# ------------------------------------------------------------------------------------- lines


@dataclass(frozen=True)
class _Reading:
    item: Item
    label: str = ""
    remember: tuple[str, str] | None = None


@dataclass(frozen=True)
class _Line:
    readings: tuple[_Reading, ...]
    question: str | None = None  # set when the line is unclear


def _strip_tail(line: str) -> str:
    """Drop trailing ``.``, ``!``, spaces and emoji ("bench 100x5 💪" -> "bench 100x5")."""
    end = len(line)
    while end and (
        line[end - 1] in ".!"
        or line[end - 1].isspace()
        or unicodedata.category(line[end - 1]) in _TAIL
    ):
        end -= 1
    return line[:end]


def _journal(line: str) -> _Line | NoMatch | None:
    m = _JOURNAL.fullmatch(line)
    if m is None or fold(m["kw"]) not in _JOURNAL_WORDS:
        return None
    text = m["text"].rstrip()
    if len(text) > MAX_JOURNAL:
        return NoMatch("too_long")
    if _CONTROL.search(text):
        return NoMatch("bad_text")
    return _Line((_Reading(Journal(text)),))


def _weight(low: str) -> _Line | NoMatch | None:
    m = _WEIGHT.fullmatch(low)
    if m is None or not (m["kw"] or m["unit"]):
        return None  # a bare number is not a weight
    kg = Decimal(f"{m['int']}.{m['frac']}" if m["frac"] else m["int"])
    if not BODY_KG[0] <= kg <= BODY_KG[1]:
        return NoMatch("out_of_bounds")
    return _Line((_Reading(Weight(_clean(kg))),))


def _label(sets: _Sets, name: str | None = None) -> str:
    from homehub_fitness.bot.render import sets_text  # render imports this module

    text = sets_text(sets)
    return f"{name} · {text}" if name else text


def _exercise(
    tokens: list[str], aliases: AliasTable, member_aliases: Mapping[str, str]
) -> tuple[int, str, tuple[str, ...]] | None:
    """The longest alias at the start of a line (up to 5 words): words used, alias, ids."""
    lead = 0
    while lead < min(len(tokens), MAX_WORDS) and not _DIGIT.search(tokens[lead]):
        lead += 1
    words = [normal(t) for t in tokens[:lead]]
    for k in range(lead, 0, -1):
        key = " ".join(w for w in words[:k] if w)
        mine = member_aliases.get(key)
        if mine is not None and mine in aliases.exercises:
            return k, key, (mine,)
        if ids := aliases.lookup(key):
            return k, key, ids
    return None


def _lift(line: str, aliases: AliasTable, member_aliases: Mapping[str, str]) -> _Line | NoMatch:
    tokens = line.split()
    found = _exercise(tokens, aliases, member_aliases)
    if found is None:
        return NoMatch("not_a_log")
    k, key, ids = found
    rest = " ".join(tokens[k:]).lower()
    if len(ids) == 1:
        got = _read_sets(rest, aliases.exercises[ids[0]])
        if isinstance(got, str):
            return NoMatch(got)
        readings, ask = got
        if not ask:
            return _Line((_Reading(Lift(ids[0], readings[0])),))
        lines = tuple(_Reading(Lift(ids[0], sets), _label(sets)) for sets in readings)
        return _Line(lines, ASK_ONE if len(lines) == 1 else ASK_MANY)
    options: list[_Reading] = []
    errors: list[str] = []
    for xid in ids[:MAX_OPTIONS]:
        ex = aliases.exercises[xid]
        got = _read_sets(rest, ex)
        if isinstance(got, str):
            errors.append(got)
            continue
        options.extend(
            _Reading(Lift(xid, sets), _label(sets, ex.name_en), (key, xid)) for sets in got[0]
        )
    if not options:
        return NoMatch(errors[0])
    if len(options) > MAX_OPTIONS:
        return NoMatch("unclear")
    return _Line(tuple(options), ASK_EXERCISE)


def _line(line: str, aliases: AliasTable, member_aliases: Mapping[str, str]) -> _Line | NoMatch:
    journal = _journal(line)
    if journal is not None:
        return journal
    line = _strip_tail(line)
    if len(line) > MAX_LINE:
        return NoMatch("too_long")
    if not _DIGIT.search(line):
        return NoMatch("not_a_log")
    low = " ".join(line.lower().split())
    return _weight(low) or _lift(line, aliases, member_aliases)


def parse(text: str, aliases: AliasTable, member_aliases: Mapping[str, str] = EMPTY) -> Result:
    """Read a message. ``member_aliases`` maps normal-form aliases (from ``Option.remember``) to
    exercise ids; the member's choice wins over the table. Ids no longer in the table are
    ignored."""
    lines = [s for s in (raw.strip() for raw in text.splitlines()) if s]
    if not lines:
        return NoMatch("empty")
    if len(lines) > MAX_LINES:
        return NoMatch("too_many_lines")
    read: list[_Line] = []
    for n, line in enumerate(lines, 1):
        got = _line(line, aliases, member_aliases)
        if isinstance(got, NoMatch):
            return NoMatch(got.reason, n)
        read.append(got)
    unclear = [n for n, r in enumerate(read) if r.question is not None]
    items = [r.readings[0].item for r in read]
    if not unclear:
        return Parsed(tuple(items))
    if len(unclear) > 1:
        return NoMatch("unclear", unclear[1] + 1)
    k = unclear[0]
    question = read[k].question
    assert question is not None  # noqa: S101 (unclear lines carry one)
    options = tuple(
        Option(r.label, Parsed((*items[:k], r.item, *items[k + 1 :])), r.remember)
        for r in read[k].readings
    )
    return Ask(question, options)


# -------------------------------------------------------------------------------- validation


def _decimal_problem(x: object, bounds: tuple[Decimal, Decimal]) -> str | None:
    if not isinstance(x, Decimal) or not x.is_finite():
        return "is not a decimal number"
    exp = x.as_tuple().exponent
    if not isinstance(exp, int) or exp < -2:
        return "has more than 2 decimals"
    if not bounds[0] <= x <= bounds[1]:
        return "is out of bounds"
    return None


def _int_problem(x: object, bounds: tuple[int, int]) -> str | None:
    if not isinstance(x, int) or isinstance(x, bool):
        return "is not a whole number"
    if not bounds[0] <= x <= bounds[1]:
        return "is out of bounds"
    return None


def _set_problems(s: SetSpec, ex: ExerciseInfo | None) -> list[str]:
    out: list[str] = []
    if s.seconds is not None:
        if s.reps is not None or s.weight_kg is not None:
            out.append("a timed set has only seconds")
        if why := _int_problem(s.seconds, SECONDS):
            out.append(f"seconds {why}")
        if ex is not None and ex.measure != "seconds":
            out.append("the exercise is counted in reps")
        return out
    if why := _int_problem(s.reps, REPS):
        out.append(f"reps {why}")
    if s.weight_kg is not None and (why := _decimal_problem(s.weight_kg, LOAD_KG)):
        out.append(f"weight_kg {why}")
    if ex is not None:
        if ex.measure == "seconds":
            out.append("the exercise is timed")
        elif ex.load == "external" and s.weight_kg is None:
            out.append("the exercise needs a weight")
        elif ex.load != "external" and s.weight_kg is not None:
            out.append("the exercise takes no weight")
    return out


def validate(items: Sequence[Item], aliases: AliasTable | None = None) -> list[str]:
    """Bound problems of log items (empty when fine), as codes without values or text.

    The grammar only builds valid items; LLM proposals go through this too. With ``aliases``
    it also checks each exercise exists, is not retired, and takes that kind of set.
    """
    out: list[str] = []
    if not 1 <= len(items) <= MAX_LINES:
        out.append(f"a message has 1 to {MAX_LINES} items")
    for n, item in enumerate(items, 1):
        where = f"item {n}"
        if isinstance(item, Lift):
            ex = None
            if aliases is not None:
                ex = aliases.exercises.get(item.exercise_id)
                if ex is None:
                    out.append(f"{where}: unknown or retired exercise")
            if not 1 <= len(item.sets) <= MAX_SETS:
                out.append(f"{where}: 1 to {MAX_SETS} sets")
            for k, s in enumerate(item.sets, 1):
                if not isinstance(s, SetSpec):
                    out.append(f"{where} set {k}: not a set")
                    continue
                out.extend(f"{where} set {k}: {why}" for why in _set_problems(s, ex))
        elif isinstance(item, Weight):
            if why := _decimal_problem(item.kg, BODY_KG):
                out.append(f"{where}: body weight {why}")
        elif isinstance(item, Journal):
            text = item.text
            if not isinstance(text, str) or not text.strip():
                out.append(f"{where}: journal text is empty")
            elif len(text) > MAX_JOURNAL or text != text.strip() or _CONTROL.search(text):
                out.append(f"{where}: journal text is too long, padded or has control characters")
        else:
            out.append(f"{where}: not a log item")
    return out


# --------------------------------------------------------------------------------- canonical


def _num(d: Decimal) -> str:
    return format(d, "f")


def _runs(sets: Sequence[SetSpec]) -> list[tuple[SetSpec, int]]:
    """Consecutive equal sets, at most 10 per run (the bound of one group's count)."""
    runs: list[tuple[SetSpec, int]] = []
    for s in sets:
        if runs and runs[-1][0] == s and runs[-1][1] < SETS[1]:
            runs[-1] = (s, runs[-1][1] + 1)
        else:
            runs.append((s, 1))
    return runs


def _group_text(s: SetSpec, n: int) -> str:
    count = f"{n}x" if n > 1 else ""
    if s.seconds is not None:
        return f"{count}{s.seconds}s"
    if s.weight_kg is None:
        return f"{count}{s.reps}"
    if n > 1:
        return f"{n}x{s.reps} @ {_num(s.weight_kg)}kg"
    return f"{_num(s.weight_kg)}kg x {s.reps}"


def canonical(items: Sequence[Item]) -> str:
    """The short text that parses back to exactly these items (valid items only)."""
    lines = []
    for item in items:
        if isinstance(item, Lift):
            groups = ", ".join(_group_text(s, n) for s, n in _runs(item.sets))
            lines.append(f"{item.exercise_id.replace('-', ' ')} {groups}")
        elif isinstance(item, Weight):
            lines.append(f"{_num(item.kg)} kg")
        else:
            lines.append(f"journal: {item.text}")
    return "\n".join(lines)
