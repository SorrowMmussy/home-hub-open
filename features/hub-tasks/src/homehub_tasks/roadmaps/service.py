"""Roadmap rules: sync from a file, ticks, part and milestone state, and the read model."""

from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException, status
from homehub.core.security import utcnow
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.orm import Session

from homehub_tasks import media
from homehub_tasks.roadmaps import deps
from homehub_tasks.roadmaps.deps import slugify
from homehub_tasks.roadmaps.models import (
    MAX_KEY,
    MAX_LINE,
    Decision,
    Event,
    Item,
    Milestone,
    Part,
    Project,
    ProofImage,
)
from homehub_tasks.roadmaps.schemas import (
    BlockerOut,
    Breakdown,
    Counts,
    DecisionOut,
    DecisionsOut,
    EventOut,
    ItemOut,
    MilestoneOut,
    MilestoneState,
    MilestoneStatus,
    OptionDetail,
    PartOut,
    PartState,
    PartStatus,
    Progress,
    ProjectDetail,
    ProjectSummary,
    ProofImageOut,
    ProofOut,
    SyncBody,
    SyncResult,
    Unit,
)

API_PREFIX = "/api/agent/tasks/roadmaps"
IMAGE_TTL = timedelta(days=30)
EVENTS_SHOWN = 40
ANSWERED_SHOWN = 6


@dataclass(frozen=True)
class Actor:
    """Who is writing: the owner (Hub login) or an agent (bearer token)."""

    name: str
    owner: bool

    def who(self, by: str | None) -> str:
        """The name to record. An agent says who it is; a logged-in user is who they are."""
        return self.name if self.owner or not by else by


def unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


def not_found(message: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, message)


def get_project(db: Session, slug: str) -> Project:
    project = db.scalar(select(Project).where(Project.slug == slug))
    if project is None:
        raise not_found("roadmap not found")
    return project


def log(
    db: Session,
    project: Project,
    by: str,
    kind: str,
    ref_kind: str,
    ref: str,
    detail: str | None = None,
    at: datetime | None = None,
) -> None:
    """Append one history row and bump the project's ``updated_at``."""
    now = at or utcnow()
    db.add(
        Event(
            project_id=project.id,
            at=now,
            by=by,
            kind=kind,
            ref_kind=ref_kind,
            ref=ref[:MAX_KEY],
            detail=detail[:MAX_LINE] if detail else None,
        )
    )
    project.updated_at = now


def purge_expired_images(db: Session, now: datetime | None = None) -> None:
    """Delete the bytes of proof images past their 30 days. The rows stay ("Expired <date>")."""
    db.execute(
        update(ProofImage)
        .where(ProofImage.expires_at <= (now or utcnow()), ProofImage.data.is_not(None))
        .values(data=None)
    )


