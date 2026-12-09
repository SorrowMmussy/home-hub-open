"""``/api/agent/tasks/roadmaps``: reads for the Hub login, writes for agents and the Hub login."""

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response
from fastapi import status as http
from homehub.core.deps import AppSettings, CurrentUser, DbSession, current_user
from homehub.core.security import utcnow
from sqlalchemy import func, select

from homehub_tasks import media
from homehub_tasks.auth import require_agent_token
from homehub_tasks.roadmaps import service
from homehub_tasks.roadmaps.models import (
    MAX_KEY,
    Decision,
    Milestone,
    Part,
    Project,
    ProofImage,
)
from homehub_tasks.roadmaps.schemas import (
    KEY_PATTERN,
    RESERVED_SLUGS,
    SLUG_PATTERN,
    DecisionAnswer,
    DecisionOut,
    DecisionUpsert,
    EventOut,
    ItemsResult,
    ItemsTick,
    MilestoneUpdate,
    PartUpdate,
    ProjectDetail,
    ProjectSummary,
    ProjectUpdate,
    ProofImageOut,
    SeenBody,
    SeenResult,
    SyncBody,
    SyncResult,
)
from homehub_tasks.roadmaps.service import Actor

router = APIRouter(prefix=service.API_PREFIX, tags=["roadmaps"])

MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_IMAGES_PER_OWNER = 6
# Detected from the first bytes; the Content-Type header of an upload is not trusted.
IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)

SlugPath = Annotated[str, Path(max_length=40, pattern=SLUG_PATTERN)]
KeyPath = Annotated[str, Path(max_length=MAX_KEY, pattern=KEY_PATTERN)]


# --------------------------------------------------------------------------- who is calling


def _session_actor(request: Request, db: DbSession, settings: AppSettings) -> Actor | None:
    try:
        return Actor(current_user(request, db, settings).username, owner=True)
    except HTTPException:
        return None


def writer(
    request: Request,
    db: DbSession,
    settings: AppSettings,
    authorization: Annotated[str, Header()] = "",
) -> Actor:
    """The Hub login or the agent token. 401 with neither, 403 for a wrong token."""
    actor = _session_actor(request, db, settings)
    if actor is not None:
        return actor
    if not authorization:
        raise HTTPException(http.HTTP_401_UNAUTHORIZED, "Not authenticated")
    require_agent_token(authorization)
    return Actor("agent", owner=False)


Writer = Annotated[Actor, Depends(writer)]


# ------------------------------------------------------------- decisions (static paths first)


@router.get("/decisions", response_model=list[DecisionOut])
def list_decisions(
    _actor: Writer,
    db: DbSession,
    answered: Literal["unseen", "yes", "no"] | None = None,
    project: Annotated[str | None, Query(max_length=40, pattern=SLUG_PATTERN)] = None,
) -> list[DecisionOut]:
    """Agents poll this for answers: ``?answered=unseen``, then ``POST /decisions:seen``."""
    return service.decisions(db, answered, project)


@router.post("/decisions:seen", response_model=SeenResult)
def mark_decisions_seen(body: SeenBody, actor: Writer, db: DbSession) -> SeenResult:
    now = utcnow()
    rows = db.scalars(
        select(Decision).where(
            Decision.id.in_(body.ids),
            Decision.answered_at.is_not(None),
            Decision.seen_at.is_(None),
        )
    ).all()
    for row in rows:
        row.seen_at = now
        project = db.get(Project, row.project_id)
        if project is not None:
            service.log(db, project, actor.name, "decision_seen", "decision", row.key, row.answer)
    db.commit()
    return SeenResult(seen=len(rows))


