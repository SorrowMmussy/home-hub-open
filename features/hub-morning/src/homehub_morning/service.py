"""Database work behind the routes. Callers commit.

Every session given here is bound to one person's private space (``homehub.core.scope``): the
guard adds ``space_id`` to each query, so only the two composite-key lookups name the space.

The flow is small on purpose. A day's plan is the one thing (rank 1) and up to two extras. What is
not done when a day ends goes back to the inbox without a word: at the evening check-in, or when
the next day is planned, whichever comes first. Nothing is ever "overdue".
"""

from datetime import date, datetime, timedelta

from fastapi import HTTPException, status
from homehub.core.scope import space_id_of
from homehub.core.security import utcnow
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from homehub_morning import logic
from homehub_morning.models import (
    BACKLOG,
    DONE,
    INBOX,
    LATER,
    MIT_DONE,
    MIT_MISSED,
    PLANNED,
    Day,
    Item,
    Mit,
    MorningSettings,
)
from homehub_morning.schemas import (
    AgentStatus,
    DayOut,
    HistoryDay,
    HistoryOut,
    ItemOut,
    MitOut,
    Pick,
    SettingsOut,
    ShowedUp,
    SuggestionOut,
    TodayOut,
)

BACKLOG_LIMIT = 200
TAKEN = "that one is already done or planned"
CLOSED = "that day is already closed"
FULL = "Three is the max for one day. The rest stays in the inbox."


def now() -> datetime:
    """Naive UTC, like the core. Tests replace this to move the clock."""
    return utcnow()


# ------------------------------------------------------------------------------ settings


def find_settings(db: Session) -> MorningSettings | None:
    """The person's settings row, or None before their first visit (never creates it)."""
    return db.get(MorningSettings, space_id_of(db))


def get_settings(db: Session) -> MorningSettings:
    row = find_settings(db)
    if row is None:
        row = MorningSettings(space_id=space_id_of(db))
        db.add(row)
        db.flush()
    return row


def settings_out(row: MorningSettings) -> SettingsOut:
    return SettingsOut(
        timezone=row.timezone,
        nudge_morning=row.nudge_morning,
        nudge_evening=row.nudge_evening,
    )


def today(db: Session) -> date:
    return logic.local_today(get_settings(db).timezone, now())


# ---------------------------------------------------------------------------------- days


def get_day(db: Session, day: date, create: bool = False) -> Day | None:
    row = db.get(Day, (space_id_of(db), day))
    if row is None and create:
        row = Day(space_id=space_id_of(db), date=day, mode="full")
        db.add(row)
        db.flush()
    return row


def need_day(db: Session, day: date) -> Day:
    row = get_day(db, day, create=True)
    assert row is not None  # noqa: S101 (create=True always returns a row)
    return row


def open_day(db: Session, day: date) -> Day:
    """The day's row, for a change to its plan. A day whose evening is done takes none."""
    row = need_day(db, day)
    if row.evening_done_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, CLOSED)
    return row


def day_out(row: Day) -> DayOut:
    return DayOut(
        date=row.date,
        committed_at=row.committed_at,
        evening_done_at=row.evening_done_at,
        when=row.if_then_when,
        did_it=row.did_it,
        win=row.good_thing,
    )


def showed_up_on(row: Day) -> None:
    """Picking the first thing of a day is showing up. Stamped once."""
    if row.committed_at is None:
        row.committed_at = now()
    row.updated_at = now()


# ---------------------------------------------------------------------------------- items


def need_item(db: Session, item_id: int) -> Item:
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "item not found")
    return item


def new_item(db: Session, title: str, *, state: str, source: str) -> Item:
    stamp = now()
    item = Item(title=title, state=state, source=source, created_at=stamp, updated_at=stamp)
    db.add(item)
    db.flush()
    return item


def set_state(item: Item, state: str) -> None:
    item.state = state
    item.updated_at = now()
    item.done_at = now() if state == DONE else None


def items_out(items: list[Item]) -> list[ItemOut]:
    return [
        ItemOut(
            id=i.id,
            title=i.title,
            # The old flow's "next" and "leftover" are plain inbox items now.
            state=INBOX if i.state in BACKLOG else i.state,
            created_at=i.created_at,
        )
        for i in items
    ]


