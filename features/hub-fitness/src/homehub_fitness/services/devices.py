"""Watch data: a FIT file becomes effort on the session.

**What is kept** of a file: the device (a name from our own table), the sport, the start, the
duration, heart rate (average, highest, seconds in zones 1 to 5), calories, training effect,
and when each set started and ended. **Never** the file, a position or a per-second value: the
reader takes six kinds of message (``file_id``, ``device_info``, ``sport``, ``session``,
``set``, ``time_in_zone``) and, of those, only the fields named here; every ``record`` message
(positions, heart rate each second) goes by without one of its fields being looked at.

**A file is hostile until read.** At most 8 MB; the ``.FIT`` mark; at most 100,000 messages and
5 s of CPU (checked on every message: one crafted message can cost most of a second); only the
first FIT file of a chain. The parser's errors, whatever they are, become
:class:`FitRefused` with a short code of our own, never the parser's text. Every number is
checked against a range before it is kept. A zip (Garmin's "Export Original") holds at most 3
entries, ``.fit`` names only, each at most 8 MB unpacked, stored or deflated, checked from the
zip's own table before anything is unpacked. The file is read in memory and dropped.

**The switch is the member's**: ``settings.watch``, off until they say yes to
:data:`WATCH_CONSENT` (audit ``watch_on`` with the text's version). Without it nothing is
read. Switching off keeps what is there; :func:`delete_all_for` removes it in one go.

**The owner's Garmin key**: the bot pulls the owner's strength
sessions from Garmin's Personal API. :func:`read_garmin` turns Garmin's activity summary, and the
original file when it came, into the same :class:`Activity` a sent file gives (``external_id``
``garmin:<activity id>``, source ``garmin_personal``); of the summary only the fields named in
:func:`activity_from_garmin` are read (it also holds the activity's name, places and
coordinates: never looked at). :func:`store_day` keeps one night and day (``fitness_device_days``)
and :func:`recovery` reads them for the one sentence of ``engine/device.recovery_hint``. Both need
the same switch; :func:`delete_all_for` removes the days too.

Functions flush and commit like the other services (in the bot a commit only flushes).
"""

import hashlib
import io
import math
import struct
import time
import warnings
import zipfile
import zlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select, update

