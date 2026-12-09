"""Watch activities, pure. No DB, no clock, no file format.

An :class:`Activity` is what is kept of one recording: totals, the time in five heart-rate
zones and when each set started and ended. Never a position, never a per-second value: the
type has no place for one. The reader of FIT files (``services/devices.py``) and, later, the
Garmin client build the same type.

- :func:`match`: which logged session an activity belongs to (strength only), or :class:`Ask`.
- :func:`rest_stats`: the real rest between sets against the planned rest.
- :func:`five_zones`, :func:`zones_text`, :func:`zones_bar`: the time in zones 1 to 5.
- :func:`device_name`, :func:`sport_code`: our own words for the numbers a file holds. A file's
  free text (a product name, a sport name) is never used. :func:`garmin_sport`: the same for the
  activity type key of Garmin's Personal API.
- :func:`recovery_hint`: one sentence from last night against the member's own usual.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import pairwise
from statistics import median

STRENGTH = "strength"
ZONES = 5
MIN_WINDOW_S = 300  # a session window shorter than this says nothing about when it was done
REST_MIN_S, REST_MAX_S = 5, 900  # a gap outside these is a mis-press or a break, not a rest


@dataclass(frozen=True)
class SetSpan:
    """One span the watch timed: ``start_s`` from the activity's start. ``reps`` and
    ``weight_kg`` are what the watch counted or the member typed there, often nothing; the
    logged sets stay the truth."""

    start_s: int
    duration_s: int
    kind: str  # active | rest
    reps: int | None = None
    weight_kg: float | None = None


@dataclass(frozen=True)
class Activity:
    """One recording. ``started_at`` is naive UTC; ``duration_s`` is the watch's timer,
    ``elapsed_s`` the wall time from start to end (pauses included); ``zones`` the seconds in
    zones 1 to 5; ``sport`` one of :data:`SPORT_WORDS`; ``device`` a name of our own table."""

    sport: str
    started_at: datetime
    duration_s: int
    elapsed_s: int
    moving_s: int | None = None
    avg_hr: int | None = None
    max_hr: int | None = None
    kcal: int | None = None
    zones: tuple[int, ...] | None = None
    aerobic_te: float | None = None
    anaerobic_te: float | None = None
    load: int | None = None
    sets: tuple[SetSpan, ...] = ()
    device: str | None = None

    @property
    def sets_n(self) -> int:
        return sum(1 for s in self.sets if s.kind == "active")


@dataclass(frozen=True)
class Session:
    """A logged strength session as the matcher sees it: its date, and its window when it has
    one (a session logged from Telegram after training has none worth the name)."""

    id: int
    day: date
    start: datetime | None = None
    end: datetime | None = None


@dataclass(frozen=True)
class Ask:
    """No single session fits: the member picks one of ``candidates`` (session ids)."""

    candidates: tuple[int, ...]


def match(activity: Activity, sessions: Sequence[Session], day: date) -> int | Ask | None:
    """The session a strength activity belongs to. ``day`` is the activity's local date.

    1. The session whose time window overlaps the activity's by at least half of the shorter
       of the two (the largest overlap when several do; a tie asks).
    2. Else the only session on ``day``.
    3. Else several sessions on ``day``: :class:`Ask`. None at all: ``None`` (kept unmatched).

    Anything that is not strength is ``None``: it is kept, never put on a session.
    """
    if activity.sport != STRENGTH:
        return None
    a0 = activity.started_at
    a1 = a0 + timedelta(seconds=max(activity.elapsed_s, activity.duration_s))
    a_len = (a1 - a0).total_seconds()
    hits: list[tuple[float, int]] = []
    for s in sessions:
        if s.start is None or s.end is None:
            continue
        s_len = (s.end - s.start).total_seconds()
        if s_len < MIN_WINDOW_S:
            continue
        shared = (min(a1, s.end) - max(a0, s.start)).total_seconds()
        if shared > 0 and shared * 2 >= min(a_len, s_len):
            hits.append((shared, s.id))
    if hits:
        hits.sort(reverse=True)
        if len(hits) == 1 or hits[0][0] > hits[1][0]:
            return hits[0][1]
        return Ask(tuple(sorted(i for _, i in hits)))
    same_day = tuple(s.id for s in sessions if s.day == day)
    if len(same_day) == 1:
        return same_day[0]
    return Ask(same_day) if same_day else None


def rests(sets: Sequence[SetSpan]) -> list[int]:
    """The gaps between one active set's end and the next one's start, in seconds. A gap under
    5 s or over 15 minutes is left out (a double press, a break)."""
    active = sorted((s for s in sets if s.kind == "active"), key=lambda s: s.start_s)
    out: list[int] = []
    for before, after in pairwise(active):
        gap = after.start_s - (before.start_s + before.duration_s)
        if REST_MIN_S <= gap <= REST_MAX_S:
            out.append(gap)
    return out


def rest_stats(
    sets: Sequence[SetSpan], planned_rest_s: Sequence[int]
) -> tuple[int | None, int | None]:
    """(the average real rest, the average planned rest), each ``None`` when there is nothing
    to average. ``planned_rest_s``: the plan's rest after each logged set."""
    real = rests(sets)
    planned = [p for p in planned_rest_s if p > 0]
    return (
        round(sum(real) / len(real)) if real else None,
        round(sum(planned) / len(planned)) if planned else None,
    )


