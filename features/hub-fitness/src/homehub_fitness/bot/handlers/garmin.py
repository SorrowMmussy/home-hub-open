"""The owner's sessions from Garmin, by themselves.

A cycle job, only with ``HUB_FITNESS_GARMIN=personal``. Off (the default) it returns at once: no
key is read and no connection is opened. It pulls the data of **one** member,
``HUB_FITNESS_GARMIN_MEMBER`` (default: the fitness owner), with that member's own Personal API
key (``HUB_FITNESS_GARMIN_KEY_FILE``): Garmin's terms let a personal key serve only the person
who made it. Nothing is pulled while that member's watch switch (``settings.watch``) is off.

**When** (module time; at most one scan a minute, each looks at the clock and the database):

- *after a session*: a strength session of the member whose finish (or last logged set) is
  between 10 minutes and 3 hours old and that has no watch activity yet: the activity list of
  that day and the day before, every 15 minutes, until one lands on it or the 3 hours are over;
- *the catch-up*: once a day from 06:00, the list of the last 3 days (a session logged late, a
  watch that synced late);
- *the night*: once a day from 06:00, the night that ended today: sleep first (one request);
  when the watch has not synced it yet, again every 2 hours, 4 tries; with the night there,
  HRV and the day's summary (resting heart rate, Body Battery, stress).

**A pull**: for each strength activity of the list not seen before (the state's ``seen`` ids
and ``devices.known_garmin``: one already stored, or sent as a file), at most 3 a pull: the
original file (Garmin's zip), read with the limits of a sent file and with no transaction open,
then one short transaction stores it (``devices.store``: the same matcher, so it lands on its
session or asks), then the owner gets the same reply a sent file gets, in the private chat,
protected and never kept in the outbox (it holds heart-rate numbers). A run or a ride is not
kept: this is a lifting log. A file that is refused gives the summary's totals instead.

**Limits** (Garmin publishes none): at most 30 requests a day, the token exchange counted
(state ``calls``); a 429 waits for Garmin's ``Retry-After`` (15 minutes without one); the
second 429 of a day stops the pulls until tomorrow; no answer (network, 5xx) waits 15 minutes.

**The key** is read from its file before each run and lives only in the client (memory). A
refused key (``KeyExpired``: ended, deleted): state ``key_expired``, one line to its owner (sent
when the state turns, so once) and no request until the key file changes (its time or size: a
new secret), or once a day from 06:00, when one exchange checks whether it works again.

State: ``fitness_bot_state["garmin"]`` (ids, dates, counts and codes only) and the ``garmin``
part of ``fitness_bot_state["outbound"]`` (``{mode, state, last_pull_at}`` for
``GET /agent/outbound``). Log lines hold the member id, counts, codes and status numbers;
never the key, the token, a heart rate or anything of an activity.
"""

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from homehub_fitness.bot import render_devices as rdv
from homehub_fitness.bot import texts
from homehub_fitness.bot.context import Out
from homehub_fitness.bot.telegram import NetworkError, TelegramError, message_payload
from homehub_fitness.engine import device as dev
from homehub_fitness.models import DeviceActivity, Member, Workout, WorkoutExercise, WorkoutSet
from homehub_fitness.outbound.garmin_personal import (
    RUN_MAX_S,
    GarminError,
    GarminPersonal,
    KeyExpired,
    RateLimited,
)
from homehub_fitness.services import devices, group, members
from homehub_fitness.services.common import FitnessError

if TYPE_CHECKING:
    from homehub_fitness.bot.runner import Runner

log = logging.getLogger("homehub_fitness.bot")

STATE = "garmin"
SCAN_EVERY = 60.0  # seconds between two looks at the clock
PULL_EVERY = timedelta(minutes=15)
SETTLE = timedelta(minutes=10)  # a session's end this recent: the watch may not have synced
PULL_FOR = timedelta(hours=3)
MORNING = time(6, 0)  # the catch-up and the night, module time
NIGHT_EVERY = timedelta(hours=2)
NIGHT_TRIES = 4
CATCHUP_DAYS = 3
MAX_CALLS = 30  # requests a day, the token exchange counted
MAX_FILES = 3  # original files a pull
MAX_SEEN = 100  # activity ids remembered as done
AWAY_WAIT = 15 * 60.0  # no answer: the next try after 15 minutes
NO_KEY_WAIT = 3600.0  # no key file: looked for again after an hour
# the runner's memory (monotonic seconds; the client and its key file's stamp)
SCAN, WAIT, CLIENT, PUBLISHED = "garmin_scan", "garmin_wait_until", "garmin_client", "garmin_pub"
Factory = Callable[..., GarminPersonal]  # (key, *, clock) -> a client