def items_in(db: Session, *states: str) -> list[Item]:
    order = (Item.updated_at.desc(), Item.id.desc())
    if INBOX in states:
        order = (Item.created_at.asc(), Item.id.asc())
    return list(
        db.scalars(select(Item).where(Item.state.in_(states)).order_by(*order).limit(BACKLOG_LIMIT))
    )


def items_by_id(db: Session, ids: list[int]) -> dict[int, Item]:
    return {i.id: i for i in db.scalars(select(Item).where(Item.id.in_(ids)))}


# ----------------------------------------------------------------------------------- MITs


def need_mit(db: Session, mit_id: int) -> tuple[Mit, Item]:
    mit = db.get(Mit, mit_id)
    if mit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "MIT not found")
    item = db.get(Item, mit.item_id)
    assert item is not None  # noqa: S101 (foreign key)
    return mit, item


def mits_on(db: Session, day: date) -> list[Mit]:
    return list(db.scalars(select(Mit).where(Mit.date == day).order_by(Mit.rank, Mit.id)))


def mits_out(db: Session, mits: list[Mit]) -> list[MitOut]:
    items = items_by_id(db, [m.item_id for m in mits])
    return [
        MitOut(
            id=m.id,
            item_id=m.item_id,
            date=m.date,
            rank=m.rank,
            title=items[m.item_id].title,
            done=m.outcome == MIT_DONE,
            done_at=m.done_at,
        )
        for m in mits
    ]


def other_open_mit(db: Session, item: Item, mit: Mit) -> bool:
    found = db.scalar(
        select(func.count())
        .select_from(Mit)
        .where(Mit.item_id == item.id, Mit.id != mit.id, Mit.outcome.is_(None))
    )
    return bool(found)


def day_closed(db: Session, day: date) -> bool:
    """A day is closed once its evening is done or its open things went back to the inbox."""
    row = get_day(db, day)
    if row is not None and row.evening_done_at is not None:
        return True
    missed = db.scalar(
        select(func.count()).select_from(Mit).where(Mit.date == day, Mit.outcome == MIT_MISSED)
    )
    return bool(missed)


def mark(db: Session, mit: Mit, item: Item, done: bool) -> None:
    if done:
        mit.outcome = MIT_DONE
        mit.done_at = now()
        set_state(item, DONE)
        return
    mit.done_at = None
    closed = day_closed(db, mit.date)
    # Unticking on a closed day never reopens the day: the thing is simply back in the inbox.
    mit.outcome = MIT_MISSED if closed else None
    if other_open_mit(db, item, mit):
        set_state(item, PLANNED)  # planned on another day as well: that plan holds the item
    else:
        set_state(item, INBOX if closed else PLANNED)


def close_out(db: Session, day: date) -> None:
    """End a day: whatever is still open goes back to the inbox. Nothing is asked or flagged."""
    for mit in mits_on(db, day):
        if mit.outcome is not None:
            continue
        mit.outcome = MIT_MISSED
        mit.timer_started_at = None  # a clock left running by the old flow
        item = db.get(Item, mit.item_id)
        if item is not None and item.state == PLANNED and not other_open_mit(db, item, mit):
            set_state(item, INBOX)


def close_out_before(db: Session, day: date) -> None:
    open_days = db.scalars(
        select(Mit.date).where(Mit.date < day, Mit.outcome.is_(None)).distinct()
    ).all()
    for earlier in open_days:
        close_out(db, earlier)


def _new_mit(db: Session, day: date, item: Item, rank: int) -> Mit:
    mit = Mit(date=day, item_id=item.id, rank=rank, created_at=now())
    db.add(mit)
    set_state(item, PLANNED)
    return mit


def add_mit(db: Session, day: date, item: Item) -> Mit:
    """One more thing for the day, after what is there. The first one makes the day's plan."""
    row = open_day(db, day)
    close_out_before(db, day)
    current = mits_on(db, day)
    existing = next((m for m in current if m.item_id == item.id), None)
    if existing is not None:
        return existing
    if item.state in (DONE, PLANNED):
        raise HTTPException(status.HTTP_409_CONFLICT, TAKEN)
    if len(current) >= logic.MAX_MITS:
        raise HTTPException(status.HTTP_409_CONFLICT, FULL)
    mit = _new_mit(db, day, item, len(current) + 1)
    showed_up_on(row)
    db.flush()
    return mit


