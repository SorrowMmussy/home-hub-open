"""Database work for gifts. Routes stay thin; every rule about who may see what lives here.

Two entry points guard everything. :func:`owned_calendar`: a calendar of another user (or a
missing one) is a 404, and doors, photos and ideas are only ever reached through their calendar.
:func:`owned_person` does the same for the Birthdays list and its per-year gift rows.

A day that has begun is done: :func:`complete_started_days` stores it as ``given`` before anything
reads the calendar, so what is stored is what every screen shows. It stays ``given`` from then on;
a swap can still change which gift it holds (:func:`swap_days`).
"""

import json
import shutil
from datetime import date, datetime
from functools import cache
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import delete, event, func, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from homehub_gifts import config, photos, rules
from homehub_gifts.models import (
    BOUGHT_STATUSES,
    DEFAULT_STAR_WINDOW_DAYS,
    DEFAULT_WINDOW_DAYS,
    DEFAULT_ZONE,
    GROUPS,
    MAX_ID,
    MAX_TITLE,
    Calendar,
    Door,
    GiverSettings,
    Idea,
    Person,
    PersonYear,
    Photo,
)
from homehub_gifts.schemas import (
    BirthdayOut,
    BirthdaySettings,
    BirthdaySettingsPatch,
    BirthdaysOut,
    CalendarCreate,
    CalendarDetail,
    CalendarOut,
    CalendarPatch,
    CalendarSummary,
    DoorOut,
    DoorPatch,
    GiftLine,
    IdeaIn,
    IdeaSeed,
    LastGift,
    PersonCreate,
    PersonOut,
    PersonPatch,
    PersonYearPatch,
    PrepLine,
    TodayOut,
)

SEEDS_FILE = Path(__file__).parent / "ideas.json"
# The Today card looks this many days ahead for days without a gift.
PLAN_AHEAD_DAYS = 3


def not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


def fits(number: int) -> bool:
    """An id or day the database can hold. Anything else is a 404, not an overflow (a 500)."""
    return 0 < number <= MAX_ID


# ------------------------------------------------------------------------------ calendars


def owned_calendar(db: Session, user_id: int, calendar_id: int) -> Calendar:
    """The one door into a user's data. Someone else's id answers exactly like a missing id."""
    calendar = db.get(Calendar, calendar_id) if fits(calendar_id) else None
    if calendar is None or calendar.owner_user_id != user_id:
        raise not_found()
    return calendar


def list_calendars(db: Session, user_id: int) -> list[Calendar]:
    query = (
        select(Calendar)
        .where(Calendar.owner_user_id == user_id)
        .order_by(Calendar.start_date.desc(), Calendar.id.desc())
    )
    return list(db.scalars(query))


def default_start(today: date) -> date:
    """December 1 of this year; after Christmas Eve, of the next."""
    year = today.year if today <= date(today.year, 12, 24) else today.year + 1
    return date(year, 12, 1)


def create_calendar(db: Session, user_id: int, body: CalendarCreate) -> Calendar:
    owned = db.scalar(
        select(func.count()).select_from(Calendar).where(Calendar.owner_user_id == user_id)
    )
    if (owned or 0) >= config.max_calendars_per_user():
        raise HTTPException(status.HTTP_409_CONFLICT, "You have reached the calendar limit.")
    tz = rules.zone(body.timezone)
    now = rules.naive(rules.utcnow())
    start = body.start_date or default_start(rules.local_date(rules.effective_now(tz), tz))
    calendar = Calendar(
        owner_user_id=user_id,
        title=body.title,
        recipient_name=body.recipient_name or "",
        year=start.year,
        start_date=start,
        days=body.days,
        timezone=body.timezone,
        budget_cents=body.budget_cents,
        currency=body.currency,
        status="active",
        created_at=now,
        updated_at=now,
    )
    db.add(calendar)
    db.flush()
    db.add_all(Door(calendar_id=calendar.id, day=day) for day in range(1, body.days + 1))
    db.flush()
    complete_started_days(db, calendar)  # a calendar that starts in the past
    return calendar