@dataclass
class Plan:
    """What one run does: the list's date range (``None``: no list) and the night's date."""

    since: date | None = None
    until: date | None = None
    catchup: bool = False
    night: date | None = None
    sessions: list[int] = field(default_factory=list)  # strength sessions waiting for theirs


def _local(runner: "Runner", now: datetime) -> datetime:
    zone = ZoneInfo(runner.runtime.config.tz)
    return now.replace(tzinfo=UTC).astimezone(zone).replace(tzinfo=None)


def _when(text: Any) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _key_stamp(path: Any) -> str | None:
    """The key file's time and size: a new secret changes them. Never its content."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return f"{st.st_mtime_ns}:{st.st_size}"


def _read_key(path: Any) -> str | None:
    try:
        with open(path, encoding="utf-8") as f:
            key = f.read(4096).strip()
    except (OSError, UnicodeDecodeError):
        return None
    return key or None


# --- the state ------------------------------------------------------------------------------


def load_state(db: Any) -> dict[str, Any]:
    row = group.get_state(db, STATE)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


def _save(runner: "Runner", value: dict[str, Any], now: datetime) -> None:
    with runner.session() as db:
        group.put_state(db, STATE, value, now)
        db.commit()


def _fresh_day(value: dict[str, Any], today: date, member_id: int) -> dict[str, Any]:
    """The day's counters start again on a new module day; another member starts clean."""
    if value.get("member") != member_id:
        value = {"member": member_id}
    if value.get("day") != today.isoformat():
        value |= {"day": today.isoformat(), "calls": 0, "rate_limited": 0, "night_tries": 0}
        if value.get("state") in ("rate_limited", "daily_cap"):
            value["state"] = "ok"
    return value


def _publish(runner: "Runner", value: dict[str, Any]) -> None:
    runner.publish_outbound(
        garmin={
            "mode": runner.runtime.config.garmin,
            "state": value.get("state"),
            "last_pull_at": value.get("last_pull_at"),
        }
    )
    runner.memory[PUBLISHED] = (value.get("state"), value.get("last_pull_at"))


def _set_state(value: dict[str, Any], state: str, error: str | None) -> None:
    value["state"], value["error"] = state, error


# --- what is due ----------------------------------------------------------------------------


def _member(runner: "Runner", db: Any) -> Member | None:
    config = runner.runtime.config
    row = db.get(Member, config.garmin_member) if config.garmin_member else members.owner(db)
    return row if row is not None and row.status == "active" else None


def _owner_moved(runner: "Runner", before: dict[str, Any], member_id: int) -> bool:
    """The key is one person's own (Garmin's terms): with ``HUB_FITNESS_GARMIN_MEMBER`` unset it
    follows the fitness owner it first pulled for, and stops when that role moved to someone
    else (the next owner's rows would get the earlier owner's sessions and nights)
    until the variable names the member."""
    pinned = before.get("member")
    return (
        not runner.runtime.config.garmin_member
        and isinstance(pinned, int)
        and pinned > 0
        and member_id != pinned
    )


def _waiting_sessions(db: Any, member_id: int, now: datetime, today: date) -> list[int]:
    """Strength sessions of today and yesterday that ended 10 minutes to 3 hours ago (their
    finish, or their last logged set while open) and hold no watch activity."""
    last_set = (
        select(func.max(WorkoutSet.done_at))
        .join(WorkoutExercise, WorkoutSet.workout_exercise_id == WorkoutExercise.id)
        .where(WorkoutExercise.workout_id == Workout.id)
        .scalar_subquery()
    )
    taken = select(DeviceActivity.workout_id).where(
        DeviceActivity.user_id == member_id, DeviceActivity.workout_id.is_not(None)
    )
    rows = db.execute(
        select(Workout.id, Workout.finished_at, last_set).where(
            Workout.user_id == member_id,
            Workout.kind == "strength",
            Workout.date >= today - timedelta(days=1),
            Workout.date <= today,
            Workout.id.not_in(taken),
        )
    ).all()
    out: list[int] = []
    for workout_id, finished, last in rows:
        end = finished or last
        if end is not None and SETTLE <= now - end <= PULL_FOR:
            out.append(int(workout_id))
    return sorted(out)