def five_zones(times: Sequence[float | None]) -> tuple[int, ...] | None:
    """A watch's time-in-zone list as seconds in zones 1 to 5.

    A watch with five zones writes seven numbers: the time under zone 1, zones 1 to 5, the
    time above the top of zone 5. The first is dropped (not in any zone); the last counts as
    zone 5. Six numbers: the same without the last. Five: the zones themselves. Any other
    length is not five zones: ``None``.
    """
    values = [max(0.0, float(t)) if t is not None else 0.0 for t in times]
    if len(values) == ZONES + 2:
        values = [*values[1:ZONES], values[ZONES] + values[ZONES + 1]]
    elif len(values) == ZONES + 1:
        values = values[1:]
    elif len(values) != ZONES:
        return None
    out = tuple(round(v) for v in values)
    return out if any(out) else None


def clock(seconds: int) -> str:
    """``2:05`` (minutes and seconds), ``1:02:05`` from an hour up."""
    minutes, s = divmod(max(0, int(seconds)), 60)
    hours, m = divmod(minutes, 60)
    return f"{hours}:{m:02d}:{s:02d}" if hours else f"{m}:{s:02d}"


def zones_text(zones: Sequence[int]) -> str:
    """Five numbers, zone 1 first: ``5:00 · 15:00 · 20:00 · 8:00 · 2:00``."""
    return " · ".join(clock(z) for z in zones)


_BARS = "▁▂▃▄▅▆▇█"