def _door_is_untouched(door: Door) -> bool:
    return (
        not (door.gift_name or door.notes or door.shop or door.link_url or door.photo_id)
        and door.price_cents is None
    )


def patch_calendar(db: Session, calendar: Calendar, body: CalendarPatch) -> Calendar:
    fields = body.model_fields_set
    if "days" in fields and body.days is not None and body.days != calendar.days:
        _resize(db, calendar, body.days)
    for field in fields - {"days"}:
        value = getattr(body, field)
        setattr(calendar, field, "" if field == "recipient_name" and value is None else value)
    calendar.year = calendar.start_date.year
    calendar.updated_at = rules.naive(rules.utcnow())
    db.flush()
    complete_started_days(db, calendar)  # an earlier start date or a new time zone
    return calendar


def _resize(db: Session, calendar: Calendar, days: int) -> None:
    doors = doors_of(db, calendar)
    extra = [door for door in doors if door.day > days]
    if any(not _door_is_untouched(door) for door in extra):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Days after day {days} have gifts. Clear them first.",
        )
    for door in extra:
        db.delete(door)
    have = {door.day for door in doors}
    db.add_all(
        Door(calendar_id=calendar.id, day=day) for day in range(1, days + 1) if day not in have
    )
    calendar.days = days


def delete_calendar(db: Session, calendar: Calendar, data_dir: Path) -> list[Path]:
    """Deletes the calendar and everything under it. Returns the photo files to remove once
    the transaction is committed."""
    owned = db.scalars(select(Photo).where(Photo.calendar_id == calendar.id)).all()
    files = [photos.photo_path(data_dir, p.owner_user_id, p.id) for p in owned]
    db.execute(delete(Idea).where(Idea.calendar_id == calendar.id))
    db.execute(delete(Door).where(Door.calendar_id == calendar.id))
    db.execute(delete(Photo).where(Photo.calendar_id == calendar.id))
    db.delete(calendar)
    db.flush()
    return files


def purge_user(db: Session, user_id: int, data_dir: Path) -> None:
    """The core's ``purge_user`` hook: every calendar, door, photo and idea of one giver, and
    their Birthdays list (people, per-year gifts, settings).

    Each calendar goes the way ``DELETE /calendars/{id}`` goes. The photo files (and the giver's
    photo folder) are removed only once the database transaction is committed for good: the core
    runs every hook in one transaction and rolls all of it back on any error.
    """
    files: list[Path] = []
    for calendar in list(db.scalars(select(Calendar).where(Calendar.owner_user_id == user_id))):
        files += delete_calendar(db, calendar, data_dir)
    # Nothing should be left outside a calendar; delete by owner anyway.
    db.execute(delete(Idea).where(Idea.owner_user_id == user_id))
    db.execute(delete(Photo).where(Photo.owner_user_id == user_id))
    mine = select(Person.id).where(Person.owner_user_id == user_id)
    db.execute(delete(PersonYear).where(PersonYear.person_id.in_(mine)))
    db.execute(delete(Person).where(Person.owner_user_id == user_id))
    db.execute(delete(GiverSettings).where(GiverSettings.user_id == user_id))
    db.flush()
    folder = photos.photo_path(data_dir, user_id, 0).parent

    def remove_files(_connection: Connection) -> None:
        for path in files:
            photos.remove_photo(path)
        shutil.rmtree(folder, ignore_errors=True)

    # The connection, not the session: inside the core's purge the session only joins the
    # connection's transaction, so its own commit is not final yet.
    event.listen(db.connection(), "commit", remove_files, once=True)


# ---------------------------------------------------------------------------------- doors


def doors_of(db: Session, calendar: Calendar) -> list[Door]:
    return list(db.scalars(select(Door).where(Door.calendar_id == calendar.id).order_by(Door.day)))


