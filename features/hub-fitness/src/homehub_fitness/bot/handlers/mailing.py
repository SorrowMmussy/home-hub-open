"""The bot's mail job (switch ``HUB_FITNESS_MAIL``, off).

A cycle job next to the Telegram previews. With ``HUB_FITNESS_MAIL=off`` it returns at once:
no address is opened, no connection is made. With ``smtp``, at most once a minute:

1. **Codes** for members the owner approved (``emails.codes_due``): the code is made and its
   hash stored in one short transaction, committed before the send; the code itself is only
   in the mail.
2. **Previews by email** for members whose time has come (``preview.due(..., "email")``: the
   same rule as Telegram, channel ``email``, only with a proved address): built, claimed and
   committed before the send, exactly as ``bot/handlers/preview.send_one`` does.
3. With no database session open: **one SMTP connection for the batch** (at most 10 mails).
   The address is opened in memory for this and nowhere else.
4. One short transaction marks every result (the table of 3.6):

   ========  =================================================================================
   sent      preview ``sent``; the run of soft failures ends
   hard      the server refused the address: stopped (``bounced``), the address erased, the
             member told in Telegram, the preview channel falls back; the preview ``skipped``
             ``bounced``
   soft      a 4xx or a refused message: preview ``failed`` (tried again after 10 minutes, 3
             attempts), ``soft_fails + 1``; the third in a row stops the mail as ``hard`` does
   away      the server could not be reached or the connection was lost: ``failed``, never
             counted against the address; the job waits 10 minutes
   auth      the login (or the sender) was refused: the batch stops, mails pause for 6 hours,
             ``GET /agent/outbound`` shows ``mail: auth_failed``, the owner gets one line
   ========  =================================================================================

Caps: 3 code mails a member a day (``emails``), one preview mail a member and day (the unique
row of each date), ``HUB_FITNESS_MAIL_DAILY_CAP`` (40) for the whole process: over it a
preview is ``skipped`` ``cap`` and a code waits for tomorrow. Log lines hold member ids, dates
and result kinds; never an address, a code or a server's reply.
"""

import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from homehub_fitness.bot import texts
from homehub_fitness.models import Member
from homehub_fitness.outbound import mail_render
from homehub_fitness.outbound.mail import AUTH, AWAY, HARD, SENT, SOFT, Outgoing, SendResult
from homehub_fitness.services import emails, group, members, notify
from homehub_fitness.services import preview as svc
from homehub_fitness.services.common import FitnessError, get_profile, keyring

if TYPE_CHECKING:
    from homehub_fitness.bot.runner import Runner

log = logging.getLogger("homehub_fitness.bot")

SCAN_EVERY = 60.0  # seconds between two scans
PER_CYCLE = 10  # mails in one batch (one connection)
AWAY_WAIT = 600.0  # the server was away: the next try after 10 minutes
AUTH_PAUSE = 6 * 3600.0  # the login was refused: no try for 6 hours (or until a restart)
SCAN, PAUSED = "mail_scan", "mail_paused_until"  # the runner's memory (monotonic seconds)


@dataclass(frozen=True)
class Job:
    kind: str  # code | preview
    member_id: int
    outgoing: Outgoing
    preview_id: int | None = None
    for_date: date | None = None
    # the sealed address the mail went to: a result is settled only while the row still holds
    # it (a bounce of the old address erased one changed meanwhile)
    sealed: bytes | None = None


def due(runner: "Runner") -> None:
    """A cycle job: the codes and the previews by email that are due now."""
    config = runner.runtime.config
    if config.mail != "smtp":
        return
    mono = runner.clock.monotonic()
    if mono < float(runner.memory.get(PAUSED, float("-inf"))):
        return
    if mono - float(runner.memory.get(SCAN, float("-inf"))) < SCAN_EVERY:
        return
    runner.memory[SCAN] = mono
    now = runner.clock.now()
    today = runner.bot.today(now)
    with runner.session() as db:
        room = config.mail_daily_cap - svc.mails_today(db, now, config.tz, today)
        codes = emails.codes_due(db, today)
        found = svc.due(db, now, config.tz, svc.EMAIL) if config.preview == "on" else []
        db.rollback()  # reads only
    jobs: list[Job] = []
    for member_id in codes:
        if len(jobs) >= PER_CYCLE or room <= 0:
            break
        job = _code_job(runner, member_id, now, today)
        if job is not None:
            jobs.append(job)
            room -= 1
    for item in found:
        if len(jobs) >= PER_CYCLE:
            break
        job = _preview_job(runner, item, now, over_cap=room <= 0)
        if job is not None:
            jobs.append(job)
            room -= 1
    if len(codes) + len(found) > PER_CYCLE:
        runner.memory[SCAN] = float("-inf")  # more waiting: the next cycle scans again
    if jobs:
        results = runner.mailer.send([j.outgoing for j in jobs])
        _settle(runner, jobs, results, now, today)


