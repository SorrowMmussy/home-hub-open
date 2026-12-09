"""``/api/gifts``: the owner's routes. Every one needs a Hub session; there is no token route.

Every route that names a calendar takes it through :data:`OwnedCalendar`. That dependency runs
before the body is read, so another user's id is a 404 no matter what was sent. It also stores
the days that have begun as given, so every answer shows the stored state. A route that names a
person of the Birthdays list takes it through :data:`OwnedPerson` the same way. A test walks
this router and fails when a route with ``{calendar_id}`` or ``{person_id}`` forgets its guard.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from homehub.core.deps import AppSettings, CurrentUser, DbSession
from sqlalchemy.orm import Session

from homehub_gifts import config, photos, service
from homehub_gifts.config import API
from homehub_gifts.models import Calendar, Person
from homehub_gifts.schemas import (
    BirthdaySettings,
    BirthdaySettingsPatch,
    BirthdaysOut,
    CalendarCreate,
    CalendarDetail,
    CalendarOut,
    CalendarPatch,
    DaySwap,
    DoorOut,
    DoorPatch,
    IdeaIn,
    IdeaOut,
    IdeaSeed,
    IdeaUse,
    PersonCreate,
    PersonOut,
    PersonPatch,
    PersonYearPatch,
    PhotoOut,
)

router = APIRouter(prefix=API, tags=["gifts"])


def settled(db: Session, calendar: Calendar) -> Calendar:
    """Stores the days that have begun as given (see ``service.complete_started_days``)."""
    if service.complete_started_days(db, calendar):
        db.commit()
    return calendar


def owned_calendar_dep(calendar_id: int, user: CurrentUser, db: DbSession) -> Calendar:
    return settled(db, service.owned_calendar(db, user.id, calendar_id))


OwnedCalendar = Annotated[Calendar, Depends(owned_calendar_dep)]


def owned_person_dep(person_id: int, user: CurrentUser, db: DbSession) -> Person:
    return service.owned_person(db, user.id, person_id)


OwnedPerson = Annotated[Person, Depends(owned_person_dep)]

# ------------------------------------------------------------------------------ calendars


@router.get("/calendars", response_model=list[CalendarOut])
def list_calendars(user: CurrentUser, db: DbSession) -> list[CalendarOut]:
    calendars = [settled(db, c) for c in service.list_calendars(db, user.id)]
    return [service.calendar_card(db, c) for c in calendars]


@router.post("/calendars", response_model=CalendarDetail, status_code=status.HTTP_201_CREATED)
def create_calendar(body: CalendarCreate, user: CurrentUser, db: DbSession) -> CalendarDetail:
    calendar = service.create_calendar(db, user.id, body)
    db.commit()
    return service.calendar_out(db, calendar)


@router.get("/calendars/{calendar_id}", response_model=CalendarDetail)
def get_calendar(calendar: OwnedCalendar, db: DbSession) -> CalendarDetail:
    return service.calendar_out(db, calendar)


@router.patch("/calendars/{calendar_id}", response_model=CalendarDetail)
def patch_calendar(calendar: OwnedCalendar, body: CalendarPatch, db: DbSession) -> CalendarDetail:
    service.patch_calendar(db, calendar, body)
    db.commit()
    return service.calendar_out(db, calendar)


@router.delete("/calendars/{calendar_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_calendar(calendar: OwnedCalendar, db: DbSession, settings: AppSettings) -> Response:
    files = service.delete_calendar(db, calendar, config.data_dir(settings))
    db.commit()
    for path in files:  # only after the rows are gone for good
        photos.remove_photo(path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------------- doors


@router.get("/calendars/{calendar_id}/doors/{day}", response_model=DoorOut)
def get_door(calendar: OwnedCalendar, day: int, db: DbSession) -> DoorOut:
    return service.door_out(calendar, service.get_door(db, calendar, day))


@router.patch("/calendars/{calendar_id}/doors/{day}", response_model=DoorOut)
def patch_door(calendar: OwnedCalendar, day: int, body: DoorPatch, db: DbSession) -> DoorOut:
    """Autosave: send only the fields that changed."""
    door = service.patch_door(db, calendar, service.get_door(db, calendar, day), body)
    db.commit()
    return service.door_out(calendar, door)


@router.post("/calendars/{calendar_id}/doors/{day}/advance", response_model=DoorOut)
def advance_door(calendar: OwnedCalendar, day: int, db: DbSession) -> DoorOut:
    """The shopping-list tick: bought (ordered online, or at home from a shop), then arrived,
    wrapped, given."""
    door = service.advance_door(db, calendar, service.get_door(db, calendar, day))
    db.commit()
    return service.door_out(calendar, door)


@router.post("/calendars/{calendar_id}/days/swap", response_model=CalendarDetail)
def swap_days(calendar: OwnedCalendar, body: DaySwap, db: DbSession) -> CalendarDetail:
    """Drag and drop: days ``a`` and ``b`` trade everything but their number and date, in one
    transaction. A day that has begun trades what it holds and stays given. The same call again
    undoes it."""
    service.swap_days(db, calendar, body.a, body.b)
    db.commit()
    return service.calendar_out(db, calendar)


# --------------------------------------------------------------------------------- photos


@router.post(
    "/calendars/{calendar_id}/photos",
    response_model=PhotoOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_photo(
    request: Request,
    calendar: OwnedCalendar,
    db: DbSession,
    settings: AppSettings,
    day: Annotated[int | None, Query(ge=1, le=31)] = None,
) -> PhotoOut:
    """The request body is the picture itself (JPEG, PNG or WebP, up to 8 MB). ``?day=N`` also
    puts it on that day."""
    too_large = HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The photo is larger than 8 MB.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > config.MAX_UPLOAD_BYTES:
        raise too_large
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > config.MAX_UPLOAD_BYTES:
            raise too_large
        chunks.append(chunk)
    if size == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No picture was sent.")

    def store() -> PhotoOut:
        photo = service.add_photo(db, calendar, b"".join(chunks), config.data_dir(settings), day)
        db.commit()
        return PhotoOut.model_validate(photo, from_attributes=True)

    return await run_in_threadpool(store)


@router.get("/calendars/{calendar_id}/photos/{photo_id}", response_class=FileResponse)
def get_photo(
    calendar: OwnedCalendar, photo_id: int, db: DbSession, settings: AppSettings
) -> FileResponse:
    photo = service.owned_photo(db, calendar, photo_id)
    path = photos.photo_path(config.data_dir(settings), photo.owner_user_id, photo.id)
    return photos.photo_response(path, photo.mime)


@router.delete("/calendars/{calendar_id}/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_photo(
    calendar: OwnedCalendar, photo_id: int, db: DbSession, settings: AppSettings
) -> Response:
    service.remove_photo(db, service.owned_photo(db, calendar, photo_id), config.data_dir(settings))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------------- ideas


@router.get("/idea-seeds", response_model=list[IdeaSeed])
def get_idea_seeds(user: CurrentUser) -> list[IdeaSeed]:
    """The built-in suggestions: package data, the same for every user."""
    del user  # a session is all it takes
    return list(service.idea_seeds())


@router.get("/calendars/{calendar_id}/ideas", response_model=list[IdeaOut])
def list_ideas(calendar: OwnedCalendar, db: DbSession) -> list[IdeaOut]:
    return [
        IdeaOut.model_validate(i, from_attributes=True) for i in service.list_ideas(db, calendar)
    ]


@router.post(
    "/calendars/{calendar_id}/ideas", response_model=IdeaOut, status_code=status.HTTP_201_CREATED
)
def add_idea(calendar: OwnedCalendar, body: IdeaIn, db: DbSession) -> IdeaOut:
    idea = service.add_idea(db, calendar, body)
    db.commit()
    return IdeaOut.model_validate(idea, from_attributes=True)


@router.post("/calendars/{calendar_id}/ideas/{idea_id}/use", response_model=IdeaOut)
def use_idea(calendar: OwnedCalendar, idea_id: int, body: IdeaUse, db: DbSession) -> IdeaOut:
    """The idea becomes the gift of day ``day`` (replacing that day's gift name)."""
    idea = service.use_idea(db, calendar, service.owned_idea(db, calendar, idea_id), body.day)
    db.commit()
    return IdeaOut.model_validate(idea, from_attributes=True)


@router.delete("/calendars/{calendar_id}/ideas/{idea_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_idea(calendar: OwnedCalendar, idea_id: int, db: DbSession) -> Response:
    db.delete(service.owned_idea(db, calendar, idea_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------------------ birthdays


@router.get("/birthdays", response_model=BirthdaysOut)
def list_birthdays(user: CurrentUser, db: DbSession) -> BirthdaysOut:
    """Everyone on the giver's list, nearest birthday first, with their settings and "today".
    The Birthdays tab and the Home widget both read this."""
    return service.list_birthdays(db, user.id)


@router.patch("/birthdays/settings", response_model=BirthdaySettings)
def patch_birthday_settings(
    body: BirthdaySettingsPatch, user: CurrentUser, db: DbSession
) -> BirthdaySettings:
    settings = service.patch_birthday_settings(db, user.id, body)
    db.commit()
    return service.settings_out(settings)


@router.post("/people", response_model=PersonOut, status_code=status.HTTP_201_CREATED)
def create_person(body: PersonCreate, user: CurrentUser, db: DbSession) -> PersonOut:
    person = service.create_person(db, user.id, body)
    db.commit()
    return service.one_person_out(db, person)


@router.patch("/people/{person_id}", response_model=PersonOut)
def patch_person(person: OwnedPerson, body: PersonPatch, db: DbSession) -> PersonOut:
    service.patch_person(db, person, body)
    db.commit()
    return service.one_person_out(db, person)


@router.delete("/people/{person_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_person(person: OwnedPerson, db: DbSession) -> Response:
    service.delete_person(db, person)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/people/{person_id}/years/{year}", response_model=PersonOut)
def set_person_year(
    person: OwnedPerson, year: int, body: PersonYearPatch, db: DbSession
) -> PersonOut:
    """The gift and the "bought" tick of one birthday. ``year`` is the year of that birthday
    (``birthday.year`` of the row), so a tick near New Year lands on the right one."""
    service.set_person_year(db, person, year, body)
    db.commit()
    return service.one_person_out(db, person)