def get_door(db: Session, calendar: Calendar, day: int) -> Door:
    if not fits(day):
        raise not_found()
    door = db.scalar(select(Door).where(Door.calendar_id == calendar.id, Door.day == day))
    if door is None:
        raise not_found()
    return door


def _touch(calendar: Calendar, door: Door) -> None:
    now = rules.naive(rules.utcnow())
    door.updated_at = now
    calendar.updated_at = now


def patch_door(db: Session, calendar: Calendar, door: Door, body: DoorPatch) -> Door:
    fields = body.model_fields_set
    if "photo_id" in fields and body.photo_id is not None:
        photo = db.get(Photo, body.photo_id)
        if photo is None or photo.calendar_id != calendar.id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown photo.")
    for field in fields:
        setattr(door, field, getattr(body, field))
    if rules.has_started(calendar.start_date, door.day, local_today(calendar)):
        door.status = "given"  # a day that has begun is done; only later days change status
    _touch(calendar, door)
    db.flush()
    return door


def advance_door(db: Session, calendar: Calendar, door: Door) -> Door:
    """The tick in the shopping list: one step along idea → … → given."""
    door.status = rules.next_status(door.status, rules.source_of(door.source, door.link_url))
    _touch(calendar, door)
    db.flush()
    return door


def local_today(calendar: Calendar) -> date:
    """The calendar's date right now, in its own time zone (``GIFTS_FAKE_TODAY`` in tests)."""
    tz = rules.zone(calendar.timezone)
    return rules.local_date(rules.effective_now(tz), tz)


def complete_started_days(db: Session, calendar: Calendar) -> int:
    """Auto-complete: every day that has begun (00:00 of its date in the calendar's zone) is
    stored as ``given``. Idempotent, so it runs before every read; returns the rows it changed."""
    started = rules.started_days(calendar.start_date, calendar.days, local_today(calendar))
    if started == 0:
        return 0
    result = db.execute(
        update(Door)
        .where(Door.calendar_id == calendar.id, Door.day <= started, Door.status != "given")
        .values(status="given", updated_at=rules.naive(rules.utcnow()))
    )
    return int(getattr(result, "rowcount", 0) or 0)


# Everything a day holds. Only its number (and so its date) stays put in a swap.
SWAPPED = (
    "gift_name",
    "notes",
    "shop",
    "link_url",
    "price_cents",
    "source",
    "buy_by",
    "status",
    "photo_id",
)


def swap_days(db: Session, calendar: Calendar, a: int, b: int) -> None:
    """Drag and drop: days ``a`` and ``b`` trade their gift, notes, shop, link, price, source,
    buy-by date, status, photo and the ideas used for them. One transaction (the caller commits).

    A day that has begun swaps too (a different gift was handed over that day), but it is done
    and stays ``given``: only what it holds moves. So when either day has begun, no status moves.
    The begun day stays ``given`` and the other day keeps the stage it had reached: the gift bought
    for it is the one that was handed over, and the gift now sitting there takes its place.

    An owner's buy-by date that would fall after the new day goes back to the default, which
    follows the new date by itself. The same swap again undoes it.
    """
    first, second = get_door(db, calendar, a), get_door(db, calendar, b)
    today = local_today(calendar)
    begun = [
        door for door in (first, second) if rules.has_started(calendar.start_date, door.day, today)
    ]
    for field in SWAPPED:
        if field == "status" and begun:
            continue
        mine, theirs = getattr(first, field), getattr(second, field)
        setattr(first, field, theirs)
        setattr(second, field, mine)
    for door in begun:
        door.status = "given"  # also when midnight came after the calendar was last read
    for door in (first, second):
        if door.buy_by is not None and door.buy_by > rules.door_date(calendar.start_date, door.day):
            door.buy_by = None
    ideas = select(Idea).where(Idea.calendar_id == calendar.id, Idea.used_day.in_((a, b)))
    for idea in db.scalars(ideas):
        idea.used_day = b if idea.used_day == a else a
    _touch(calendar, first)
    second.updated_at = first.updated_at
    db.flush()