def save_plan(db: Session, day: date, picks: list[Pick], when: str | None) -> Day:
    """The morning in one go: ``picks`` in order (the one thing first), and the "when" line.

    Sent again for the same day it replaces the plan: an open thing left out goes back to the
    inbox, a finished one stays on the day (it happened). Days before it that were never closed
    are closed first, so their unfinished things can be picked again.
    """
    row = open_day(db, day)
    close_out_before(db, day)
    current = mits_on(db, day)
    items = items_by_id(db, [m.item_id for m in current])
    by_item = {m.item_id: m for m in current}
    by_title = {items[m.item_id].title: items[m.item_id] for m in reversed(current)}

    wanted: list[Item] = []
    for pick in picks:
        if pick.item_id is not None:
            item = need_item(db, pick.item_id)
            if item.id not in by_item and item.state in (DONE, PLANNED):
                raise HTTPException(status.HTTP_409_CONFLICT, TAKEN)
            if pick.title is not None and pick.title != item.title:
                item.title = pick.title
                item.updated_at = now()
        else:
            assert pick.title is not None  # noqa: S101 (validated by Pick)
            # The same words as a thing already on this day are that thing: a request sent twice
            # (a retry after a lost answer) must not make a second copy.
            item = by_title.get(pick.title) or new_item(db, pick.title, state=INBOX, source="new")
        if all(item.id != other.id for other in wanted):
            wanted.append(item)

    keep = {item.id for item in wanted}
    stays = []
    for mit in current:
        if mit.item_id in keep:
            continue
        if mit.outcome is None:
            db.delete(mit)
            set_state(items[mit.item_id], INBOX)
        else:
            stays.append(mit)
    if len(wanted) + len(stays) > logic.MAX_MITS:
        raise HTTPException(status.HTTP_409_CONFLICT, FULL)
    db.flush()

    ordered = [by_item.get(item.id) or _new_mit(db, day, item, 1) for item in wanted] + stays
    for rank, mit in enumerate(ordered, start=1):
        mit.rank = rank
    row.if_then_when = when
    showed_up_on(row)
    db.flush()
    return row


def close_evening(db: Session, day: date, did_it: str | None, win: str | None) -> Day:
    """The optional evening: the answer and the win are kept, and the day is closed.

    "Yes" ticks the one thing; "partly" and "no" leave it unfinished. Whatever is unfinished goes
    back to the inbox. Sending it again changes the answer.
    """
    row = need_day(db, day)
    close_out_before(db, day)
    mits = mits_on(db, day)
    if mits and did_it is not None:
        first = mits[0]
        if (first.outcome == MIT_DONE) != (did_it == "yes"):
            item = db.get(Item, first.item_id)
            assert item is not None  # noqa: S101 (foreign key)
            mark(db, first, item, did_it == "yes")
    close_out(db, day)
    row.did_it = did_it
    row.good_thing = win
    if row.evening_done_at is None:
        row.evening_done_at = now()
    row.updated_at = now()
    db.flush()
    return row


# ---------------------------------------------------------------------------------- today


def suggestions(db: Session, day: date, taken: set[int]) -> list[SuggestionOut]:
    """One-tap picks: what the last plan left unfinished, then the oldest inbox items."""
    out: list[SuggestionOut] = []
    seen = set(taken)
    last = db.scalar(select(func.max(Mit.date)).where(Mit.date < day))
    if last is not None:
        source = "yesterday" if last == day - timedelta(days=1) else "earlier"
        unfinished = db.scalars(
            select(Item)
            .join(Mit, Mit.item_id == Item.id)
            .where(
                Mit.date == last,
                or_(
                    # Not closed yet: the plan of that day still holds it.
                    and_(Mit.outcome.is_(None), Item.state == PLANNED),
                    and_(Mit.outcome == MIT_MISSED, Item.state.in_(BACKLOG)),
                ),
            )
            .order_by(Mit.rank, Mit.id)
        )
        for item in unfinished:
            if item.id not in seen:
                seen.add(item.id)
                out.append(SuggestionOut(item_id=item.id, title=item.title, source=source))
    for item in items_in(db, *BACKLOG):
        if len(out) >= logic.MAX_SUGGESTIONS:
            break
        if item.id not in seen:
            seen.add(item.id)
            out.append(SuggestionOut(item_id=item.id, title=item.title, source="inbox"))
    return out