def zones_bar(zones: Sequence[int]) -> str:
    """One block per zone, as tall as its share of the longest zone (text only: no colour)."""
    top = max(zones, default=0)
    if top <= 0:
        return ""
    return "".join(_BARS[min(len(_BARS) - 1, z * len(_BARS) // (top + 1))] for z in zones)


# --- our own words for a file's numbers -----------------------------------------------------

SPORT_WORDS: dict[str, str] = {
    STRENGTH: "Strength",
    "cardio": "Cardio",
    "hiit": "HIIT",
    "yoga": "Yoga",
    "pilates": "Pilates",
    "run": "Run",
    "ride": "Ride",
    "walk": "Walk",
    "hike": "Hike",
    "swim": "Swim",
    "row": "Rowing",
    "training": "Training",
    "other": "Activity",
}
# FIT profile numbers: sport, then sub_sport
_STRENGTH_SUB, _CARDIO_SUB, _YOGA_SUB, _PILATES_SUB, _HIIT_SUB = 20, 26, 43, 44, 70
_GYM_SPORTS = (0, 4, 10)  # generic, fitness equipment, training
_SPORTS = {
    1: "run", 2: "ride", 5: "swim", 11: "walk", 15: "row", 17: "hike", 21: "ride", 62: "hiit",
}  # fmt: skip
_SUBS = {_CARDIO_SUB: "cardio", _YOGA_SUB: "yoga", _PILATES_SUB: "pilates", _HIIT_SUB: "hiit"}


def sport_code(sport: int | None, sub_sport: int | None) -> str:
    """Our code for a file's sport and sub-sport numbers (:data:`SPORT_WORDS`)."""
    if sport in _GYM_SPORTS or sport is None:
        if sub_sport == _STRENGTH_SUB:
            return STRENGTH
        if sub_sport in _SUBS:
            return _SUBS[sub_sport]
        return "training" if sport in (4, 10) else "other"
    return _SPORTS.get(sport, "other")


GARMIN = 1
_MAKERS = {GARMIN: "Garmin", 23: "Suunto", 32: "Wahoo", 123: "Polar", 260: "Zwift", 294: "Coros"}
# Garmin product numbers (the FIT profile's ``garmin_product``) and the names the watches are
# sold under. Regional variants are not listed: they read as "Garmin device".
_GARMIN: dict[int, str] = {
    2604: "Fenix 5X", 2697: "Fenix 5", 2900: "Fenix 5S Plus", 3110: "Fenix 5 Plus",
    3111: "Fenix 5X Plus", 3287: "Fenix 6S", 3288: "Fenix 6S", 3289: "Fenix 6", 3290: "Fenix 6",
    3291: "Fenix 6X", 3905: "Fenix 7S", 3906: "Fenix 7", 3907: "Fenix 7X",
    4374: "Fenix 7S Pro", 4375: "Fenix 7 Pro", 4376: "Fenix 7X Pro", 4532: "Fenix 8 Solar",
    4533: "Fenix 8 Solar", 4534: "Fenix 8", 4536: "Fenix 8",
    3943: "Epix (Gen 2)", 4312: "Epix Pro (Gen 2)", 4313: "Epix Pro (Gen 2)",
    4314: "Epix Pro (Gen 2)", 3638: "Enduro", 4341: "Enduro 2", 4575: "Enduro 3",
    2691: "Forerunner 935", 2886: "Forerunner 645", 2888: "Forerunner 645 Music",
    3076: "Forerunner 245", 3077: "Forerunner 245 Music", 3113: "Forerunner 945",
    3282: "Forerunner 45", 3589: "Forerunner 745", 3652: "Forerunner 945 LTE",
    3869: "Forerunner 55", 3990: "Forerunner 255 Music", 3991: "Forerunner 255S Music",
    3992: "Forerunner 255", 3993: "Forerunner 255S", 4024: "Forerunner 955",
    4257: "Forerunner 265", 4258: "Forerunner 265S", 4315: "Forerunner 965",
    4432: "Forerunner 165", 4433: "Forerunner 165 Music",
    3226: "Venu", 3600: "Venu Sq", 3596: "Venu Sq Music", 3703: "Venu 2", 3704: "Venu 2S",
    3851: "Venu 2 Plus", 4115: "Venu Sq 2", 4116: "Venu Sq 2 Music", 4260: "Venu 3",
    4261: "Venu 3S",
    2700: "Vivoactive 3", 3224: "Vivoactive 4S", 3225: "Vivoactive 4", 4426: "Vivoactive 5",
    4625: "Vivoactive 6",
    3466: "Instinct Solar", 3888: "Instinct 2", 3889: "Instinct 2S", 4394: "Instinct 2X",
    4155: "Instinct Crossover", 4583: "Instinct E", 4584: "Instinct E", 4585: "Instinct 3",
    4586: "Instinct 3", 4587: "Instinct 3", 4759: "Instinct 3",
    4135: "Tactix 7", 4775: "Tactix 8", 4776: "Tactix 8",
}  # fmt: skip


def device_name(manufacturer: int | None, product: int | None) -> str | None:
    """``Garmin Forerunner 265`` from the maker and product **numbers**, through the tables
    above: a known Garmin product by its name, any other Garmin as "Garmin device", a few
    other makers as "<maker> device", anything else ``None``."""
    maker = _MAKERS.get(manufacturer) if manufacturer is not None else None
    if maker is None:
        return None
    model = _GARMIN.get(product) if manufacturer == GARMIN and product is not None else None
    return f"{maker} {model}" if model else f"{maker} device"


# Garmin Connect's activity type keys (``activityType.typeKey`` of the Personal API) and our
# codes. A key not listed is "other"; only ``strength`` is ever put on a session.
_GARMIN_TYPES: dict[str, str] = {
    "strength_training": STRENGTH,
    "indoor_cardio": "cardio", "hiit": "hiit", "yoga": "yoga", "pilates": "pilates",
    "running": "run", "treadmill_running": "run", "trail_running": "run",
    "track_running": "run", "indoor_running": "run",
    "cycling": "ride", "indoor_cycling": "ride", "road_biking": "ride",
    "mountain_biking": "ride", "gravel_cycling": "ride", "virtual_ride": "ride",
    "walking": "walk", "casual_walking": "walk", "speed_walking": "walk", "hiking": "hike",
    "lap_swimming": "swim", "open_water_swimming": "swim", "swimming": "swim",
    "indoor_rowing": "row", "rowing": "row", "fitness_equipment": "training",
}  # fmt: skip


def garmin_sport(type_key: object) -> str:
    """Our code for a Personal API activity type key (:data:`SPORT_WORDS`)."""
    return _GARMIN_TYPES.get(type_key, "other") if isinstance(type_key, str) else "other"


# --- the recovery line (the owner only) -----------------------

BASELINE_DAYS = 28  # the member's own usual: the median of the nights before, this far back
BASELINE_MIN = 14  # fewer nights than this with a number: no usual, so nothing is said
SHORT_NIGHT_MIN = 90  # this much less sleep than usual is a short night
HRV_SHARE = 0.85  # under this share of the usual HRV
RESTING_HR_UP = 7  # this many beats over the usual resting heart rate
RECOVERY_ADVICE = "the low end of the rep range is fine today (general guidance)."


@dataclass(frozen=True)
class Night:
    """One row of ``fitness_device_days``: the night before ``day`` and that day."""

    day: date
    sleep_min: int | None = None
    hrv_ms: int | None = None
    resting_hr: int | None = None


def _usual(nights: Sequence[Night], day: date, attr: str) -> float | None:
    since = day - timedelta(days=BASELINE_DAYS)
    values = [v for n in nights if since <= n.day < day and (v := getattr(n, attr)) is not None]
    return float(median(values)) if len(values) >= BASELINE_MIN else None


def recovery_flags(nights: Sequence[Night], day: date) -> tuple[str, ...]:
    """What stands out about the night before ``day`` against the member's own median of the
    28 days before it: ``sleep`` (90 minutes or more shorter), ``hrv`` (under 85 %),
    ``resting_hr`` (7 beats or more higher). A number with fewer than 14 nights of its own
    to compare with says nothing. The thresholds are the plan's own, not a study's."""
    tonight = next((n for n in nights if n.day == day), None)
    if tonight is None:
        return ()
    sleep, hrv, rest = (_usual(nights, day, a) for a in ("sleep_min", "hrv_ms", "resting_hr"))
    out: list[str] = []
    if sleep is not None and tonight.sleep_min is not None:
        out += ["sleep"] if tonight.sleep_min <= sleep - SHORT_NIGHT_MIN else []
    if hrv is not None and tonight.hrv_ms is not None:
        out += ["hrv"] if tonight.hrv_ms < hrv * HRV_SHARE else []
    if rest is not None and tonight.resting_hr is not None:
        out += ["resting_hr"] if tonight.resting_hr >= rest + RESTING_HR_UP else []
    return tuple(out)


_FLAG_WORDS = {
    "sleep": "short night",
    "hrv": "HRV under your usual",
    "resting_hr": "resting heart rate above your usual",
}


def recovery_hint(nights: Sequence[Night], day: date) -> str | None:
    """One sentence for the day, or ``None`` when nothing stands out (or there is no usual
    yet): "Short night and HRV under your usual: the low end of the rep range is fine today
    (general guidance)." It is a sentence only: no target, weight or set changes with it."""
    words = [_FLAG_WORDS[f] for f in recovery_flags(nights, day)]
    if not words:
        return None
    said = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
    return f"{said[0].upper()}{said[1:]}: {RECOVERY_ADVICE}"