def buy_by_of(calendar: Calendar, door: Door) -> date:
    if door.buy_by is not None:
        return door.buy_by
    source = rules.source_of(door.source, door.link_url)
    return rules.default_buy_by(rules.door_date(calendar.start_date, door.day), source)


def door_out(calendar: Calendar, door: Door) -> DoorOut:
    return DoorOut(
        day=door.day,
        date=rules.door_date(calendar.start_date, door.day),
        gift_name=door.gift_name,
        notes=door.notes,
        shop=door.shop,
        link_url=door.link_url,
        price_cents=door.price_cents,
        source=rules.source_of(door.source, door.link_url),
        source_auto=door.source is None,
        buy_by=buy_by_of(calendar, door),
        buy_by_auto=door.buy_by is None,
        status=door.status,
        photo_id=door.photo_id,
    )


# ---------------------------------------------------------------------------------- today


def _line(calendar: Calendar, door: Door, today: date) -> GiftLine:
    buy_by = buy_by_of(calendar, door)
    return GiftLine(
        day=door.day,
        date=rules.door_date(calendar.start_date, door.day),
        gift_name=door.gift_name,
        note=rules.first_line(door.notes),
        status=door.status,
        shop=door.shop,
        link_url=door.link_url,
        price_cents=door.price_cents,
        buy_by=buy_by,
        days_late=max(0, (today - buy_by).days),
    )


def today_out(calendar: Calendar, doors: list[Door], now: datetime) -> TodayOut:
    """What to give today, what to buy now and what to get ready for tomorrow."""
    today = rules.local_date(now, rules.zone(calendar.timezone))
    number = (today - calendar.start_date).days + 1  # today's day; < 1 before the start
    by_day = {door.day: door for door in doors}
    give = by_day.get(number)
    tomorrow = by_day.get(number + 1)
    # A day that has passed is not chased: it was given, or skipped.
    buy_now = [
        _line(calendar, door, today)
        for door in doors
        if door.gift_name
        and door.status in rules.NOT_BOUGHT
        and door.day >= number
        and buy_by_of(calendar, door) <= today
    ]
    buy_now.sort(key=lambda line: (line.buy_by, line.day))
    return TodayOut(
        local_date=today,
        phase="before" if number < 1 else "after" if number > calendar.days else "running",
        starts_in_days=max(0, 1 - number),
        give=_line(calendar, give, today) if give else None,
        buy_now=buy_now,
        prep=PrepLine(
            **_line(calendar, tomorrow, today).model_dump(),
            action=rules.prep_action(tomorrow.gift_name, tomorrow.status),
        )
        if tomorrow
        else None,
        unplanned=[
            door.day
            for door in doors
            if not door.gift_name and max(number, 1) <= door.day <= number + PLAN_AHEAD_DAYS
        ],
    )


def calendar_out(db: Session, calendar: Calendar) -> CalendarDetail:
    """The calendar with its numbers, its day and all doors. The list view drops the doors."""
    now = rules.effective_now(rules.zone(calendar.timezone))
    doors = doors_of(db, calendar)
    named = [door for door in doors if door.gift_name]
    summary = CalendarSummary(
        planned_count=len(named),
        given_count=sum(1 for door in named if door.status == "given"),
        to_buy_count=sum(1 for door in named if door.status in rules.NOT_BOUGHT),
        planned_cents=sum(door.price_cents or 0 for door in doors),
        spent_cents=sum(door.price_cents or 0 for door in doors if door.status in BOUGHT_STATUSES),
        ends_on=rules.door_date(calendar.start_date, calendar.days),
    )
    return CalendarDetail(
        id=calendar.id,
        title=calendar.title,
        recipient_name=calendar.recipient_name,
        year=calendar.year,
        start_date=calendar.start_date,
        days=calendar.days,
        timezone=calendar.timezone,
        budget_cents=calendar.budget_cents,
        currency=calendar.currency,
        status=calendar.status,
        created_at=calendar.created_at,
        updated_at=calendar.updated_at,
        summary=summary,
        today=today_out(calendar, doors, now),
        doors=[door_out(calendar, door) for door in doors],
    )