from homehub_fitness.engine import device as dev
from homehub_fitness.engine.device import Activity, Ask, Night, SetSpan
from homehub_fitness.models import (
    DeviceActivity,
    DeviceDay,
    Member,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from homehub_fitness.services import members
from homehub_fitness.services.common import Ctx, fail, iso, not_found, num

MAX_BYTES = 8 * 1024 * 1024  # the upload, and each file in a zip once unpacked
MAX_MESSAGES = 100_000
MAX_CPU_S = 5.0
MAX_ZIP_ENTRIES = 3
MAX_ZIP_DIRECTORY = 64 * 1024  # the zip's table of contents: 3 entries need far less
MAX_SETS = 400  # spans kept of one activity (active and rest)
MAX_DURATION_S = 48 * 3600
MAX_ACTIVITIES = 3000  # a member's activities at most
SETTLE_DAYS = 14  # an unmatched activity waits this long for its session to be logged
SOURCE_FILE = "fit_upload"
SOURCE_GARMIN = "garmin_personal"  # the owner's Personal API
SAME_START_S = 60  # an activity that starts this close to a stored one is that one (a pull)
SAME_DURATION_S = 2  # rounding between Garmin's summary and the file's own timer

WATCH_CONSENT_VERSION = "2026-12"
WATCH_CONSENT = (
    "Keep watch data? I store totals, heart-rate zones and set times. "
    "Not the file, not where you were."
)

# FIT global message numbers (the profile's): the six kinds the reader takes
_FILE_ID, _SPORT, _SESSION, _DEVICE_INFO, _TIME_IN_ZONE, _SET = 0, 12, 18, 23, 216, 225
_ACTIVITY_FILE = 4  # file_id.type
_FIT_EPOCH = 631065600  # 1989-12-31 00:00 UTC as a Unix time: FIT counts seconds from there
_FIT_TIME_MIN = 0x10000000  # below it a "time" is seconds since the watch was switched on

REFUSALS: dict[str, str] = {
    "too_big": "The file is larger than 8 MB",
    "not_fit": "This is not a FIT file",
    "damaged": "The file is damaged",
    "limits": "The file is too long to read",
    "no_session": "The file holds no finished activity",
    "clock": "The file's date is not a real one",
    "bad_zip": "The zip cannot be opened",
    "zip_entries": "The zip must hold the .fit file and nothing else",
}


class FitRefused(Exception):
    """The file is not taken. ``reason`` is one of :data:`REFUSALS`: a code of our own, never
    the parser's text (a file's bytes could ride in it)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason

    @property
    def message(self) -> str:
        return REFUSALS.get(self.reason, REFUSALS["damaged"])


# --- reading a FIT file ---------------------------------------------------------------------


@dataclass
class _Found:
    """What the reader picked up, by kind; put together once the file is read."""

    file_type: int | None = None
    maker: int | None = None
    product: int | None = None
    creator: tuple[int | None, int | None] | None = None
    sport: tuple[int | None, int | None] | None = None
    session: dict[str, Any] | None = None
    zones: tuple[int, ...] | None = None
    sets: list[tuple[datetime | None, datetime | None, float | None, int | None, Any, Any]] = field(
        default_factory=list
    )


def _raw(frame: Any, name: str) -> int | None:
    v = frame.get_raw_value(name, fallback=None)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _num(frame: Any, name: str) -> float | None:
    v = frame.get_value(name, fallback=None)
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
        return None
    return float(v)


def _time(frame: Any, name: str) -> datetime | None:
    """A real date as naive UTC, from the file's seconds since 1989-12-31. A watch that lost
    its clock writes seconds since power-on (a small number, not a date): ``None``."""
    v = frame.get_value(name, fallback=None)
    if isinstance(v, bool) or not isinstance(v, int) or not _FIT_TIME_MIN <= v <= 0xFFFFFFFF:
        return None
    at = datetime.fromtimestamp(_FIT_EPOCH + v, UTC).replace(tzinfo=None)
    return at if 2010 <= at.year <= 2100 else None


def _take_file_id(found: _Found, frame: Any) -> None:
    if found.file_type is None and found.maker is None:
        found.file_type = _raw(frame, "type")
        found.maker, found.product = _raw(frame, "manufacturer"), _raw(frame, "product")


def _take_device(found: _Found, frame: Any) -> None:
    # device_index 0 is the watch itself; the others are its sensors. product_name is not read.
    if found.creator is None and _raw(frame, "device_index") == 0:
        found.creator = (_raw(frame, "manufacturer"), _raw(frame, "product"))


def _take_sport(found: _Found, frame: Any) -> None:
    if found.sport is None:
        found.sport = (_raw(frame, "sport"), _raw(frame, "sub_sport"))  # its name is not read


def _zones(frame: Any) -> tuple[int, ...] | None:
    v = frame.get_value("time_in_hr_zone", fallback=None)
    if isinstance(v, int | float) and not isinstance(v, bool):
        v = (v,)
    if not isinstance(v, tuple) or len(v) > 16:
        return None
    clean = [
        float(x) if isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x)
        and 0 <= x <= MAX_DURATION_S else None
        for x in v
    ]  # fmt: skip
    return dev.five_zones(clean)


def _take_session(found: _Found, frame: Any) -> None:
    """The first session of the file. Only these fields are read: its positions (the start,
    the corners of the map) are in the same message and are never looked at."""
    if found.session is not None:
        return
    found.session = {
        "start": _time(frame, "start_time"),
        "end": _time(frame, "timestamp"),
        "elapsed": _num(frame, "total_elapsed_time"),
        "timer": _num(frame, "total_timer_time"),
        "moving": _num(frame, "total_moving_time"),
        "sport": (_raw(frame, "sport"), _raw(frame, "sub_sport")),
        "avg_hr": _num(frame, "avg_heart_rate"),
        "max_hr": _num(frame, "max_heart_rate"),
        "kcal": _num(frame, "total_calories"),
        "aerobic": _num(frame, "total_training_effect"),
        "anaerobic": _num(frame, "total_anaerobic_training_effect"),
        "load": _num(frame, "training_load_peak"),
        "zones": _zones(frame),
    }


def _take_zones(found: _Found, frame: Any) -> None:
    # the message that speaks of the session (18); laps have their own and are not read
    if found.zones is None and _raw(frame, "reference_mesg") == _SESSION:
        found.zones = _zones(frame)


def _take_set(found: _Found, frame: Any) -> None:
    if len(found.sets) >= MAX_SETS:
        return
    found.sets.append(
        (
            _time(frame, "start_time"),
            _time(frame, "timestamp"),
            _num(frame, "duration"),
            _raw(frame, "set_type"),
            _num(frame, "repetitions"),
            _num(frame, "weight"),
        )
    )


_TAKE: dict[int, Callable[[_Found, Any], None]] = {
    _FILE_ID: _take_file_id,
    _DEVICE_INFO: _take_device,
    _SPORT: _take_sport,
    _SESSION: _take_session,
    _TIME_IN_ZONE: _take_zones,
    _SET: _take_set,
}


def _whole(value: float | None, lo: int, hi: int) -> int | None:
    return round(value) if value is not None and lo <= value <= hi else None


def _effect(value: float | None) -> float | None:
    return round(value, 1) if value is not None and 0 < value <= 5 else None


def _spans(found: _Found, start: datetime, elapsed: int) -> tuple[SetSpan, ...]:
    """The set messages as spans from the activity's start. A watch that writes no
    ``start_time`` gives the set's end (the message's own timestamp) and its duration."""
    out: list[SetSpan] = []
    for begun, ended, seconds, kind, reps, kg in found.sets:
        if kind not in (0, 1) or seconds is None or not 0 <= seconds <= 4 * 3600:
            continue
        if begun is None and ended is not None:
            begun = ended - timedelta(seconds=seconds)
        if begun is None:
            continue
        offset = (begun - start).total_seconds()
        if not -60 <= offset <= elapsed + 60:
            continue
        active = kind == 1
        out.append(
            SetSpan(
                start_s=max(0, round(offset)),
                duration_s=round(seconds),
                kind="active" if active else "rest",
                reps=_whole(reps, 0, 1000) if active else None,
                weight_kg=round(kg, 2) if active and kg is not None and 0 < kg <= 1000 else None,
            )
        )
    out.sort(key=lambda s: (s.start_s, s.kind))
    return tuple(out)


def _activity(found: _Found) -> Activity:
    s = found.session
    if s is None or found.file_type not in (None, _ACTIVITY_FILE):
        raise FitRefused("no_session")
    start, end = s["start"], s["end"]
    elapsed, timer = s["elapsed"], s["timer"]
    # Range-checked before any date arithmetic (a float64 1e300 for the elapsed
    # time of a session with no start made ``timedelta`` raise OverflowError, a 500)
    for value in (elapsed, timer):
        if value is not None and not 1 <= value <= MAX_DURATION_S:
            raise FitRefused("no_session")
    if elapsed is None and start is not None and end is not None:
        elapsed = (end - start).total_seconds()
    elapsed = elapsed if elapsed is not None else timer
    timer = timer if timer is not None else elapsed
    if start is None and end is not None and elapsed is not None:
        start = end - timedelta(seconds=elapsed)
    if start is None or elapsed is None or timer is None:
        raise FitRefused("no_session")
    if not 1 <= elapsed <= MAX_DURATION_S or not 1 <= timer <= MAX_DURATION_S:
        raise FitRefused("no_session")
    sport = s["sport"] if s["sport"] != (None, None) else (found.sport or (None, None))
    maker, product = found.maker, found.product
    if maker is None and found.creator is not None:
        maker, product = found.creator
    moving = s["moving"]
    return Activity(
        sport=dev.sport_code(*sport),
        started_at=start.replace(microsecond=0),
        duration_s=round(timer),
        elapsed_s=round(elapsed),
        moving_s=round(moving) if moving is not None and 1 <= moving <= elapsed else None,
        avg_hr=_whole(s["avg_hr"], 25, 250),
        max_hr=_whole(s["max_hr"], 25, 250),
        kcal=_whole(s["kcal"], 1, 30_000),
        zones=found.zones if found.zones is not None else s["zones"],
        aerobic_te=_effect(s["aerobic"]),
        anaerobic_te=_effect(s["anaerobic"]),
        load=_whole(s["load"], 1, 5000),
        sets=_spans(found, start, round(elapsed)),
        device=dev.device_name(maker, product),
    )


def read_fit(
    data: bytes, *, max_messages: int = MAX_MESSAGES, max_cpu_s: float = MAX_CPU_S
) -> Activity:
    """The activity in a FIT file, or :class:`FitRefused`. Reads in memory, keeps nothing else.

    ``fitdecode`` decodes every message as it reads (it cannot skip one), so the limits are
    checked on every message, with this thread's own CPU clock. Measured: about
    2 s of CPU a megabyte, so an hour of training is well under a second and a recording of
    more than about 2 MB (a whole day outdoors) is refused as too long.
    """
    if len(data) > MAX_BYTES:
        raise FitRefused("too_big")
    if len(data) < 14 or data[0] < 12 or data[8:12] != b".FIT":
        raise FitRefused("not_fit")
    # imported here, not at the top: its profile is 16,000 lines and few requests read a file
    import fitdecode

    found = _Found()
    count = 0
    begun = time.thread_time()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            # No data processor: the reader's default one turns values into dates and picks
            # its methods by field and unit names, which a file can make up. The few values
            # kept are converted here (``_time``) and range-checked. It is a quarter faster too.
            reader = fitdecode.FitReader(
                data,
                processor=None,
                check_crc=fitdecode.CrcCheck.DISABLED,
                error_handling=fitdecode.ErrorHandling.IGNORE,
            )
            try:
                for frame in reader:
                    kind = frame.frame_type
                    if kind == fitdecode.FIT_FRAME_CRC:
                        break  # one FIT file: whatever follows it is not read
                    if kind == fitdecode.FIT_FRAME_HEADER:
                        continue
                    count += 1
                    if count > max_messages or time.thread_time() - begun > max_cpu_s:
                        raise FitRefused("limits")
                    if kind != fitdecode.FIT_FRAME_DATA:
                        continue
                    take = _TAKE.get(frame.global_mesg_num)
                    if take is not None:  # anything else (every ``record``) goes by unread
                        take(found, frame)
                else:
                    raise FitRefused("damaged")  # the file ended before its own end mark
            finally:
                reader.close()
    except FitRefused:
        raise
    except Exception:  # the parser's own errors and whatever a crafted file makes it raise
        raise FitRefused("damaged") from None
    try:  # what was taken is a crafted file's numbers too: nothing but a refusal comes out
        return _activity(found)
    except FitRefused:
        raise
    except (ArithmeticError, ValueError, TypeError):
        raise FitRefused("damaged") from None


# --- a zip ----------------------------------------------------------------------------------

_ZIP_MARK = b"PK\x03\x04"
_ZIP_END = b"PK\x05\x06"
_ZIP64_LOCATOR = b"PK\x06\x07"  # right before the end record: zipfile then trusts zip64's counts


def is_zip(data: bytes) -> bool:
    return data[:4] in (_ZIP_MARK, _ZIP_END)  # an empty zip starts with its end mark


def unzip(data: bytes) -> bytes:
    """The one ``.fit`` file of a zip (Garmin's "Export Original"). Everything is checked from
    the zip's own table before a byte is unpacked: at most 3 entries, ``.fit`` names only, each
    at most 8 MB unpacked, stored or deflated, not encrypted. Unpacking stops at the cap
    whatever the table says."""
    if len(data) > MAX_BYTES:
        raise FitRefused("too_big")
    end = data.rfind(_ZIP_END, max(0, len(data) - 65_600))
    if end < 0 or len(data) < end + 22:
        raise FitRefused("bad_zip")
    entries, directory = struct.unpack_from("<HI", data, end + 10)
    # A zip64 record replaces both numbers inside zipfile ("1 entry, 51 bytes"
    # parsed 160,000 entries). A watch's export never needs zip64.
    if (end >= 20 and data[end - 20 : end - 16] == _ZIP64_LOCATOR) or entries == 0xFFFF:
        raise FitRefused("bad_zip")
    if directory == 0xFFFFFFFF:
        raise FitRefused("bad_zip")
    if entries > MAX_ZIP_ENTRIES or directory > MAX_ZIP_DIRECTORY:
        raise FitRefused("zip_entries")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if not 1 <= len(infos) <= MAX_ZIP_ENTRIES:
                raise FitRefused("zip_entries")
            for info in infos:
                if not info.filename.lower().endswith(".fit") or info.is_dir():
                    raise FitRefused("zip_entries")
                if info.flag_bits & 0x1 or info.compress_type not in (
                    zipfile.ZIP_STORED,
                    zipfile.ZIP_DEFLATED,
                ):
                    raise FitRefused("bad_zip")
                if info.file_size > MAX_BYTES:
                    raise FitRefused("too_big")
            with z.open(infos[0]) as f:
                out = f.read(MAX_BYTES + 1)
    except FitRefused:
        raise
    except (zipfile.BadZipFile, zlib.error, OSError, ValueError, RuntimeError, EOFError,
            NotImplementedError, OverflowError, struct.error, MemoryError):  # fmt: skip
        raise FitRefused("bad_zip") from None
    if len(out) > MAX_BYTES:
        raise FitRefused("too_big")
    return out


def read_upload(data: bytes) -> tuple[Activity, str]:
    """A sent file (FIT, or a zip with one): its activity and the sha256 of the FIT bytes.
    No database: the caller holds nothing open while this runs."""
    if len(data) > MAX_BYTES:
        raise FitRefused("too_big")
    fit = unzip(data) if is_zip(data) else data
    return read_fit(fit), hashlib.sha256(fit).hexdigest()


# --- the member's switch --------------------------------------------------------------------


def _member(ctx: Ctx) -> Member:
    row = members.get(ctx.db, ctx.user_id)
    if row is None:
        not_found("member")
    return row


def watch_on(ctx: Ctx) -> bool:
    row = members.get(ctx.db, ctx.user_id)
    return row is not None and bool((row.settings or {}).get("watch"))


def count(ctx: Ctx) -> int:
    n = ctx.db.scalar(
        select(func.count()).select_from(DeviceActivity).where(
            DeviceActivity.user_id == ctx.user_id
        )
    )  # fmt: skip
    return int(n or 0)


def count_days(ctx: Ctx) -> int:
    n = ctx.db.scalar(
        select(func.count()).select_from(DeviceDay).where(DeviceDay.user_id == ctx.user_id)
    )
    return int(n or 0)


def state(ctx: Ctx) -> dict[str, Any]:
    """The switch, how much is kept, and the text a member agrees to when switching on.
    ``days``: nights from the owner's Garmin key (0 for everyone else)."""
    return {
        "on": watch_on(ctx),
        "activities": count(ctx),
        "days": count_days(ctx),
        "consent": {"version": WATCH_CONSENT_VERSION, "text": WATCH_CONSENT},
        "max_bytes": MAX_BYTES,
    }


def set_watch(ctx: Ctx, on: bool) -> dict[str, Any]:
    """Switch watch data on (the member said yes to :data:`WATCH_CONSENT`) or off. Off keeps
    what is there; :func:`delete_all_for` removes it."""
    row = _member(ctx)
    settings = dict(row.settings or {})
    if bool(settings.get("watch")) != on:
        now = ctx.now()
        row.settings = settings | {"watch": on}
        row.updated_at = now
        ctx.db.flush()
        members.audit(
            ctx.db, "watch_on" if on else "watch_off", now, actor_id=row.id, subject_id=row.id,
            detail=WATCH_CONSENT_VERSION if on else None,
        )  # fmt: skip
        ctx.db.commit()
    return state(ctx)


# --- storing and matching -------------------------------------------------------------------


def local_day(ctx: Ctx, at: datetime) -> date:
    """The date of a naive-UTC time in the module's zone (where sessions are dated)."""
    return at.replace(tzinfo=UTC).astimezone(ZoneInfo(ctx.config.tz)).date()


def _own(ctx: Ctx, activity_id: int) -> DeviceActivity:
    row = ctx.db.get(DeviceActivity, activity_id)
    if row is None or row.user_id != ctx.user_id:
        not_found("activity")
    return row


def _strength_near(ctx: Ctx, day: date, but: int | None = None) -> list[Workout]:
    """The member's strength sessions of ``day`` and the days next to it that hold no watch
    activity yet (``but``: this activity's own session still counts as free)."""
    taken = select(DeviceActivity.workout_id).where(
        DeviceActivity.user_id == ctx.user_id, DeviceActivity.workout_id.is_not(None)
    )
    if but is not None:
        taken = taken.where(DeviceActivity.id != but)
    return list(
        ctx.db.scalars(
            select(Workout)
            .where(
                Workout.user_id == ctx.user_id,
                Workout.kind == "strength",
                Workout.date >= day - timedelta(days=1),
                Workout.date <= day + timedelta(days=1),
                Workout.id.not_in(taken),
            )
            .order_by(Workout.date, Workout.id)
        )
    )


def _window(ctx: Ctx, w: Workout) -> dev.Session:
    end = w.finished_at
    if end is None:  # still open: up to its last logged set
        end = ctx.db.scalar(
            select(func.max(WorkoutSet.done_at))
            .join(WorkoutExercise, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
            .where(WorkoutExercise.workout_id == w.id)
        )
    return dev.Session(w.id, w.date, w.started_at, end)


def _as_activity(row: DeviceActivity) -> Activity:
    """Enough of a stored row for the matcher (its sport and its window)."""
    return Activity(row.sport, row.started_at, row.duration_s, row.duration_s)


def _auto_match(ctx: Ctx, row: DeviceActivity, activity: Activity) -> list[Workout]:
    """Run the matcher for a row that waits. Returns the sessions to ask about, if it asks."""
    day = local_day(ctx, row.started_at)
    near = _strength_near(ctx, day, but=row.id)
    verdict = dev.match(activity, [_window(ctx, w) for w in near], day)
    if isinstance(verdict, int):
        row.workout_id, row.match = verdict, "auto"
        return []
    if isinstance(verdict, Ask):
        return [w for w in near if w.id in verdict.candidates]
    return []


def candidates(ctx: Ctx, row: DeviceActivity) -> list[dict[str, Any]]:
    """Sessions the member may put this activity on: strength, that day or next to it, with no
    watch activity of their own yet."""
    if row.sport != dev.STRENGTH:
        return []
    near = _strength_near(ctx, local_day(ctx, row.started_at), but=row.id)
    return [
        {"workout_id": w.id, "date": w.date.isoformat(), "name": w.name}
        for w in near
        if w.id != row.workout_id
    ][:6]


def _planned_rests(ctx: Ctx, workout_id: int) -> list[int]:
    """The plan's rest after each logged working set of a session (the planned sets when none
    is logged yet)."""
    rows = ctx.db.execute(
        select(WorkoutExercise.rest_s, WorkoutExercise.sets_planned, func.count(WorkoutSet.id))
        .outerjoin(
            WorkoutSet,
            (WorkoutSet.workout_exercise_id == WorkoutExercise.id)
            & WorkoutSet.done.is_(True)
            & WorkoutSet.is_warmup.is_(False),
        )
        .where(WorkoutExercise.workout_id == workout_id)
        .group_by(WorkoutExercise.id)
    ).all()
    logged = any(n for _, _, n in rows)
    out: list[int] = []
    for rest_s, planned, n in rows:
        out += [int(rest_s)] * int(n if logged else planned)
    return out


def out(ctx: Ctx, row: DeviceActivity, sets: bool = False) -> dict[str, Any]:
    """An activity as the API and the bot show it. ``kcal_rough``: a watch's calories are an
    estimate and are always shown as one. ``planned_rest_s`` only next to a session."""
    spans = [SetSpan(**s) for s in (row.sets or [])]
    planned = _planned_rests(ctx, row.workout_id) if row.workout_id is not None else []
    _, planned_s = dev.rest_stats(spans, planned)
    body: dict[str, Any] = {
        "id": row.id,
        "source": row.source,
        "device": row.device,
        "sport": row.sport,
        "sport_label": dev.SPORT_WORDS.get(row.sport, dev.SPORT_WORDS["other"]),
        "date": local_day(ctx, row.started_at).isoformat(),
        "started_at": iso(row.started_at),
        "duration_s": row.duration_s,
        "moving_s": row.moving_s,
        "avg_hr": row.avg_hr,
        "max_hr": row.max_hr,
        "kcal": row.kcal,
        "kcal_rough": row.kcal is not None,
        "zones": list(row.zones) if row.zones else None,
        "aerobic_te": num(row.aerobic_te),
        "anaerobic_te": num(row.anaerobic_te),
        "load": row.load,
        "sets_n": row.sets_n,
        "avg_rest_s": row.avg_rest_s,
        "planned_rest_s": planned_s,
        "workout_id": row.workout_id,
        "match": row.match,
    }
    if sets:
        body["sets"] = list(row.sets or [])
    return body


def require_watch(ctx: Ctx) -> None:
    if not watch_on(ctx):
        fail(409, "watch_off", "Watch data is off: switch it on first")


def store(ctx: Ctx, activity: Activity, external_id: str, source: str) -> dict[str, Any]:
    """Keep one activity, once: the same file (``external_id``) or the same start and duration
    again answers the row that is there (``duplicate``). Then the matcher runs. ``candidates``
    lists the sessions to ask about when it could not decide."""
    require_watch(ctx)
    now = ctx.now()
    if activity.started_at > now + timedelta(days=1):
        raise FitRefused("clock")
    same = ctx.db.scalar(
        select(DeviceActivity)
        .where(
            DeviceActivity.user_id == ctx.user_id,
            (DeviceActivity.external_id == external_id)
            | (
                (DeviceActivity.started_at == activity.started_at)
                & DeviceActivity.duration_s.between(
                    activity.duration_s - SAME_DURATION_S, activity.duration_s + SAME_DURATION_S
                )
            ),
        )
        .order_by(DeviceActivity.id)
        .limit(1)
    )
    if same is not None:
        ask = candidates(ctx, same) if same.match == "none" else []
        return out(ctx, same, sets=True) | {"duplicate": True, "candidates": ask}
    if count(ctx) >= MAX_ACTIVITIES:
        fail(409, "too_many", f"{MAX_ACTIVITIES} watch activities at most")
    real_rest, _ = dev.rest_stats(activity.sets, ())
    row = DeviceActivity(
        user_id=ctx.user_id,
        source=source,
        external_id=external_id,
        device=activity.device,
        sport=activity.sport,
        started_at=activity.started_at,
        duration_s=activity.duration_s,
        moving_s=activity.moving_s,
        avg_hr=activity.avg_hr,
        max_hr=activity.max_hr,
        kcal=activity.kcal,
        zones=list(activity.zones) if activity.zones else None,
        aerobic_te=activity.aerobic_te,
        anaerobic_te=activity.anaerobic_te,
        load=activity.load,
        sets=[
            {"start_s": s.start_s, "duration_s": s.duration_s, "kind": s.kind, "reps": s.reps,
             "weight_kg": s.weight_kg}
            for s in activity.sets
        ] or None,
        sets_n=activity.sets_n,
        avg_rest_s=real_rest,
        workout_id=None,
        match="none",
        created_at=now,
    )  # fmt: skip
    ctx.db.add(row)
    ctx.db.flush()
    asked = _auto_match(ctx, row, activity)
    ctx.db.commit()
    ask = [{"workout_id": w.id, "date": w.date.isoformat(), "name": w.name} for w in asked]
    return out(ctx, row, sets=True) | {"duplicate": False, "candidates": ask}


def ingest_fit(ctx: Ctx, data: bytes, source: str = SOURCE_FILE) -> dict[str, Any]:
    """A sent file becomes one stored activity next to its session. Needs the member's switch
    (409 ``watch_off``, before the file is read); raises :class:`FitRefused` for a file that
    is not taken. The bytes are dropped when this returns."""
    require_watch(ctx)
    activity, digest = read_upload(data)
    return store(ctx, activity, digest, source)


def rematch(ctx: Ctx, activity_id: int, workout_id: int | None) -> dict[str, Any]:
    """The member's own word: this activity belongs to that session, or to none of them
    (``None``; it is never matched by itself again). A session holds one activity: the one it
    held goes back to waiting."""
    row = _own(ctx, activity_id)
    if workout_id is not None:
        w = ctx.db.get(Workout, workout_id)
        if w is None or w.user_id != ctx.user_id:
            not_found("workout")
        if row.sport != dev.STRENGTH or w.kind != "strength":  # a run is never on a session
            fail(409, "not_strength", "Only a strength activity goes next to a strength session")
        ctx.db.execute(
            update(DeviceActivity)
            .where(
                DeviceActivity.user_id == ctx.user_id,
                DeviceActivity.workout_id == workout_id,
                DeviceActivity.id != row.id,
            )
            .values(workout_id=None, match="none")
        )
    row.workout_id, row.match = workout_id, "manual"
    ctx.db.commit()
    return out(ctx, row, sets=True) | {"candidates": candidates(ctx, row)}


def settle(ctx: Ctx) -> int:
    """Match what waits: a strength activity sent before its session was logged finds it once
    the session is there. Flushes; the caller commits. Returns how many were matched."""
    since = ctx.now() - timedelta(days=SETTLE_DAYS)
    rows = ctx.db.scalars(
        select(DeviceActivity)
        .where(
            DeviceActivity.user_id == ctx.user_id,
            DeviceActivity.match == "none",
            DeviceActivity.workout_id.is_(None),
            DeviceActivity.sport == dev.STRENGTH,
            DeviceActivity.started_at >= since,
        )
        .order_by(DeviceActivity.started_at, DeviceActivity.id)
    ).all()
    matched = 0
    for row in rows:
        _auto_match(ctx, row, _as_activity(row))
        if row.workout_id is not None:
            matched += 1
            ctx.db.flush()  # the next one sees this session as taken
    return matched


def detach(ctx: Ctx, workout_id: int) -> None:
    """A session that is deleted lets its activity go back to waiting. Flushes."""
    ctx.db.execute(
        update(DeviceActivity)
        .where(DeviceActivity.user_id == ctx.user_id, DeviceActivity.workout_id == workout_id)
        .values(workout_id=None, match="none")
    )
    ctx.db.flush()


def for_workout(ctx: Ctx, w: Workout) -> dict[str, Any] | None:
    """The watch activity that stands next to a session (``workout_out``'s ``device``)."""
    row = ctx.db.scalar(
        select(DeviceActivity)
        .where(DeviceActivity.user_id == ctx.user_id, DeviceActivity.workout_id == w.id)
        .order_by(DeviceActivity.id)
        .limit(1)
    )
    return out(ctx, row) if row is not None else None


def get(ctx: Ctx, activity_id: int) -> dict[str, Any]:
    row = _own(ctx, activity_id)
    return out(ctx, row, sets=True) | {"candidates": candidates(ctx, row)}


def listed(ctx: Ctx, start: date | None = None, end: date | None = None) -> dict[str, Any]:
    """The member's activities, newest first (by local date when a range is given)."""
    q = select(DeviceActivity).where(DeviceActivity.user_id == ctx.user_id)
    zone = ZoneInfo(ctx.config.tz)

    def utc(day: date) -> datetime:
        local = datetime(day.year, day.month, day.day, tzinfo=zone)
        return local.astimezone(UTC).replace(tzinfo=None)

    if start is not None:
        q = q.where(DeviceActivity.started_at >= utc(start))
    if end is not None:
        q = q.where(DeviceActivity.started_at < utc(end + timedelta(days=1)))
    rows = ctx.db.scalars(
        q.order_by(DeviceActivity.started_at.desc(), DeviceActivity.id.desc()).limit(100)
    ).all()
    return {"activities": [out(ctx, r) for r in rows], "watch": watch_on(ctx)}


def delete(ctx: Ctx, activity_id: int) -> None:
    ctx.db.delete(_own(ctx, activity_id))
    ctx.db.commit()


def delete_all_for(ctx: Ctx) -> int:
    """Delete every watch activity of the member and the nights of a Garmin key (audit
    ``watch_delete``, counts only). Returns how many rows went."""
    n, days = count(ctx), count_days(ctx)
    ctx.db.execute(sql_delete(DeviceActivity).where(DeviceActivity.user_id == ctx.user_id))
    ctx.db.execute(sql_delete(DeviceDay).where(DeviceDay.user_id == ctx.user_id))
    members.audit(
        ctx.db, "watch_delete", ctx.now(), actor_id=ctx.user_id, subject_id=ctx.user_id,
        detail=f"n:{n}" + (f",days:{days}" if days else ""),
    )  # fmt: skip
    ctx.db.commit()
    return n + days


# --- the owner's Garmin key ---------------------------------------------------------
#
# Garmin's activity summary (the Personal API's ``SummarizedActivityDTO``) is data from outside:
# of its 230 fields only these are read, each type- and range-checked like a file's. Its name,
# description, places, coordinates and the owner's names are never looked at.


def _field(summary: Mapping[str, Any], name: str) -> float | None:
    v = summary.get(name)
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
        return None
    return float(v)


def garmin_id(summary: Mapping[str, Any]) -> int | None:
    """Garmin's id of the activity (a positive whole number), else ``None``."""
    v = summary.get("activityId")
    if isinstance(v, bool) or not isinstance(v, int) or not 0 < v < 2**63:
        return None
    return v


def garmin_type(summary: Mapping[str, Any]) -> str:
    """Our sport code of the summary's ``activityType.typeKey``."""
    kind = summary.get("activityType")
    return dev.garmin_sport(kind.get("typeKey") if isinstance(kind, Mapping) else None)


def garmin_start(summary: Mapping[str, Any]) -> datetime | None:
    """The start as naive UTC: ``startTimeGMT`` (``yyyy-MM-dd HH:mm:ss``, UTC without a mark),
    else ``beginTimestamp`` (milliseconds since 1970). A date outside 2010 to 2100 is none."""
    at: datetime | None = None
    text = summary.get("startTimeGMT")
    if isinstance(text, str) and len(text) <= 32:
        try:
            at = datetime.fromisoformat(text.strip().replace(" ", "T"))
        except ValueError:
            at = None
        if at is not None and at.tzinfo is not None:
            try:  # year 1 or 9999 with an offset leaves the calendar
                at = at.astimezone(UTC).replace(tzinfo=None)
            except (OverflowError, ValueError):
                at = None
    if at is None:
        ms = _field(summary, "beginTimestamp")
        if ms is not None and 0 < ms < 4_102_444_800_000:
            at = datetime.fromtimestamp(ms // 1000, UTC).replace(tzinfo=None)
    if at is None or not 2010 <= at.year <= 2100:
        return None
    return at.replace(microsecond=0)


def activity_from_garmin(summary: Mapping[str, Any]) -> Activity:
    """The activity of a Personal API summary, with no set times (only the file has them):
    totals, the five ``hrTimeInZone_n``, training effect and load. ``FitRefused("no_session")``
    when it has no usable start or duration."""
    start = garmin_start(summary)
    timer = _field(summary, "duration")
    elapsed = _field(summary, "elapsedDuration")
    timer = timer if timer is not None else elapsed
    elapsed = elapsed if elapsed is not None and timer is not None and elapsed >= timer else timer
    if start is None or timer is None or elapsed is None:
        raise FitRefused("no_session")
    if not 1 <= timer <= MAX_DURATION_S or not 1 <= elapsed <= MAX_DURATION_S:
        raise FitRefused("no_session")
    zones = [_field(summary, f"hrTimeInZone_{n}") for n in range(1, dev.ZONES + 1)]
    clean = [z if z is not None and 0 <= z <= MAX_DURATION_S else None for z in zones]
    moving = _field(summary, "movingDuration")
    maker = summary.get("manufacturer")
    return Activity(
        sport=garmin_type(summary),
        started_at=start,
        duration_s=round(timer),
        elapsed_s=round(elapsed),
        moving_s=round(moving) if moving is not None and 1 <= moving <= elapsed else None,
        avg_hr=_whole(_field(summary, "averageHR"), 25, 250),
        max_hr=_whole(_field(summary, "maxHR"), 25, 250),
        kcal=_whole(_field(summary, "calories"), 1, 30_000),
        zones=dev.five_zones(clean) if any(z is not None for z in clean) else None,
        aerobic_te=_effect(_field(summary, "aerobicTrainingEffect")),
        anaerobic_te=_effect(_field(summary, "anaerobicTrainingEffect")),
        load=_whole(_field(summary, "activityTrainingLoad"), 1, 5000),
        sets=(),
        device="Garmin device" if maker == "GARMIN" else None,  # the file names the model
    )


def read_garmin(
    summary: Mapping[str, Any], file: bytes | None = None
) -> tuple[Activity, str, str | None]:
    """(the activity, its ``external_id``, why the file was not used or ``None``). With the
    original file (Garmin's zip) the activity is read from it, exactly as a sent file is: set
    times, rest, the watch's name. Without it, or when it is refused or speaks of another time
    than the summary, the summary's totals and zones. No database: the caller holds nothing
    open while this runs. ``FitRefused("no_session")`` when neither is usable."""
    activity_id = garmin_id(summary)
    if activity_id is None:
        raise FitRefused("no_session")
    from_json = activity_from_garmin(summary)
    external_id = f"garmin:{activity_id}"
    if file is None:
        return from_json, external_id, None
    try:
        from_file, _digest = read_upload(file)
    except FitRefused as exc:
        return from_json, external_id, exc.reason
    if abs((from_file.started_at - from_json.started_at).total_seconds()) > SAME_START_S:
        return from_json, external_id, "mismatch"
    return replace(from_file, sport=from_json.sport), external_id, None


def ingest_garmin(
    ctx: Ctx, summary: Mapping[str, Any], file: bytes | None = None
) -> dict[str, Any]:
    """A Personal API activity becomes one stored activity next to its session, as a sent file
    does (the same switch, limits, matcher and answer)."""
    require_watch(ctx)
    activity, external_id, _why = read_garmin(summary, file)
    return store(ctx, activity, external_id, SOURCE_GARMIN)


def known_garmin(ctx: Ctx, summaries: Iterable[Mapping[str, Any]]) -> set[int]:
    """The ids among ``summaries`` the member has already: stored from the API, or sent as a
    file that starts within a minute of it. These are neither downloaded nor stored again."""
    ids = {i: garmin_start(s) for s in summaries if (i := garmin_id(s)) is not None}
    if not ids:
        return set()
    stored = set(
        ctx.db.scalars(
            select(DeviceActivity.external_id).where(
                DeviceActivity.user_id == ctx.user_id,
                DeviceActivity.external_id.in_([f"garmin:{i}" for i in ids]),
            )
        )
    )
    out = {i for i in ids if f"garmin:{i}" in stored}
    starts = [at for i, at in ids.items() if i not in out and at is not None]
    if starts:
        near = list(
            ctx.db.scalars(
                select(DeviceActivity.started_at).where(
                    DeviceActivity.user_id == ctx.user_id,
                    DeviceActivity.started_at >= min(starts) - timedelta(seconds=SAME_START_S),
                    DeviceActivity.started_at <= max(starts) + timedelta(seconds=SAME_START_S),
                )
            )
        )
        for i, at in ids.items():
            if at is not None and any(abs((at - n).total_seconds()) <= SAME_START_S for n in near):
                out.add(i)
    return out


# ``fitness_device_days``: the ranges a value must be in to be kept (else it is missing)
_DAY_RANGES: dict[str, tuple[int, int]] = {
    "sleep_min": (1, 24 * 60),
    "hrv_ms": (1, 300),
    "resting_hr": (25, 200),
    "body_battery_high": (0, 100),
    "body_battery_low": (0, 100),
    "stress_avg": (0, 100),  # Garmin writes -1 and -2 for "no data": out of range, missing
}


def day_values(raw: Mapping[str, Any]) -> dict[str, int | None]:
    """The six numbers of a day from what ``GarminPersonal.day`` returned (``sleep``: the
    ``DailySleepDTO``; ``hrv``: the ``hrvSummary``; ``summary``: the ``UserDailySummaryDto``),
    each a whole number inside its range or ``None``."""

    def part(name: str) -> Mapping[str, Any]:
        v = raw.get(name)
        return v if isinstance(v, Mapping) else {}

    sleep_s = _field(part("sleep"), "sleepTimeSeconds")
    found = {
        "sleep_min": sleep_s / 60 if sleep_s is not None else None,
        "hrv_ms": _field(part("hrv"), "lastNightAvg"),
        "resting_hr": _field(part("summary"), "restingHeartRate"),
        "body_battery_high": _field(part("summary"), "bodyBatteryHighestValue"),
        "body_battery_low": _field(part("summary"), "bodyBatteryLowestValue"),
        "stress_avg": _field(part("summary"), "averageStressLevel"),
    }
    return {k: _whole(v, *_DAY_RANGES[k]) for k, v in found.items()}


def store_day(ctx: Ctx, day: date, raw: Mapping[str, Any]) -> bool:
    """Keep (or refresh) one night and day of the member's watch; ``False`` when nothing in
    ``raw`` was usable (no row is written). Needs the member's switch. Commits."""
    require_watch(ctx)
    values = day_values(raw)
    if all(v is None for v in values.values()):
        return False
    row = ctx.db.get(DeviceDay, (ctx.user_id, day))
    if row is None:
        row = DeviceDay(user_id=ctx.user_id, date=day)
        ctx.db.add(row)
    for name, value in values.items():
        setattr(row, name, value)
    row.fetched_at = ctx.now()
    ctx.db.commit()
    return True


def nights(ctx: Ctx, day: date) -> list[Night]:
    """The member's rows from 28 days before ``day`` to ``day`` (one query)."""
    rows = ctx.db.scalars(
        select(DeviceDay).where(
            DeviceDay.user_id == ctx.user_id,
            DeviceDay.date >= day - timedelta(days=dev.BASELINE_DAYS),
            DeviceDay.date <= day,
        )
    )
    return [Night(r.date, r.sleep_min, r.hrv_ms, r.resting_hr) for r in rows]


def recovery(ctx: Ctx, day: date) -> str | None:
    """The recovery sentence for ``day`` (``Today`` and the preview, field ``recovery``): only
    for the member's own today, only with the watch switch on, only from the member's own
    nights. Reads, never writes; no target changes with it."""
    if day != ctx.today or not watch_on(ctx):
        return None
    return dev.recovery_hint(nights(ctx, day), day)