def showed_up(db: Session, day: date) -> ShowedUp:
    """Days with a one thing picked, up to ``day``: this month and ever. It only grows."""
    picked = (Day.committed_at.is_not(None), Day.date <= day)
    count = select(func.count()).select_from(Day)
    return ShowedUp(
        month=db.scalar(count.where(*picked, Day.date >= logic.month_start(day))) or 0,
        total=db.scalar(count.where(*picked)) or 0,
    )


def build_today(db: Session, day: date) -> TodayOut:
    settings = get_settings(db)
    day_row = get_day(db, day)
    mits = mits_on(db, day)
    return TodayOut(
        date=day,
        local_date=logic.local_today(settings.timezone, now()),
        settings=settings_out(settings),
        day=day_out(day_row) if day_row else None,
        mits=mits_out(db, mits),
        max_mits=logic.MAX_MITS,
        suggestions=suggestions(db, day, {m.item_id for m in mits}),
        inbox=items_out(items_in(db, *BACKLOG)),
        later=items_out(items_in(db, LATER)),
        showed_up=showed_up(db, day),
    )


# -------------------------------------------------------------------------------- history


def build_history(db: Session, end: date) -> HistoryOut:
    """The done-list: the latest days with a plan, newest first. A day without one is not listed."""
    start = end - timedelta(days=logic.HISTORY_DAYS - 1)
    rows = db.execute(
        select(Mit, Item.title)
        .join(Item, Item.id == Mit.item_id)
        .where(Mit.date >= start, Mit.date <= end)
        .order_by(Mit.date.desc(), Mit.rank, Mit.id)
    ).all()
    day_rows = {
        d.date: d for d in db.scalars(select(Day).where(Day.date >= start, Day.date <= end))
    }
    by_day: dict[date, list[tuple[Mit, str]]] = {}
    for mit, title in rows:
        by_day.setdefault(mit.date, []).append((mit, title))
    days = []
    for day, plan in list(by_day.items())[: logic.HISTORY_SHOWN]:
        (first, title), extras = plan[0], plan[1:]
        row = day_rows.get(day)
        days.append(
            HistoryDay(
                date=day,
                title=title,
                done=first.outcome == MIT_DONE,
                did_it=row.did_it if row else None,
                extras_total=len(extras),
                extras_done=sum(m.outcome == MIT_DONE for m, _ in extras),
                win=row.good_thing if row else None,
            )
        )
    done = db.scalar(
        select(func.count())
        .select_from(Mit)
        .where(Mit.rank == 1, Mit.outcome == MIT_DONE, Mit.date <= end)
    )
    return HistoryOut(date=end, showed_up=showed_up(db, end), highlights_done=done or 0, days=days)


# ---------------------------------------------------------------------------------- agent


def agent_status(db: Session, settings: MorningSettings, day: date) -> AgentStatus:
    """Counts and times only, never titles or notes. Reads only (the session may be read-only)."""
    row = get_day(db, day)
    mits = mits_on(db, day)
    done_days = set(
        db.scalars(
            select(Day.date).where(
                Day.committed_at.is_not(None), Day.date <= day, Day.date > day - timedelta(400)
            )
        )
    )
    return AgentStatus(
        date=day,
        morning_done=bool(row and row.committed_at),
        evening_done=bool(row and row.evening_done_at),
        mits_total=len(mits),
        mits_done=sum(m.outcome == MIT_DONE for m in mits),
        streak=logic.streak(done_days, day),
        nudge_morning=settings.nudge_morning,
        nudge_evening=settings.nudge_evening,
        timezone=settings.timezone,
    )