@router.get("/proof-images/{image_id}")
def get_proof_image(image_id: int, _user: CurrentUser, db: DbSession) -> Response:
    image = db.get(ProofImage, image_id)
    if image is None:
        raise service.not_found("image not found")
    if image.expires_at <= utcnow() or image.data is None:
        raise HTTPException(http.HTTP_410_GONE, "image expired")
    return Response(
        content=image.data,
        media_type=image.content_type,
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


# --------------------------------------------------------------------------- projects


@router.get("", response_model=list[ProjectSummary])
def list_roadmaps(
    _user: CurrentUser, db: DbSession, archived: bool = False
) -> list[ProjectSummary]:
    return service.list_projects(db, include_archived=archived)


@router.get("/{slug}", response_model=ProjectDetail)
def get_roadmap(slug: SlugPath, _user: CurrentUser, db: DbSession) -> ProjectDetail:
    return service.project_detail(db, service.get_project(db, slug))


@router.put("/{slug}", response_model=SyncResult)
def sync_roadmap(slug: SlugPath, body: SyncBody, actor: Writer, db: DbSession) -> SyncResult:
    if slug in RESERVED_SLUGS:
        raise service.unprocessable(f"{slug} is a reserved name")
    result = service.sync(db, slug, body, actor)
    db.commit()
    return result


@router.patch("/{slug}", response_model=ProjectSummary)
def update_roadmap(
    slug: SlugPath, body: ProjectUpdate, actor: Writer, db: DbSession
) -> ProjectSummary:
    project = service.get_project(db, slug)
    by = actor.who(body.by)
    given = body.model_fields_set
    if "name" in given and body.name:
        project.name = body.name
    if "description" in given:
        project.description = body.description
    if "repo" in given:
        project.repo_url = body.repo
    if "next" in given and project.next != body.next:
        project.next = body.next
        service.log(db, project, by, "next_set", "project", slug, body.next)
    if "archived" in given and body.archived is not None and project.archived != body.archived:
        project.archived = body.archived
        kind = "project_archived" if body.archived else "project_restored"
        service.log(db, project, by, kind, "project", slug)
    project.updated_at = utcnow()
    db.commit()
    return next(
        p for p in service.list_projects(db, include_archived=True) if p.slug == project.slug
    )


@router.get("/{slug}/events", response_model=list[EventOut])
def list_events(
    slug: SlugPath,
    _user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[EventOut]:
    return service.events(db, service.get_project(db, slug), limit)


# --------------------------------------------------------------------------- items


@router.post("/{slug}/items:done", response_model=ItemsResult)
def tick_items(slug: SlugPath, body: ItemsTick, actor: Writer, db: DbSession) -> ItemsResult:
    project = service.get_project(db, slug)
    changed, unchanged = service.tick(db, project, body.keys, actor.who(body.by), body.link)
    db.commit()
    return ItemsResult(changed=changed, unchanged=unchanged)


@router.post("/{slug}/items:reopen", response_model=ItemsResult)
def reopen_items(slug: SlugPath, body: ItemsTick, actor: Writer, db: DbSession) -> ItemsResult:
    project = service.get_project(db, slug)
    changed, unchanged = service.reopen(db, project, body.keys, actor.who(body.by))
    db.commit()
    return ItemsResult(changed=changed, unchanged=unchanged)


# --------------------------------------------------------------------------- parts and milestones


def _part(db: DbSession, project_id: int, key: str) -> Part:
    part = db.scalar(
        select(Part).where(
            Part.project_id == project_id, Part.key == key, Part.removed_at.is_(None)
        )
    )
    if part is None:
        raise service.not_found(f"unknown part: {key}")
    return part


def _milestone(db: DbSession, project_id: int, code: str) -> Milestone:
    row = db.scalar(
        select(Milestone).where(
            Milestone.project_id == project_id,
            Milestone.code == code,
            Milestone.removed_at.is_(None),
        )
    )
    if row is None:
        raise service.not_found(f"unknown milestone: {code}")
    return row


@router.patch("/{slug}/parts/{key}", response_model=ProjectDetail)
def update_part(
    slug: SlugPath, key: KeyPath, body: PartUpdate, actor: Writer, db: DbSession
) -> ProjectDetail:
    project = service.get_project(db, slug)
    part = _part(db, project.id, key)
    state = service.only_part_state(body)
    service.apply_part_state(db, project, part, state, actor.who(body.by), utcnow())
    db.commit()
    return service.project_detail(db, project)


@router.patch("/{slug}/milestones/{code}", response_model=ProjectDetail)
def update_milestone(
    slug: SlugPath, code: KeyPath, body: MilestoneUpdate, actor: Writer, db: DbSession
) -> ProjectDetail:
    project = service.get_project(db, slug)
    row = _milestone(db, project.id, code)
    state = service.only_milestone_state(body)
    service.apply_milestone_state(db, project, row, state, actor.who(body.by), utcnow())
    db.commit()
    return service.project_detail(db, project)


# --------------------------------------------------------------------------- proof images


def _image_type(data: bytes) -> str | None:
    for signature, content_type in IMAGE_SIGNATURES:
        if data.startswith(signature):
            return content_type
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


async def _read_image(request: Request) -> tuple[bytes, str]:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
        raise HTTPException(http.HTTP_413_CONTENT_TOO_LARGE, "image is larger than 2 MB")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_IMAGE_BYTES:
            raise HTTPException(http.HTTP_413_CONTENT_TOO_LARGE, "image is larger than 2 MB")
        chunks.append(chunk)
    data = b"".join(chunks)
    content_type = _image_type(data)
    if content_type is None:
        raise HTTPException(
            http.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "send a PNG, JPEG or WebP image as the body"
        )
    return data, content_type


def _store_image(
    db: DbSession,
    project_slug: str,
    owner_kind: Literal["part", "milestone"],
    owner_key: str,
    label: str | None,
    actor: Actor,
    by: str | None,
    payload: tuple[bytes, str],
) -> ProofImageOut:
    project = service.get_project(db, project_slug)
    owner_id = (
        _part(db, project.id, owner_key).id
        if owner_kind == "part"
        else _milestone(db, project.id, owner_key).id
    )
    now = utcnow()
    service.purge_expired_images(db, now)
    live = db.scalar(
        select(func.count())
        .select_from(ProofImage)
        .where(
            ProofImage.owner_kind == owner_kind,
            ProofImage.owner_id == owner_id,
            ProofImage.expires_at > now,
        )
    )
    if (live or 0) >= MAX_IMAGES_PER_OWNER:
        raise service.unprocessable(f"at most {MAX_IMAGES_PER_OWNER} live proof images each")
    data, content_type = payload
    image = ProofImage(
        project_id=project.id,
        owner_kind=owner_kind,
        owner_id=owner_id,
        label=label,
        content_type=content_type,
        data=data,
        created_at=now,
        expires_at=now + service.IMAGE_TTL,
    )
    db.add(image)
    service.log(
        db, project, actor.who(by), f"{owner_kind}_proof", owner_kind, owner_key, label or "image"
    )
    db.commit()
    return ProofImageOut(
        id=image.id,
        label=image.label,
        url=f"{service.API_PREFIX}/proof-images/{image.id}",
        created_at=image.created_at,
        expires_at=image.expires_at,
        expired=False,
    )


LabelQuery = Annotated[str | None, Query(max_length=MAX_KEY, pattern=KEY_PATTERN)]
ByQuery = Annotated[str | None, Query(min_length=1, max_length=80)]


@router.post(
    "/{slug}/parts/{key}/proof-images",
    response_model=ProofImageOut,
    status_code=http.HTTP_201_CREATED,
)
async def add_part_proof_image(
    slug: SlugPath,
    key: KeyPath,
    request: Request,
    actor: Writer,
    db: DbSession,
    label: LabelQuery = None,
    by: ByQuery = None,
) -> ProofImageOut:
    """The request body is the image itself (PNG, JPEG or WebP, at most 2 MB)."""
    payload = await _read_image(request)
    return _store_image(db, slug, "part", key, label, actor, by, payload)


@router.post(
    "/{slug}/milestones/{code}/proof-images",
    response_model=ProofImageOut,
    status_code=http.HTTP_201_CREATED,
)
async def add_milestone_proof_image(
    slug: SlugPath,
    code: KeyPath,
    request: Request,
    actor: Writer,
    db: DbSession,
    label: LabelQuery = None,
    by: ByQuery = None,
) -> ProofImageOut:
    payload = await _read_image(request)
    return _store_image(db, slug, "milestone", code, label, actor, by, payload)


# ------------------------------------------------------------------- decisions of one project


@router.put("/{slug}/decisions/{key}", response_model=DecisionOut)
def ask_decision(
    slug: SlugPath,
    key: KeyPath,
    body: DecisionUpsert,
    actor: Writer,
    db: DbSession,
    response: Response,
) -> DecisionOut:
    """Ask the owner something. Same key again rewords it; an answered decision is final."""
    project = service.get_project(db, slug)
    if body.part is not None:
        known = db.scalar(
            select(Part.id).where(
                Part.project_id == project.id, Part.key == body.part, Part.removed_at.is_(None)
            )
        )
        if known is None:
            raise service.unprocessable(f"unknown part: {body.part}")
    by = actor.who(body.by)
    row = db.scalar(select(Decision).where(Decision.project_id == project.id, Decision.key == key))
    if row is None:
        row = Decision(
            project_id=project.id,
            key=key,
            question=body.question,
            options=body.labels(),
            asked_by=by,
            created_at=utcnow(),
        )
        db.add(row)
        service.log(db, project, by, "decision_asked", "decision", key, body.question)
        response.status_code = http.HTTP_201_CREATED
    elif row.answered_at is not None:
        same = row.question == body.question and list(row.options) == body.labels()
        if not same:
            raise HTTPException(
                http.HTTP_409_CONFLICT, "this decision is already answered; ask with a new key"
            )
        return _decision_out(db, row, slug)
    row.question = body.question
    row.context = body.context
    row.options = body.labels()
    row.default_option = body.default
    row.kind = body.kind
    row.option_details = body.details() if body.options else None
    row.steps = list(body.steps) or None
    row.price = body.price
    row.meanwhile = body.meanwhile
    row.chat_url = body.chat_url
    row.part_key = body.part
    db.commit()
    return _decision_out(db, row, slug)


def _decision_out(db: DbSession, row: Decision, slug: str) -> DecisionOut:
    return service.decisions_out(db, [(row, slug)])[0]


def _decision(db: DbSession, slug: str, key: str) -> Decision:
    project = service.get_project(db, slug)
    row = db.scalar(select(Decision).where(Decision.project_id == project.id, Decision.key == key))
    if row is None:
        raise service.not_found(f"unknown decision: {key}")
    return row


@router.put("/{slug}/decisions/{key}/media", response_model=media.MediaOut)
async def put_decision_media(
    slug: SlugPath, key: KeyPath, request: Request, _actor: Writer, db: DbSession
) -> media.MediaOut:
    """A picture or short video that makes the question clear (at most 8 MB); replaces the last."""
    payload = await media.read_body(request)
    row = media.store(db, "decision", str(_decision(db, slug, key).id), payload)
    db.commit()
    return media.out_of(row, service.decision_media_url(slug, key))


@router.get("/{slug}/decisions/{key}/media")
def get_decision_media(slug: SlugPath, key: KeyPath, _user: CurrentUser, db: DbSession) -> Response:
    return media.serve(db, "decision", str(_decision(db, slug, key).id))


# What agents read for an answer that is not a pick or own words (the text old clients send too).
DECISION_ACTION_WORDS = {"not_needed": "Not needed", "done": "Done"}


@router.post("/{slug}/decisions/{key}/answer", response_model=DecisionOut)
def answer_decision(
    slug: SlugPath, key: KeyPath, body: DecisionAnswer, user: CurrentUser, db: DbSession
) -> DecisionOut:
    """The owner's answer. Hub login only: an agent cannot answer its own question."""
    project = service.get_project(db, slug)
    row = db.scalar(select(Decision).where(Decision.project_id == project.id, Decision.key == key))
    if row is None:
        raise service.not_found(f"unknown decision: {key}")
    if row.seen_at is not None:
        raise HTTPException(
            http.HTTP_409_CONFLICT, "agents have already read this answer; it cannot change"
        )
    if body.action != "answer":
        answer = DECISION_ACTION_WORDS[body.action]
    elif body.option is not None:
        if body.option >= len(row.options):
            raise service.unprocessable("option is not one of the choices")
        answer = str(row.options[body.option])
    else:
        answer = body.text or ""
    row.answer = answer
    row.answer_option = body.option if body.action == "answer" else None
    row.answered_at = utcnow()
    row.answered_by = user.username
    service.log(db, project, user.username, "decision_answered", "decision", key, answer)
    db.commit()
    return _decision_out(db, row, slug)


@router.post("/{slug}/decisions/{key}/snooze", response_model=DecisionOut)
def snooze_decision(slug: SlugPath, key: KeyPath, _user: CurrentUser, db: DbSession) -> DecisionOut:
    """Hide an open question from the inbox for a day (Hub login)."""
    row = _decision(db, slug, key)
    row.snoozed_until = utcnow() + timedelta(days=1)
    db.commit()
    return _decision_out(db, row, slug)