def plan(runner: "Runner", db: Any, value: dict[str, Any], member_id: int, now: datetime) -> Plan:
    """What is due now, from the clock, the state and the member's sessions (no network)."""
    local = _local(runner, now)
    today = local.date()
    morning = local.time() >= MORNING
    p = Plan()
    p.sessions = _waiting_sessions(db, member_id, now, today)
    last_list = _when(value.get("list_at"))
    if p.sessions and (last_list is None or now - last_list >= PULL_EVERY):
        p.since, p.until = today - timedelta(days=1), today
    if morning and value.get("catchup") != today.isoformat():
        p.since, p.until, p.catchup = today - timedelta(days=CATCHUP_DAYS - 1), today, True
    tried = _when(value.get("night_at"))
    if (
        morning
        and value.get("night") != today.isoformat()
        and int(value.get("night_tries") or 0) < NIGHT_TRIES
        and (tried is None or now - tried >= NIGHT_EVERY)
    ):
        p.night = today
    return p


# --- the job --------------------------------------------------------------------------------


def due(runner: "Runner") -> None:
    """A cycle job: the owner's activities and night when they are due (see the module text)."""
    config = runner.runtime.config
    if config.garmin != "personal":
        return
    mono = runner.clock.monotonic()
    if mono - float(runner.memory.get(SCAN, float("-inf"))) < SCAN_EVERY:
        return
    runner.memory[SCAN] = mono
    if mono < float(runner.memory.get(WAIT, float("-inf"))):
        return
    now = runner.clock.now()
    today = runner.bot.today(now)
    with runner.session() as db:
        member = _member(runner, db)
        before = load_state(db)
        member_id = member.id if member is not None else 0
        watch = member is not None and bool((member.settings or {}).get("watch"))
        moved = _owner_moved(runner, before, member_id)
        value = dict(before) if moved else _fresh_day(dict(before), today, member_id)
        todo = plan(runner, db, value, member_id, now) if watch and not moved else Plan()
        db.rollback()  # reads only
    try:
        if moved:
            _set_state(value, "member_changed", None)
            log.info("garmin: the fitness owner changed; set HUB_FITNESS_GARMIN_MEMBER")
        else:
            _run(runner, value, member_id, watch, todo, now, today)
    finally:
        if value != before:
            _save(runner, value, now)
        if runner.memory.get(PUBLISHED) != (value.get("state"), value.get("last_pull_at")):
            _publish(runner, value)


def _run(
    runner: "Runner", value: dict[str, Any], member_id: int, watch: bool, todo: Plan,
    now: datetime, today: date,
) -> None:  # fmt: skip
    config = runner.runtime.config
    if not member_id:
        _set_state(value, "no_member", None)
        return
    if not watch:
        _set_state(value, "watch_off", None)
        return
    if value.get("state") == "rate_limited":
        return  # the second 429 of the day: nothing until tomorrow (_fresh_day)
    stamp = _key_stamp(config.garmin_key_file)
    check = False  # only one exchange: does the key work (again)?
    if value.get("state") == "key_expired":
        changed = stamp != value.get("key_stamp")
        morning = _local(runner, now).time() >= MORNING
        if not changed and not (morning and value.get("stopped_on") != today.isoformat()):
            return
        if not changed:
            todo = Plan()  # the daily check of the same key: one exchange, nothing else
        check = todo.since is None and todo.night is None
    elif todo.since is None and todo.night is None:
        return
    calls_left = MAX_CALLS - int(value.get("calls") or 0)
    if calls_left <= 0:
        _set_state(value, "daily_cap", None)
        return
    client = _client(runner, config.garmin_key_file, stamp)
    if client is None:
        _set_state(value, "no_key", None)
        runner.memory[WAIT] = runner.clock.monotonic() + NO_KEY_WAIT
        return
    start = client.calls
    client.budget = start + calls_left
    client.deadline = client.now() + RUN_MAX_S
    try:
        if check:
            client.token()
        _pull(runner, client, value, member_id, todo, now)
        _set_state(value, "ok", None)
        value["last_pull_at"] = now.isoformat()
    except KeyExpired:
        _expired(runner, value, member_id, stamp, now, today)
    except RateLimited as exc:
        value["rate_limited"] = int(value.get("rate_limited") or 0) + 1
        if value["rate_limited"] >= 2:
            _set_state(value, "rate_limited", "429")
        else:
            _set_state(value, "backoff", "429")
            runner.memory[WAIT] = runner.clock.monotonic() + exc.retry_after
        log.info("garmin: member %s: 429 (%d today)", member_id, value["rate_limited"])
    except GarminError as exc:
        if exc.code == "limit":
            _set_state(value, "daily_cap", None)
        else:
            _set_state(value, "away", exc.code)
            runner.memory[WAIT] = runner.clock.monotonic() + AWAY_WAIT
        log.info("garmin: member %s: %s %s", member_id, exc.code, exc.status or "")
    except Exception as exc:  # an answer the reader did not foresee: wait, never loop
        _set_state(value, "away", "bug")
        runner.memory[WAIT] = runner.clock.monotonic() + AWAY_WAIT
        log.warning("garmin: member %s: %s", member_id, type(exc).__name__)
    finally:
        value["calls"] = int(value.get("calls") or 0) + client.calls - start