def calendar_card(db: Session, calendar: Calendar) -> CalendarOut:
    return CalendarOut.model_validate(calendar_out(db, calendar).model_dump(exclude={"doors"}))


# --------------------------------------------------------------------------------- photos


def owned_photo(db: Session, calendar: Calendar, photo_id: int) -> Photo:
    photo = db.get(Photo, photo_id) if fits(photo_id) else None
    if photo is None or photo.calendar_id != calendar.id:
        raise not_found()
    return photo


def add_photo(
    db: Session, calendar: Calendar, data: bytes, data_dir: Path, day: int | None
) -> Photo:
    """Stores an upload as a clean WebP. With ``day`` it also goes on that door, replacing (and
    deleting) the door's old photo."""
    door = get_door(db, calendar, day) if day is not None else None
    count = db.scalar(
        select(func.count()).select_from(Photo).where(Photo.calendar_id == calendar.id)
    )
    replacing = 1 if door is not None and door.photo_id is not None else 0
    if (count or 0) - replacing >= config.max_photos_per_calendar():
        raise HTTPException(status.HTTP_409_CONFLICT, "This calendar has reached its photo limit.")
    try:
        webp, width, height = photos.to_webp(data)
    except photos.BadImage as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    photo = Photo(
        owner_user_id=calendar.owner_user_id,
        calendar_id=calendar.id,
        sha256=photos.sha256_hex(webp),
        mime=photos.MIME,
        bytes=len(webp),
        width=width,
        height=height,
        created_at=rules.naive(rules.utcnow()),
    )
    db.add(photo)
    db.flush()
    photos.write_photo(photos.photo_path(data_dir, photo.owner_user_id, photo.id), webp)
    if door is not None:
        old = door.photo_id
        door.photo_id = photo.id
        door.updated_at = photo.created_at
        db.flush()
        if old is not None:
            _drop_if_unused(db, calendar, old, data_dir)
    return photo


def _drop_if_unused(db: Session, calendar: Calendar, photo_id: int, data_dir: Path) -> None:
    used = db.scalar(select(func.count()).select_from(Door).where(Door.photo_id == photo_id))
    if not used:
        remove_photo(db, owned_photo(db, calendar, photo_id), data_dir)


def remove_photo(db: Session, photo: Photo, data_dir: Path) -> None:
    for door in db.scalars(select(Door).where(Door.photo_id == photo.id)):
        door.photo_id = None
    path = photos.photo_path(data_dir, photo.owner_user_id, photo.id)
    db.delete(photo)
    db.flush()
    photos.remove_photo(path)


# ---------------------------------------------------------------------------------- ideas


@cache
def idea_seeds() -> tuple[IdeaSeed, ...]:
    """The built-in suggestions, read once from the package."""
    return tuple(IdeaSeed(**item) for item in json.loads(SEEDS_FILE.read_text("utf-8")))


def list_ideas(db: Session, calendar: Calendar) -> list[Idea]:
    """Unused ideas first, newest on top."""
    query = (
        select(Idea)
        .where(Idea.calendar_id == calendar.id)
        .order_by(Idea.used_day.is_not(None), Idea.id.desc())
    )
    return list(db.scalars(query))


def add_idea(db: Session, calendar: Calendar, body: IdeaIn) -> Idea:
    count = db.scalar(select(func.count()).select_from(Idea).where(Idea.calendar_id == calendar.id))
    if (count or 0) >= config.MAX_IDEAS_PER_CALENDAR:
        raise HTTPException(status.HTTP_409_CONFLICT, "The idea bank is full.")
    idea = Idea(
        owner_user_id=calendar.owner_user_id,
        calendar_id=calendar.id,
        text=body.text,
        price_cents=body.price_cents,
        link_url=body.link_url,
        created_at=rules.naive(rules.utcnow()),
    )
    db.add(idea)
    db.flush()
    return idea