def _links(runner: "Runner") -> mail_render.Links:
    return mail_render.Links(runner.bot.username)


# --- 1. a code ------------------------------------------------------------------------------


def _code_job(runner: "Runner", member_id: int, now: datetime, today: date) -> Job | None:
    with runner.session() as db:
        ctx = runner.runtime.ctx_for(db, member_id, today=today, now=lambda: now)
        try:
            address, sealed = emails.open_address(ctx, "approved")
        except FitnessError:
            return None
        code = emails.make_code(db, keyring(ctx), member_id, now)
        if code is None:
            return None
        db.commit()
    config = runner.runtime.config
    message = mail_render.code_mail(code, _links(runner), sender=config.mail_from, now=now)
    message["To"] = address
    return Job("code", member_id, Outgoing(message, address), sealed=sealed)


# --- 2. a preview ---------------------------------------------------------------------------


def _build(runner: "Runner", item: svc.Due, now: datetime) -> tuple[Any, str]:
    """(the preview or the skip, the member's cards choice); (None, "") when the member
    changed since the scan (left, switched it off, the address stopped): nothing to do."""
    with runner.session() as db:
        member = db.get(Member, item.member_id)
        n = notify.row(db, item.member_id)
        e = emails.row(db, item.member_id)
        if (
            member is None
            or member.status != "active"
            or n is None
            or n.preview not in notify.EMAIL_MODES
            or e is None
            or e.state != "active"
        ):
            return None, ""
        ctx = runner.runtime.ctx_for(db, member.id, today=item.local_date, now=lambda: now)
        profile = get_profile(ctx)
        if profile is None:
            return svc.Skip("no_profile"), n.cards
        built = svc.build(ctx, profile, item.for_date)
        db.rollback()  # the build's own commit (an old session closed) is done; reads only
        return built, n.cards


def _preview_job(runner: "Runner", item: svc.Due, now: datetime, *, over_cap: bool) -> Job | None:
    try:
        built, cards = _build(runner, item, now)
    except Exception as exc:  # a bug in the build: a failed attempt, never a loop
        built, cards = svc.Skip(f"error:{type(exc).__name__}"), "new"
        log.warning(
            "mail preview: member %s, %s: build failed: %s",
            item.member_id, item.for_date, type(exc).__name__,
        )  # fmt: skip
    if built is None:
        return None
    with runner.session() as db:
        preview_id = svc.claim(db, item.member_id, item.for_date, svc.EMAIL, now)
        if preview_id is None:
            return None
        reason = built.reason if isinstance(built, svc.Skip) else ("cap" if over_cap else None)
        address: str | None = None
        sealed: bytes | None = None
        if reason is None and not _still_wanted(db, item.member_id):
            reason = "no_email"  # changed since the build: checked again here
        if reason is None:
            ctx = runner.runtime.ctx_for(db, item.member_id, today=item.local_date, now=lambda: now)
            try:
                address, sealed = emails.open_address(ctx, "active")
            except FitnessError:
                reason = "no_email"
        if reason is not None:
            state = svc.FAILED if reason.startswith("error:") else svc.SKIPPED
            svc.mark(db, preview_id, state, now, reason=reason)
        db.commit()
    if reason is not None or address is None:
        log.info("mail preview: member %s, %s: %s", item.member_id, item.for_date, reason)
        return None
    config = runner.runtime.config
    images = mail_render.Images(config.mail_images, config.media_url)
    try:
        message = mail_render.preview_mail(
            runner.runtime.catalog, built, item.local_date, _links(runner), images,
            sender=config.mail_from, now=now, cards=cards,
        )  # fmt: skip
    except Exception as exc:  # a bug in the renderer: this row fails, the others go
        _mark_failed(runner, preview_id, f"error:{type(exc).__name__}", now)
        log.warning(
            "mail preview: member %s: render failed: %s", item.member_id, type(exc).__name__
        )
        return None
    message["To"] = address
    out = Outgoing(message, address)
    return Job("preview", item.member_id, out, preview_id, item.for_date, sealed)