def _client(runner: "Runner", path: Any, stamp: str | None) -> GarminPersonal | None:
    """The client of the key in its file: kept while the file is unchanged (it holds the token
    in memory), made again when the file changed; ``None`` without a key."""
    held = runner.memory.get(CLIENT)
    if isinstance(held, tuple) and held[0] == stamp and stamp is not None:
        return held[1]  # type: ignore[no-any-return]
    key = _read_key(path)
    if key is None:
        runner.memory.pop(CLIENT, None)
        return None
    clock = runner.clock

    def wall() -> float:
        return clock.now().replace(tzinfo=UTC).timestamp()

    client = runner.garmin_factory(key, clock=wall)
    del key
    runner.memory[CLIENT] = (stamp, client)
    return client


def _expired(
    runner: "Runner", value: dict[str, Any], member_id: int, stamp: str | None, now: datetime,
    today: date,
) -> None:  # fmt: skip
    """The key no longer works: stop, and tell its owner once (when the state turns)."""
    turned = value.get("state") != "key_expired"
    _set_state(value, "key_expired", "401")
    value["key_stamp"], value["stopped_on"] = stamp, today.isoformat()
    runner.memory.pop(CLIENT, None)
    log.info("garmin: member %s: the key was refused", member_id)
    if not turned:
        return
    with runner.session() as db:
        member = db.get(Member, member_id)
        if member is not None and member.tg_user_id is not None:
            body = {"text": texts.GARMIN_KEY_EXPIRED, "parse_mode": "HTML"}
            group.enqueue(db, member.tg_user_id, "sendMessage", body, now)
            db.commit()


# --- a run ----------------------------------------------------------------------------------


def _ctx(runner: "Runner", db: Any, member_id: int, now: datetime) -> Any:
    return runner.runtime.ctx_for(db, member_id, today=runner.bot.today(now), now=lambda: now)


def _pull(
    runner: "Runner", client: GarminPersonal, value: dict[str, Any], member_id: int, todo: Plan,
    now: datetime,
) -> None:  # fmt: skip
    if todo.since is not None and todo.until is not None:
        summaries = client.activities(todo.since, todo.until)
        value["list_at"] = now.isoformat()
        if todo.catchup:
            value["catchup"] = todo.until.isoformat()
        _activities(runner, client, value, member_id, summaries, now)
    if todo.night is not None:
        _night(runner, client, value, member_id, todo.night, now)