def owned_idea(db: Session, calendar: Calendar, idea_id: int) -> Idea:
    idea = db.get(Idea, idea_id) if fits(idea_id) else None
    if idea is None or idea.calendar_id != calendar.id:
        raise not_found()
    return idea


def use_idea(db: Session, calendar: Calendar, idea: Idea, day: int) -> Idea:
    """The idea becomes the gift of ``day``; its price and link come along when it has them."""
    door = get_door(db, calendar, day)
    door.gift_name = idea.text[:MAX_TITLE]
    if idea.price_cents is not None:
        door.price_cents = idea.price_cents
    if idea.link_url:
        door.link_url = idea.link_url
    idea.used_day = day
    _touch(calendar, door)
    db.flush()
    return idea


# ------------------------------------------------------------------------------ birthdays

# The years a gift row may be keyed by. Anything else is a 404, like an id that does not exist.
FIRST_YEAR, LAST_YEAR = 1900, 2200


def owned_person(db: Session, user_id: int, person_id: int) -> Person:
    """The one door into the Birthdays list. Someone else's id answers exactly like a missing id."""
    person = db.get(Person, person_id) if fits(person_id) else None
    if person is None or person.owner_user_id != user_id:
        raise not_found()
    return person


def birthday_settings(db: Session, user_id: int) -> GiverSettings:
    """The giver's settings, or the defaults when they have no row yet. A read writes nothing:
    the row is made by the first change (:func:`patch_birthday_settings`)."""
    return db.get(GiverSettings, user_id) or GiverSettings(
        user_id=user_id,
        nudges_on=False,
        window_days=DEFAULT_WINDOW_DAYS,
        star_window_days=DEFAULT_STAR_WINDOW_DAYS,
        home_groups=",".join(GROUPS),
        timezone=DEFAULT_ZONE,
        updated_at=rules.naive(rules.utcnow()),
    )


def home_groups_of(settings: GiverSettings) -> list[str]:
    chosen = settings.home_groups.split(",")
    return [group for group in GROUPS if group in chosen]


def settings_out(settings: GiverSettings) -> BirthdaySettings:
    return BirthdaySettings.model_validate(
        {
            "window_days": settings.window_days,
            "star_window_days": settings.star_window_days,
            "home_groups": home_groups_of(settings),
            "timezone": settings.timezone,
        }
    )


def patch_birthday_settings(
    db: Session, user_id: int, body: BirthdaySettingsPatch
) -> GiverSettings:
    settings = birthday_settings(db, user_id)
    db.add(settings)  # a giver's first change makes their row
    for field in body.model_fields_set - {"home_groups"}:
        setattr(settings, field, getattr(body, field))
    if body.home_groups is not None:
        settings.home_groups = ",".join(group for group in GROUPS if group in body.home_groups)
    settings.updated_at = rules.naive(rules.utcnow())
    db.flush()
    return settings


def birthdays_today(settings: GiverSettings) -> date:
    """The giver's date right now, in their own time zone (``GIFTS_FAKE_TODAY`` in tests)."""
    tz = rules.zone(settings.timezone)
    return rules.local_date(rules.effective_now(tz), tz)