def _still_wanted(db: Any, member_id: int) -> bool:
    """In the claim's own transaction: an active member who still wants mail, with an address
    proved by the code (``open_address`` checks the state again)."""
    member = db.get(Member, member_id)
    n = notify.row(db, member_id)
    return (
        member is not None
        and member.status == "active"
        and n is not None
        and n.preview in notify.EMAIL_MODES
    )


def _mark_failed(runner: "Runner", preview_id: int, reason: str, now: datetime) -> None:
    with runner.session() as db:
        svc.mark(db, preview_id, svc.FAILED, now, reason=reason)
        db.commit()


# --- 4. the results -------------------------------------------------------------------------


def _settle_code(db: Any, job: Job, result: SendResult, now: datetime, today: date) -> None:
    if not emails.holds(db, job.member_id, job.sealed):
        # the address changed (or went) while the server talked: this result is the old
        # address's; a code mail that left still counts against the day
        if result.kind in (SENT, SOFT):
            emails.count_code_mail(db, job.member_id, now, today)
        return
    if result.kind == SENT:
        emails.code_mailed(db, job.member_id, now, today, ok=True)
    elif result.kind == HARD:
        emails.mark_bounced(db, job.member_id, now)
    elif result.kind == SOFT:
        if not emails.soft_failed(db, job.member_id, now):
            emails.code_mailed(db, job.member_id, now, today, ok=False)
    else:  # away, auth: it never left; made again later, not counted
        emails.code_unsent(db, job.member_id, now)


def _settle_preview(db: Any, job: Job, result: SendResult, now: datetime) -> None:
    if job.preview_id is None:  # pragma: no cover - a preview job always has its row
        return
    same = emails.holds(db, job.member_id, job.sealed)
    if result.kind == SENT:
        svc.mark(db, job.preview_id, svc.SENT, now)
        if same:
            emails.mail_sent(db, job.member_id, now)
    elif not same:  # the old address's result: the row is decided, the new address untouched
        svc.mark(db, job.preview_id, svc.SKIPPED, now, reason="no_email")
    elif result.kind == HARD:
        emails.mark_bounced(db, job.member_id, now)
        svc.mark(db, job.preview_id, svc.SKIPPED, now, reason="bounced")
    elif result.kind == SOFT:
        svc.mark(db, job.preview_id, svc.FAILED, now, reason=f"error:smtp{result.code or ''}")
        emails.soft_failed(db, job.member_id, now)
    else:
        reason = "error:auth" if result.kind == AUTH else "error:network"
        svc.mark(db, job.preview_id, svc.FAILED, now, reason=reason)


def _settle(
    runner: "Runner", jobs: Sequence[Job], results: Sequence[SendResult], now: datetime, today: date
) -> None:
    with runner.session() as db:
        for job, result in zip(jobs, results, strict=True):
            if job.kind == "code":
                _settle_code(db, job, result, now, today)
            else:
                _settle_preview(db, job, result, now)
        db.commit()
    kinds = Counter(r.kind for r in results)
    log.info("mail: %s", ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))
    for job, result in zip(jobs, results, strict=True):
        if result.kind != SENT:
            log.info("mail %s: member %s: %s %s", job.kind, job.member_id, result.kind, result.code)
    mono = runner.clock.monotonic()
    if kinds[AUTH]:
        runner.memory[PAUSED] = mono + AUTH_PAUSE
        _state(runner, "auth_failed", now)
    elif kinds[AWAY]:
        runner.memory[PAUSED] = mono + AWAY_WAIT
    elif kinds[SENT]:
        _state(runner, "ok", now)


def _state(runner: "Runner", state: str, now: datetime) -> None:
    """The mail's state for ``GET /agent/outbound``, written when it changes; a refused login
    tells the owner once (one line in their private chat)."""
    with runner.session() as db:
        row = group.get_state(db, "outbound")
        value = row.value if row is not None and isinstance(row.value, dict) else {}
        before = value.get("mail", {}).get("state") if isinstance(value.get("mail"), dict) else None
        if before == state:
            return
        boss = members.owner(db)
        if state == "auth_failed" and boss is not None and boss.tg_user_id is not None:
            body = {"text": texts.MAIL_AUTH_FAILED, "parse_mode": "HTML"}
            group.enqueue(db, boss.tg_user_id, "sendMessage", body, now)
            db.commit()
    runner.publish_outbound(mail={"mode": runner.runtime.config.mail, "state": state})