def _activities(
    runner: "Runner", client: GarminPersonal, value: dict[str, Any], member_id: int,
    summaries: list[dict[str, Any]], now: datetime,
) -> None:  # fmt: skip
    seen = [i for i in value.get("seen") or [] if isinstance(i, int)]
    strength = [
        s for s in summaries
        if devices.garmin_type(s) == dev.STRENGTH and devices.garmin_id(s) is not None
    ]  # fmt: skip
    fresh = [s for s in strength if devices.garmin_id(s) not in seen]
    if fresh:
        with runner.session() as db:
            ctx = _ctx(runner, db, member_id, now)
            known = devices.known_garmin(ctx, fresh)
            db.rollback()
        seen += sorted(known)
        fresh = [s for s in fresh if devices.garmin_id(s) not in known]
    stored = 0
    for summary in sorted(fresh, key=lambda s: devices.garmin_start(s) or now)[:MAX_FILES]:
        activity_id = devices.garmin_id(summary)
        if activity_id is None:  # pragma: no cover - filtered above
            continue
        data = _file(client, activity_id, member_id)
        try:
            activity, external_id, why = devices.read_garmin(summary, data)
        except devices.FitRefused as exc:
            log.info("garmin: member %s: an activity was refused: %s", member_id, exc.reason)
            seen.append(activity_id)
            continue
        finally:
            del data  # the file is gone from here on; only the numbers are kept
        if why is not None:
            log.info("garmin: member %s: the file was not used: %s", member_id, why)
        new, reply = _store(runner, member_id, activity, external_id, now)
        seen.append(activity_id)
        stored += new
        _show(runner, member_id, reply)
    value["seen"] = seen[-MAX_SEEN:]
    log.info("garmin: member %s: %d listed, %d new", member_id, len(summaries), stored)


def _file(client: GarminPersonal, activity_id: int, member_id: int) -> bytes | None:
    """The original file, or ``None`` when Garmin will not give this one (the summary's totals
    are kept then). No answer, a 429 or a refused key go up: the whole pull is tried later."""
    try:
        return client.activity_file(activity_id)
    except (KeyExpired, RateLimited):
        raise
    except GarminError as exc:
        if exc.code in ("network", "server", "limit"):
            raise
        log.info("garmin: member %s: no file: %s %s", member_id, exc.code, exc.status or "")
        return None


def _store(
    runner: "Runner", member_id: int, activity: dev.Activity, external_id: str, now: datetime
) -> tuple[bool, Out | None]:
    """Store one activity (one short transaction): whether it is new, and the reply to show
    (``None`` when it was there already, or the member has no private chat with the bot)."""
    with runner.session() as db:
        ctx = _ctx(runner, db, member_id, now)
        try:
            out = devices.store(ctx, activity, external_id, devices.SOURCE_GARMIN)
        except (devices.FitRefused, FitnessError) as exc:  # the switch went off, the limit
            db.rollback()
            log.info("garmin: member %s: not stored: %s", member_id, type(exc).__name__)
            return False, None
        member = db.get(Member, member_id)
        chat = member.tg_user_id if member is not None and member.can_dm else None
        reply: Out | None = None
        if not out.get("duplicate") and chat is not None:
            w = db.get(Workout, out["workout_id"]) if out["workout_id"] is not None else None
            session = (w.date.isoformat(), w.name) if w is not None else None
            text, buttons = rdv.summary(out, session, out.get("candidates") or ())
            body = message_payload(
                chat, f"{texts.GARMIN_PULLED}\n{text}", buttons, protect_content=True
            )
            reply = Out("sendMessage", body, keep=False)
        db.commit()
    return not out.get("duplicate"), reply


def _show(runner: "Runner", member_id: int, reply: Out | None) -> None:
    """The reply a sent file gets, in the member's private chat: protected, never kept in the
    outbox (heart-rate numbers). Lost when Telegram cannot be reached."""
    if reply is None:
        return
    try:
        runner.send(reply)
    except (TelegramError, NetworkError) as exc:
        log.info("garmin: member %s: the reply was not sent: %s", member_id, type(exc).__name__)


def _night(
    runner: "Runner", client: GarminPersonal, value: dict[str, Any], member_id: int, day: date,
    now: datetime,
) -> None:  # fmt: skip
    raw = client.day(day)
    value["night_at"] = now.isoformat()
    if raw is None:
        value["night_tries"] = int(value.get("night_tries") or 0) + 1
        log.info("garmin: member %s: no night yet (%d)", member_id, value["night_tries"])
        return
    with runner.session() as db:
        ctx = _ctx(runner, db, member_id, now)
        try:
            kept = devices.store_day(ctx, day, raw)
        except FitnessError:  # the switch went off in between
            db.rollback()
            kept = False
    value["night"] = day.isoformat()
    log.info("garmin: member %s: night %s", member_id, "kept" if kept else "empty")