def person_out(
    person: Person, years: dict[int, PersonYear], today: date, settings: GiverSettings
) -> PersonOut:
    """One row of the list: the person and the birthday the row is about. ``years`` holds the
    person's gift rows by year."""
    bought_years = {year for year, row in years.items() if row.bought}
    shown = rules.shown_birthday(
        person.birth_month, person.birth_day, today, person.gift_on, bought_years
    )
    days = (shown - today).days
    row = years.get(shown.year)
    bought = row is not None and row.bought
    turns = shown.year - person.birth_year if person.birth_year is not None else None
    earlier = max((y for y, r in years.items() if y < shown.year and r.gift), default=None)
    window = settings.star_window_days if person.starred else settings.window_days
    return PersonOut(
        id=person.id,
        name=person.name,
        group=person.group,
        birth_day=person.birth_day,
        birth_month=person.birth_month,
        birth_year=person.birth_year,
        starred=person.starred,
        gift_on=person.gift_on,
        ideas=person.ideas,
        birthday=BirthdayOut(
            date=shown,
            year=shown.year,
            days=days,
            turns=turns if turns is not None and turns > 0 else None,
            moved=(person.birth_month, person.birth_day) != (shown.month, shown.day),
            gift=row.gift if row is not None else None,
            bought=bought,
            due=rules.gift_is_due(days, person.gift_on, bought),
        ),
        last=LastGift(year=earlier, gift=years[earlier].gift or "") if earlier else None,
        on_home=person.group in home_groups_of(settings) and days <= window,
    )


def _years_of(db: Session, person: Person) -> dict[int, PersonYear]:
    rows = db.scalars(select(PersonYear).where(PersonYear.person_id == person.id))
    return {row.year: row for row in rows}


def one_person_out(db: Session, person: Person) -> PersonOut:
    settings = birthday_settings(db, person.owner_user_id)
    return person_out(person, _years_of(db, person), birthdays_today(settings), settings)


def list_birthdays(db: Session, user_id: int) -> BirthdaysOut:
    """Everyone the giver added, nearest birthday first (one that just passed comes before)."""
    settings = birthday_settings(db, user_id)
    today = birthdays_today(settings)
    persons = list(db.scalars(select(Person).where(Person.owner_user_id == user_id)))
    years: dict[int, dict[int, PersonYear]] = {person.id: {} for person in persons}
    mine = select(Person.id).where(Person.owner_user_id == user_id)
    for row in db.scalars(select(PersonYear).where(PersonYear.person_id.in_(mine))):
        years[row.person_id][row.year] = row
    people = [person_out(person, years[person.id], today, settings) for person in persons]
    people.sort(key=lambda p: (p.birthday.days, p.name.casefold(), p.id))
    return BirthdaysOut(today=today, settings=settings_out(settings), people=people)


def _check_birthday(person: Person) -> None:
    if not rules.valid_birthday(person.birth_month, person.birth_day, person.birth_year):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That day is not in that month.")


def create_person(db: Session, user_id: int, body: PersonCreate) -> Person:
    owned = db.scalar(
        select(func.count()).select_from(Person).where(Person.owner_user_id == user_id)
    )
    if (owned or 0) >= config.MAX_PERSONS_PER_USER:
        raise HTTPException(status.HTTP_409_CONFLICT, "The list is full.")
    now = rules.naive(rules.utcnow())
    person = Person(owner_user_id=user_id, created_at=now, updated_at=now, **body.model_dump())
    db.add(person)
    db.flush()
    return person


def patch_person(db: Session, person: Person, body: PersonPatch) -> Person:
    for field in body.model_fields_set:
        setattr(person, field, getattr(body, field))
    _check_birthday(person)
    person.updated_at = rules.naive(rules.utcnow())
    db.flush()
    return person


def delete_person(db: Session, person: Person) -> None:
    """The person and every year of gifts kept for them."""
    db.execute(delete(PersonYear).where(PersonYear.person_id == person.id))
    db.delete(person)
    db.flush()


def set_person_year(db: Session, person: Person, year: int, body: PersonYearPatch) -> PersonYear:
    """The gift and the tick of one birthday. The row is made by the first write for that year,
    so a new year starts empty by itself."""
    if not FIRST_YEAR <= year <= LAST_YEAR:
        raise not_found()
    row = db.get(PersonYear, (person.id, year))
    if row is None:
        row = PersonYear(person_id=person.id, year=year, gift=None, bought=False)
        db.add(row)
    for field in body.model_fields_set:
        setattr(row, field, getattr(body, field))
    row.updated_at = rules.naive(rules.utcnow())
    db.flush()
    return row