def _when(value: bool | date | datetime, now: datetime) -> datetime:
    """A done/exit date from a file: a datetime as is (UTC, naive), a date at noon, true = now."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo is None else _naive_utc(value)
    if isinstance(value, date):
        return datetime.combine(value, time(12))
    return now


def _naive_utc(value: datetime) -> datetime:
    offset = value.utcoffset() or timedelta(0)
    return (value - offset).replace(tzinfo=None)


# --------------------------------------------------------------------------- proof


def _has_live_image(db: Session, kind: str, owner_id: int, now: datetime) -> bool:
    return (
        db.scalar(
            select(func.count())
            .select_from(ProofImage)
            .where(
                ProofImage.owner_kind == kind,
                ProofImage.owner_id == owner_id,
                ProofImage.expires_at > now,
            )
        )
        or 0
    ) > 0


def _open_items(db: Session, part: Part) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(Item)
            .where(Item.part_id == part.id, Item.status == "open")
        )
        or 0
    )


# --------------------------------------------------------------------------- part state


def apply_part_state(
    db: Session, project: Project, part: Part, state: PartState, by: str, now: datetime
) -> bool:
    """Apply the fields that were given. 422 when a rule is broken. True if anything changed."""
    given = state.model_fields_set
    changed = False
    for field, column in (
        ("waiting_on", "waiting_on"),
        ("note", "note"),
        ("lane", "lane"),
        ("lane_state", "lane_state"),
        ("proof", "proof_text"),
    ):
        if field in given and getattr(part, column) != getattr(state, field):
            setattr(part, column, getattr(state, field))
            changed = True
            if field == "proof" and state.proof:
                log(db, project, by, "part_proof", "part", part.key, state.proof, now)

    target = state.status if "status" in given else part.status
    if target == "stuck" and not part.waiting_on:
        raise unprocessable(f"part {part.key}: stuck needs waiting_on (who or what it waits for)")
    if target == "done" and given & {"status", "proof"}:
        db.flush()
        if not (part.proof_text or _has_live_image(db, "part", part.id, now)):
            raise unprocessable(
                f"part {part.key}: done needs proof "
                "(a test line with real numbers, or a screenshot)"
            )
    if "status" in given and state.status == "done":
        still_open = _open_items(db, part)
        if still_open:
            raise unprocessable(f"part {part.key}: {still_open} items are still open")
    if "status" in given and part.status != state.status:
        part.status = state.status
        part.done_at = now if state.status == "done" else None
        detail: str = state.status or "automatic"
        if state.status == "stuck":
            detail = f"stuck: waiting on {part.waiting_on}"
        log(db, project, by, "part_status", "part", part.key, detail, now)
        changed = True
    if target != "stuck" and "status" in given and part.waiting_on and "waiting_on" not in given:
        part.waiting_on = None  # no longer stuck, so the reason is stale
        changed = True
    return changed


def apply_milestone_state(
    db: Session, project: Project, row: Milestone, state: MilestoneState, by: str, now: datetime
) -> bool:
    given = state.model_fields_set
    changed = False
    if "proof" in given and row.proof_text != state.proof:
        row.proof_text = state.proof
        changed = True
        if state.proof:
            log(db, project, by, "milestone_proof", "milestone", row.code, state.proof, now)
    if "status" in given and row.status_override != state.status:
        row.status_override = state.status
        log(
            db,
            project,
            by,
            "milestone_status",
            "milestone",
            row.code,
            state.status or "automatic",
            now,
        )
        changed = True
    keeps_exit = row.exit_met_at is not None and "exit_met" not in given
    if keeps_exit and "proof" in given and not state.proof:
        db.flush()
        if not _has_live_image(db, "milestone", row.id, now):
            raise unprocessable(f"milestone {row.code}: a met exit needs its proof")
    if "exit_met" in given:
        if state.exit_met in (None, False):
            if row.exit_met_at is not None:
                row.exit_met_at = None
                log(db, project, by, "milestone_exit_cleared", "milestone", row.code, None, now)
                changed = True
        else:
            db.flush()
            if not (row.proof_text or _has_live_image(db, "milestone", row.id, now)):
                raise unprocessable(
                    f"milestone {row.code}: exit met needs proof "
                    "(a test line with real numbers, or a screenshot)"
                )
            met = _when(state.exit_met, now)
            explicit = not isinstance(state.exit_met, bool)
            if row.exit_met_at is None or (explicit and row.exit_met_at != met):
                row.exit_met_at = met
                log(db, project, by, "milestone_exit_met", "milestone", row.code, row.exit, now)
                changed = True
    return changed


# --------------------------------------------------------------------------- items


def _mark_done(
    db: Session,
    project: Project,
    item: Item,
    by: str,
    now: datetime,
    when: datetime | None = None,
    link: str | None = None,
) -> bool:
    if item.status == "done":
        return False
    item.status = "done"
    item.done_at = when or now
    item.done_by = by
    if link:
        item.link = link
    log(db, project, by, "item_done", "item", item.key, item.title, now)
    return True


def _reopen(db: Session, project: Project, item: Item, by: str, now: datetime) -> bool:
    if item.status != "done":
        return False
    item.status = "open"
    item.done_at = None
    item.done_by = None
    log(db, project, by, "item_reopened", "item", item.key, item.title, now)
    return True


def _items_by_key(db: Session, project: Project, keys: list[str]) -> list[Item]:
    wanted = list(dict.fromkeys(keys))
    rows = {
        i.key: i
        for i in db.scalars(select(Item).where(Item.project_id == project.id, Item.key.in_(wanted)))
    }
    missing = [k for k in wanted if k not in rows or rows[k].status == "dropped"]
    if missing:
        raise not_found(f"unknown items: {', '.join(missing)}")
    return [rows[k] for k in wanted]


def tick(
    db: Session, project: Project, keys: list[str], by: str, link: str | None
) -> tuple[list[str], list[str]]:
    """Mark items done. Any unknown key is a 404 and nothing is changed."""
    now = utcnow()
    items = _items_by_key(db, project, keys)
    changed = [i.key for i in items if _mark_done(db, project, i, by, now, link=link)]
    return changed, [i.key for i in items if i.key not in changed]


def reopen(db: Session, project: Project, keys: list[str], by: str) -> tuple[list[str], list[str]]:
    now = utcnow()
    items = _items_by_key(db, project, keys)
    changed = [i.key for i in items if _reopen(db, project, i, by, now)]
    return changed, [i.key for i in items if i.key not in changed]


# --------------------------------------------------------------------------- sync


def _check_unique(body: SyncBody) -> None:
    codes: set[str] = set()
    parts: set[str] = set()
    items: set[str] = set()
    for milestone in body.milestones:
        if milestone.code in codes:
            raise unprocessable(f"milestone code {milestone.code} is used twice")
        codes.add(milestone.code)
        for part in milestone.parts:
            key = part.key or slugify(part.name)
            if not key:
                raise unprocessable(f"part {part.name!r} needs a key")
            if key in parts:
                raise unprocessable(f"part key {key} is used twice")
            parts.add(key)
            for item in part.items:
                if item.key in items:
                    raise unprocessable(f"item key {item.key} is used twice")
                items.add(item.key)


def _set(row: object, **values: object) -> bool:
    changed = False
    for name, value in values.items():
        if getattr(row, name) != value:
            setattr(row, name, value)
            changed = True
    return changed


def sync(db: Session, slug: str, body: SyncBody, actor: Actor) -> SyncResult:
    """Upsert a whole roadmap by slug, code and key. Idempotent; never deletes history."""
    _check_unique(body)
    now = utcnow()
    by = actor.who(body.by)
    given = body.model_fields_set
    purge_expired_images(db, now)

    project = db.scalar(select(Project).where(Project.slug == slug))
    created = project is None
    changed = created
    if project is None:
        project = Project(slug=slug, name=body.name, created_at=now, updated_at=now)
        db.add(project)
        db.flush()
    changed |= _set(project, name=body.name)
    if "description" in given:
        changed |= _set(project, description=body.description)
    if "repo" in given:
        changed |= _set(project, repo_url=body.repo)
    if "next" in given and project.next != body.next:
        project.next = body.next
        changed = True
        log(db, project, by, "next_set", "project", slug, body.next, now)

    milestones = {
        m.code: m for m in db.scalars(select(Milestone).where(Milestone.project_id == project.id))
    }
    parts = {p.key: p for p in db.scalars(select(Part).where(Part.project_id == project.id))}
    items = {i.key: i for i in db.scalars(select(Item).where(Item.project_id == project.id))}
    counts = {"milestones": Counts(), "parts": Counts(), "items": Counts()}
    ticked = 0
    seen_m: set[str] = set()
    seen_p: set[str] = set()
    seen_i: set[str] = set()

    def note(kind: str, ref_kind: str, ref: str, detail: str | None) -> None:
        log(db, project, by, kind, ref_kind, ref, detail, now)

    # Structure first, so that the state rules below (done needs no open items) see every item.
    part_rows: list[tuple[Part, PartState]] = []
    milestone_rows: list[tuple[Milestone, MilestoneState]] = []
    for m_pos, m_in in enumerate(body.milestones):
        seen_m.add(m_in.code)
        m_row = milestones.get(m_in.code)
        if m_row is None:
            m_row = Milestone(project_id=project.id, code=m_in.code, name=m_in.name)
            db.add(m_row)
            db.flush()
            counts["milestones"].added += 1
            note("milestone_added", "milestone", m_in.code, m_in.name)
        elif m_row.removed_at is not None:
            m_row.removed_at = None
            counts["milestones"].restored += 1
            note("milestone_restored", "milestone", m_in.code, m_in.name)
        if _set(
            m_row, position=m_pos, name=m_in.name, exit=m_in.exit, needs=list(m_in.needs) or None
        ):
            counts["milestones"].updated += 1
        milestone_rows.append((m_row, m_in))

        for p_pos, p_in in enumerate(m_in.parts):
            key = p_in.key or slugify(p_in.name)
            seen_p.add(key)
            p_row = parts.get(key)
            if p_row is None:
                p_row = Part(project_id=project.id, milestone_id=m_row.id, key=key, name=p_in.name)
                db.add(p_row)
                db.flush()
                counts["parts"].added += 1
                note("part_added", "part", key, p_in.name)
            elif p_row.removed_at is not None:
                p_row.removed_at = None
                counts["parts"].restored += 1
                note("part_restored", "part", key, p_in.name)
            if _set(
                p_row,
                milestone_id=m_row.id,
                position=p_pos,
                name=p_in.name,
                needs=list(p_in.needs) or None,
            ):
                counts["parts"].updated += 1
            part_rows.append((p_row, p_in))

            for i_pos, i_in in enumerate(p_in.items):
                seen_i.add(i_in.key)
                i_row = items.get(i_in.key)
                if i_row is None:
                    i_row = Item(
                        project_id=project.id, part_id=p_row.id, key=i_in.key, title=i_in.title
                    )
                    db.add(i_row)
                    counts["items"].added += 1
                    note("item_added", "item", i_in.key, i_in.title)
                elif i_row.status == "dropped":
                    i_row.status = "done" if i_row.done_at else "open"
                    counts["items"].restored += 1
                    note("item_restored", "item", i_in.key, i_in.title)
                if _set(i_row, part_id=p_row.id, position=i_pos, title=i_in.title):
                    counts["items"].updated += 1
                if "link" in i_in.model_fields_set and _set(i_row, link=i_in.link):
                    counts["items"].updated += 1
                if "done" in i_in.model_fields_set:
                    if i_in.done in (None, False):
                        ticked += _reopen(db, project, i_row, by, now)
                    else:
                        ticked += _mark_done(
                            db,
                            project,
                            i_row,
                            i_in.by or by,
                            now,
                            when=_when(i_in.done, now),
                        )

    for key, i_row in items.items():
        if key not in seen_i and i_row.status != "dropped":
            i_row.status = "dropped"  # done_at, done_by and link stay: that is the history
            counts["items"].removed += 1
            note("item_dropped", "item", key, i_row.title)
    for key, p_row in parts.items():
        if key not in seen_p and p_row.removed_at is None:
            p_row.removed_at = now
            counts["parts"].removed += 1
            note("part_removed", "part", key, p_row.name)
    for code, m_row in milestones.items():
        if code not in seen_m and m_row.removed_at is None:
            m_row.removed_at = now
            counts["milestones"].removed += 1
            note("milestone_removed", "milestone", code, m_row.name)

    db.flush()
    state_changed = False
    for part_row, part_state in part_rows:
        state_changed |= apply_part_state(
            db, project, part_row, only_part_state(part_state), by, now
        )
    for milestone_row, milestone_state in milestone_rows:
        state_changed |= apply_milestone_state(
            db, project, milestone_row, only_milestone_state(milestone_state), by, now
        )

    changed = (
        changed
        or state_changed
        or ticked > 0
        or any(c.added or c.updated or c.removed or c.restored for c in counts.values())
    )
    if created:
        # A brand-new roadmap gets one "created" row, not one per milestone, part and item.
        db.flush()
        db.execute(delete(Event).where(Event.project_id == project.id))
        total = counts["items"].added
        log(
            db,
            project,
            by,
            "project_created",
            "project",
            slug,
            f"{counts['milestones'].added} milestones, {counts['parts'].added} parts, "
            f"{total} items",
            now,
        )
    elif changed:
        project.updated_at = now
    return SyncResult(
        slug=slug,
        created=created,
        changed=changed,
        milestones=counts["milestones"],
        parts=counts["parts"],
        items=counts["items"],
        ticked=ticked,
    )


def only_part_state(part: PartState) -> PartState:
    fields = part.model_fields_set & set(PartState.model_fields)
    return PartState.model_validate({f: getattr(part, f) for f in fields})


def only_milestone_state(milestone: MilestoneState) -> MilestoneState:
    fields = milestone.model_fields_set & set(MilestoneState.model_fields)
    return MilestoneState.model_validate({f: getattr(milestone, f) for f in fields})


# --------------------------------------------------------------------------- read model


def percent(done: int, total: int) -> int:
    """Rounded, but 100 only when everything is done and at least 1 once anything is."""
    if total <= 0 or done <= 0:
        return 0
    if done >= total:
        return 100
    return min(99, max(1, round(done * 100 / total)))


def _progress(done: int, total: int, unit: Unit) -> Progress:
    return Progress(done=done, total=total, unit=unit, percent=percent(done, total))


def _proof(text: str | None, images: list[ProofImage], now: datetime) -> ProofOut:
    out = []
    for image in images:
        expired = image.expires_at <= now
        out.append(
            ProofImageOut(
                id=image.id,
                label=image.label,
                url=None if expired else f"{API_PREFIX}/proof-images/{image.id}",
                created_at=image.created_at,
                expires_at=image.expires_at,
                expired=expired,
            )
        )
    return ProofOut(text=text, images=out)


def _part_state(
    stored: str | None, has_proof: bool, done: int, total: int
) -> tuple[PartStatus, Progress]:
    """The status a part shows and its progress, from its counted (not dropped) items."""
    if stored == "done" and total > done:
        stored = None  # items were added after it was closed: it is open again
    effective: PartStatus
    if stored is not None:
        effective = stored  # type: ignore[assignment]
    elif total > 0 and done == total and has_proof:
        effective = "done"
    elif done > 0:
        effective = "in_progress"
    else:
        effective = "idle"
    if total > 0:
        return effective, _progress(done, total, "items")
    return effective, _progress(1 if effective == "done" else 0, 1, "parts")


def _part_out(
    part: Part, code: str, items: list[Item], images: list[ProofImage], now: datetime
) -> PartOut:
    counted = [i for i in items if i.status != "dropped"]
    done = sum(1 for i in counted if i.status == "done")
    total = len(counted)
    all_done = total > 0 and done == total
    # A screenshot that has expired was still given as proof: the part does not fall back.
    has_proof = bool(part.proof_text) or bool(images)
    effective, progress = _part_state(part.status, has_proof, done, total)
    done_at = None
    if effective == "done":
        done_at = part.done_at or max((i.done_at for i in counted if i.done_at), default=None)
    return PartOut(
        key=part.key,
        name=part.name,
        milestone=code,
        status=effective,
        needs_proof=all_done and not has_proof and effective != "done",
        waiting_on=part.waiting_on if effective == "stuck" else None,
        note=part.note,
        lane=part.lane,
        lane_state=part.lane_state,
        done_at=done_at,
        proof=_proof(part.proof_text, images, now),
        progress=progress,
        needs=list(part.needs or []),
        items=[
            ItemOut(
                key=i.key,
                title=i.title,
                status=i.status,
                link=i.link,
                done_at=i.done_at,
                done_by=i.done_by,
            )
            for i in items
        ],
    )


def _milestone_out(
    row: Milestone, parts: list[PartOut], images: list[ProofImage], now: datetime
) -> MilestoneOut:
    done = sum(p.progress.done for p in parts)
    total = sum(p.progress.total for p in parts)
    unit: Unit = "items" if any(p.progress.unit == "items" for p in parts) else "parts"
    started = done > 0 or any(p.status != "idle" for p in parts)
    effective: MilestoneStatus
    if row.status_override is not None:
        effective = row.status_override  # type: ignore[assignment]
    elif row.exit_met_at is not None:
        effective = "exit_met"
    else:
        effective = "in_progress" if started else "not_started"
    return MilestoneOut(
        code=row.code,
        name=row.name,
        exit=row.exit,
        status=effective,
        exit_met_at=row.exit_met_at,
        proof=_proof(row.proof_text, images, now),
        progress=_progress(done, total, unit),
        parts=parts,
        needs=list(row.needs or []),
    )


def decision_media_url(slug: str, key: str) -> str:
    return f"{API_PREFIX}/{slug}/decisions/{key}/media"


def decisions_out(db: Session, rows: Sequence[tuple[Decision, str]]) -> list[DecisionOut]:
    """Decisions with their picture or video (one query for all of them)."""
    shown = media.live(db, "decision", [str(row.id) for row, _ in rows])
    return [decision_out(row, slug, shown.get(str(row.id))) for row, slug in rows]


def decision_out(row: Decision, slug: str, shown: media.Media | None = None) -> DecisionOut:
    return DecisionOut(
        chat_url=row.chat_url,
        media=media.out(shown, decision_media_url(slug, row.key)),
        id=row.id,
        project=slug,
        key=row.key,
        question=row.question,
        context=row.context,
        options=[str(o) for o in row.options],
        default=row.default_option,
        meanwhile=row.meanwhile,
        asked_by=row.asked_by,
        created_at=row.created_at,
        answered_at=row.answered_at,
        answer=row.answer,
        answer_option=row.answer_option,
        answered_by=row.answered_by,
        seen_at=row.seen_at,
        part=row.part_key,
        kind=row.kind or "choice",
        option_details=[OptionDetail.model_validate(d) for d in row.option_details or []],
        steps=[str(s) for s in row.steps or []],
        price=row.price,
        snoozed_until=row.snoozed_until,
    )


def milestones_out(db: Session, project: Project, now: datetime) -> list[MilestoneOut]:
    rows = db.scalars(
        select(Milestone)
        .where(Milestone.project_id == project.id, Milestone.removed_at.is_(None))
        .order_by(Milestone.position, Milestone.id)
    ).all()
    parts: dict[int, list[Part]] = defaultdict(list)
    for part in db.scalars(
        select(Part)
        .where(Part.project_id == project.id, Part.removed_at.is_(None))
        .order_by(Part.position, Part.id)
    ):
        parts[part.milestone_id].append(part)
    items: dict[int, list[Item]] = defaultdict(list)
    for item in db.scalars(
        select(Item).where(Item.project_id == project.id).order_by(Item.position, Item.id)
    ):
        items[item.part_id].append(item)
    images: dict[tuple[str, int], list[ProofImage]] = defaultdict(list)
    for image in db.scalars(
        select(ProofImage).where(ProofImage.project_id == project.id).order_by(ProofImage.id)
    ):
        images[(image.owner_kind, image.owner_id)].append(image)
    return [
        _milestone_out(
            row,
            [
                _part_out(p, row.code, items[p.id], images[("part", p.id)], now)
                for p in parts[row.id]
            ],
            images[("milestone", row.id)],
            now,
        )
        for row in rows
    ]


@dataclass
class Outline:
    """A roadmap without its texts: enough for the progress, the blocked parts and their weight."""

    nodes: list[deps.Node]
    milestone_needs: dict[str, list[str]]
    unit: Unit


def outlines(db: Session, project_ids: Collection[int]) -> dict[int, Outline]:
    """The outline of each project: three queries however many there are, items only counted."""
    out = {i: Outline([], {}, "parts") for i in project_ids}
    if not out:
        return out
    for project_id, code, needs in db.execute(
        select(Milestone.project_id, Milestone.code, Milestone.needs).where(
            Milestone.project_id.in_(out), Milestone.removed_at.is_(None)
        )
    ):
        out[project_id].milestone_needs[code] = list(needs or [])
    counts = {
        part_id: (done, total)
        for part_id, done, total in db.execute(
            select(Item.part_id, func.sum(case((Item.status == "done", 1), else_=0)), func.count())
            .where(Item.project_id.in_(out), Item.status != "dropped")
            .group_by(Item.part_id)
        )
    }
    # An expired screenshot still counts as proof, as in ``_part_out``.
    has_image = (
        select(ProofImage.id)
        .where(
            ProofImage.owner_kind == "part",
            ProofImage.owner_id == Part.id,
            ProofImage.project_id == Part.project_id,
        )
        .exists()
    )
    for part in db.execute(
        select(
            Part.id,
            Part.project_id,
            Part.key,
            Part.status,
            Part.needs,
            Part.proof_text,
            Milestone.code,
            has_image.label("has_image"),
        )
        .join(Milestone, Milestone.id == Part.milestone_id)
        .where(Part.project_id.in_(out), Part.removed_at.is_(None), Milestone.removed_at.is_(None))
        .order_by(Milestone.position, Milestone.id, Part.position, Part.id)
    ):
        done, total = counts.get(part.id, (0, 0))
        has_proof = bool(part.proof_text) or part.has_image
        status, progress = _part_state(part.status, has_proof, done, total)
        outline = out[part.project_id]
        if progress.unit == "items":
            outline.unit = "items"
        outline.nodes.append(
            deps.Node(
                key=part.key,
                milestone=part.code,
                done=progress.done,
                total=progress.total,
                finished=status == "done",
                stuck=status == "stuck",
                needs=list(part.needs or []),
            )
        )
    return out


def _summary(
    project: Project, progress: Progress, needs_you: int, blocked: int
) -> dict[str, object]:
    """The list row of a project."""
    return {
        "slug": project.slug,
        "name": project.name,
        "description": project.description,
        "repo": project.repo_url,
        "next": project.next,
        "archived": project.archived,
        "updated_at": project.updated_at,
        "progress": progress,
        "needs_you": needs_you,
        "blocked": blocked,
    }


def list_projects(db: Session, include_archived: bool) -> list[ProjectSummary]:
    now = utcnow()
    query = select(Project).order_by(Project.archived, Project.name, Project.id)
    if not include_archived:
        query = query.where(Project.archived.is_(False))
    projects = db.scalars(query).all()
    waiting: dict[int, int] = defaultdict(int)
    asked: dict[int, set[str | None]] = defaultdict(set)
    for project_id, part_key, snoozed_until in db.execute(
        select(Decision.project_id, Decision.part_key, Decision.snoozed_until).where(
            Decision.answered_at.is_(None)
        )
    ):
        asked[project_id].add(part_key)
        # Snoozed questions wait for nobody until the snooze ends, so they leave the count.
        if snoozed_until is None or snoozed_until <= now:
            waiting[project_id] += 1
    trees = outlines(db, [p.id for p in projects])
    out = []
    for p in projects:
        nodes = trees[p.id].nodes
        progress = _progress(
            sum(n.done for n in nodes), sum(n.total for n in nodes), trees[p.id].unit
        )
        blocked = len(deps.blocked_keys(nodes, asked[p.id]))
        out.append(ProjectSummary.model_validate(_summary(p, progress, waiting[p.id], blocked)))
    return out


def project_detail(db: Session, project: Project) -> ProjectDetail:
    now = utcnow()
    milestones = milestones_out(db, project, now)
    open_rows = db.scalars(
        select(Decision)
        .where(Decision.project_id == project.id, Decision.answered_at.is_(None))
        .order_by(Decision.created_at, Decision.id)
    ).all()
    answered = db.scalars(
        select(Decision)
        .where(Decision.project_id == project.id, Decision.answered_at.is_not(None))
        .order_by(Decision.answered_at.desc(), Decision.id.desc())
        .limit(ANSWERED_SHOWN)
    ).all()
    breakdown, blockers = blocker_view(milestones, open_rows)
    held = {b.part: b.held_percent for b in blockers}
    waiting = [d for d in open_rows if not _snoozed(d, now)]
    unit: Unit = "items" if any(m.progress.unit == "items" for m in milestones) else "parts"
    progress = _progress(breakdown.done, breakdown.total, unit)
    blocked = sum(1 for m in milestones for p in m.parts if p.blocked)
    return ProjectDetail.model_validate(
        _summary(project, progress, len(waiting), blocked)
        | {
            "milestones": milestones,
            "breakdown": breakdown,
            "blockers": blockers,
            "decisions": DecisionsOut(
                open=_with_held(decisions_out(db, [(d, project.slug) for d in open_rows]), held),
                answered=decisions_out(db, [(d, project.slug) for d in answered]),
            ),
            "events": events(db, project, EVENTS_SHOWN),
        }
    )


def _snoozed(decision: Decision, now: datetime) -> bool:
    return decision.snoozed_until is not None and decision.snoozed_until > now


def _with_held(out: list[DecisionOut], held: dict[str, int]) -> list[DecisionOut]:
    """Open decisions carry how much of the roadmap their part holds back (None: not a blocker)."""
    for d in out:
        if d.answered_at is None and d.part is not None:
            d.held_percent = held.get(d.part)
    return out


def held_by_part(db: Session, project_ids: Collection[int]) -> dict[int, dict[str, int]]:
    """Per project: part key → the share of its items that wait for that part, per blocker."""
    asked: dict[int, set[str | None]] = defaultdict(set)
    for project_id, part_key in db.execute(
        select(Decision.project_id, Decision.part_key).where(
            Decision.project_id.in_(project_ids),
            Decision.answered_at.is_(None),
            Decision.part_key.is_not(None),
        )
    ):
        asked[project_id].add(part_key)
    held = {}
    for project_id, tree in outlines(db, project_ids).items():
        result = deps.analyse(tree.nodes, tree.milestone_needs, asked[project_id])
        total = result.total.total
        held[project_id] = {b.key: _held_percent(b, total) for b in result.blockers}
    return held


def _held_percent(blocker: deps.Blocker, total: int) -> int:
    return deps.shares([blocker.held_items, total - blocker.held_items], total)[0]


def _breakdown(b: deps.Breakdown) -> Breakdown:
    done, blocked, held, free = deps.shares([b.done, b.blocked, b.held_back, b.free], b.total)
    return Breakdown(
        total=b.total,
        done=b.done,
        blocked=b.blocked,
        held_back=b.held_back,
        free=b.free,
        done_percent=done,
        blocked_percent=blocked,
        held_back_percent=held,
        free_percent=free,
    )


def blocker_view(
    milestones: list[MilestoneOut], open_decisions: Sequence[Decision]
) -> tuple[Breakdown, list[BlockerOut]]:
    """Mark blocked and held-back parts in place; return the roadmap totals and the blockers."""
    parts = {p.key: p for m in milestones for p in m.parts}
    asked: dict[str, Decision] = {}
    for d in open_decisions:
        if d.part_key in parts:
            asked.setdefault(d.part_key, d)
    nodes = [
        deps.Node(
            key=p.key,
            milestone=m.code,
            done=p.progress.done,
            total=p.progress.total,
            finished=p.status == "done",
            stuck=p.status == "stuck",
            needs=p.needs,
        )
        for m in milestones
        for p in m.parts
    ]
    result = deps.analyse(nodes, {m.code: m.needs for m in milestones}, asked)
    for m in milestones:
        m.breakdown = _breakdown(result.by_milestone.get(m.code, deps.Breakdown(0, 0, 0, 0, 0)))
        for p in m.parts:
            p.blocked = p.key in result.blocked
            p.held_back_by = result.held_by.get(p.key, [])
    total = result.total.total
    out = []
    for b in result.blockers:
        part = parts[b.key]
        decision = asked.get(b.key)
        reason = part.waiting_on if part.status == "stuck" else None
        if not reason and decision is not None:
            reason = decision.question
        held_codes = list(dict.fromkeys(parts[k].milestone for k in b.held))
        out.append(
            BlockerOut(
                part=b.key,
                name=part.name,
                milestone=part.milestone,
                reason=reason or "",
                decision=decision.key if decision else None,
                decision_id=decision.id if decision else None,
                held_parts=b.held,
                held_milestones=held_codes,
                held_items=b.held_items,
                held_percent=_held_percent(b, total),
            )
        )
    return _breakdown(result.total), out


def events(db: Session, project: Project, limit: int) -> list[EventOut]:
    rows = db.scalars(
        select(Event).where(Event.project_id == project.id).order_by(Event.id.desc()).limit(limit)
    )
    return [EventOut.model_validate(row) for row in rows]


def decisions(db: Session, answered: str | None, project_slug: str | None) -> list[DecisionOut]:
    query = select(Decision, Project.slug).join(Project, Project.id == Decision.project_id)
    if project_slug:
        query = query.where(Project.slug == project_slug)
    if answered == "unseen":
        query = query.where(Decision.answered_at.is_not(None), Decision.seen_at.is_(None))
    elif answered == "yes":
        query = query.where(Decision.answered_at.is_not(None))
    elif answered == "no":
        query = query.where(Decision.answered_at.is_(None))
    rows = db.execute(query.order_by(Decision.created_at, Decision.id)).all()
    out = decisions_out(db, [(row, slug) for row, slug in rows])
    # Only projects with an open question about a part need their blockers worked out.
    asking = {row.project_id for row, _ in rows if row.answered_at is None and row.part_key}
    held = held_by_part(db, asking) if asking else {}
    for (row, _), d in zip(rows, out, strict=True):
        _with_held([d], held.get(row.project_id, {}))
    return out
