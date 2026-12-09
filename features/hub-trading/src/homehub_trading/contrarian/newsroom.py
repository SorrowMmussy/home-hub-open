"""Stories about tracked companies, thesis checks and the proposals they carry,
stored.

The spider's own table (``trading_news_items``) is only read here: a story a feed carried is
*linked* from ``company_news``, never copied into the spider's tables or changed there. Stories
the company sources fetched (filings, GDELT, the optional provider) are kept in
``company_news`` itself, deduplicated with the spider's own keys.

News can open a thesis check and propose a change; it never moves a number. A proposal becomes
a number only when the owner accepts it (:mod:`.actions`).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homehub_trading.contrarian import alert_rules, book, matcher, outbox, stages, tags
from homehub_trading.contrarian.book import Context
from homehub_trading.contrarian.matcher import Match, Story, Tracked
from homehub_trading.contrarian.models import (
    Alert,
    Company,
    CompanyNews,
    Flag,
    FlagEvidence,
    Override,
    Proposal,
    Snapshot,
    ValuationVersion,
)
from homehub_trading.contrarian.sources import CompanyStory, Target
from homehub_trading.contrarian.tags import TagHit
from homehub_trading.models import SUMMARY_MAX, TITLE_MAX, URL_MAX, NewsItem
from homehub_trading.store import MIN_TITLE_FOR_MATCH, TITLE_WINDOW
from homehub_trading.text import dedupe_keys, normalize_title, plain_text

DISTRESS_TAGS = ("accounting", "debt", "delisting")  # criterion C12
FUNDAMENTALS = "fundamentals"
WATCHED_CRITERIA = ("C5", "C7", "C10")  # newly failing on a held name: a minor check
FIRST_RUN_WINDOW = timedelta(hours=72)
TRACKING_ORDER = {"owner": 0, "system": 1}
# The note of a check closed because its only stories were "not about this company".
DISMISSED = "Its only story was dismissed: not about this company."
RANK = {"major": 0, "minor": 1}  # a check covers the stories of its severity and milder ones


# ---------------------------------------------------------------------------- tracked


def tracked(db: Session) -> list[Company]:
    """The tracked companies: holdings first, then the owner's watchlist, then the system's."""
    held = book.held_company_ids(db)
    rows = db.scalars(select(Company).where(Company.tracking != "none")).all()
    return sorted(
        rows,
        key=lambda c: (c.id not in held, TRACKING_ORDER.get(c.tracking, 2), c.symbol, c.id),
    )


def core_name(company: Company) -> str:
    """The name the matcher looks for: the stored core name, else the legal name's core form. A
    ".com" legal name is always read by :func:`matcher.core_form` ("Amazon.com, Inc." ->
    "Amazon"), whatever was stored for it ("Amazon com")."""
    if company.core_name and ".com" not in company.name.casefold():
        return company.core_name
    return matcher.core_form(company.name) or company.core_name


def as_tracked(company: Company) -> Tracked:
    return Tracked(
        id=company.id,
        symbol=company.symbol,
        name=company.name,
        core_name=core_name(company),
        former_names=tuple(company.former_names or ()),
        aliases=tuple(company.aliases or ()),
        negative_keywords=tuple(company.negative_keywords or ()),
    )


def as_target(company: Company) -> Target:
    name = core_name(company) or company.symbol
    return Target(company.id, company.symbol, name, company.cik, company.exchange)


# ---------------------------------------------------------------------------- stories


@dataclass(frozen=True)
class Linked:
    """What storing one story did."""

    news: CompanyNews
    opened: tuple[Flag, ...] = ()
    alerts: tuple[Alert, ...] = ()


def _spider_item(db: Session, title: str, url: str, at: datetime) -> NewsItem | None:
    """The spider's row for the same story (same canonical URL, or the same headline within
    72 hours): the spider's own dedupe rule, read-only."""
    _, title_key, url_key = dedupe_keys(title, url)
    found = db.scalar(select(NewsItem).where(NewsItem.url_key == url_key).limit(1))
    if found is None and len(normalize_title(title)) >= MIN_TITLE_FOR_MATCH:
        found = db.scalar(
            select(NewsItem)
            .where(
                NewsItem.title_key == title_key,
                NewsItem.published_at >= at - TITLE_WINDOW,
                NewsItem.published_at <= at + TITLE_WINDOW,
            )
            .limit(1)
        )
    return found


def _known(
    db: Session, company_id: int, story_key: str, title: str, title_key: str, at: datetime
) -> bool:
    """Is the story already on this company: the same key, or the same headline within 72
    hours (a dismissed story counts: it never comes back)?"""
    if db.scalar(
        select(CompanyNews.id).where(
            CompanyNews.company_id == company_id, CompanyNews.story_key == story_key
        )
    ):
        return True
    if len(normalize_title(title)) < MIN_TITLE_FOR_MATCH:
        return False
    return bool(
        db.scalar(
            select(CompanyNews.id)
            .where(
                CompanyNews.company_id == company_id,
                CompanyNews.title_key == title_key,
                CompanyNews.published_at >= at - TITLE_WINDOW,
                CompanyNews.published_at <= at + TITLE_WINDOW,
            )
            .limit(1)
        )
    )


def _save(
    db: Session,
    ctx: Context,
    company: Company,
    link: Match,
    *,
    origin: str,
    story_key: str,
    title: str,
    summary: str,
    url: str,
    published_at: datetime,
    news_item_id: int | None = None,
    accession: str = "",
    form: str = "",
    items: Sequence[str] = (),
    source_tags: Sequence[str] = (),
    own_filing: bool = False,
) -> Linked | None:
    _, title_key, _ = dedupe_keys(title, url)
    if _known(db, company.id, story_key, title, title_key, published_at):
        return None
    hits = tags.tag_story(title, summary, form, items)
    row = CompanyNews(
        company_id=company.id,
        origin=origin,
        story_key=story_key[:80],
        news_item_id=news_item_id,
        url=url[:URL_MAX],
        title=title,
        summary=summary,
        published_at=published_at,
        title_key=title_key,
        accession=accession,
        form=form,
        items=list(items),
        relevance=link.relevance,
        matched_by=list(link.matched_by),
        tags=[{"tag": h.tag, "severity": h.severity, "label": h.label} for h in hits],
        kind=link.kind,
        created_at=ctx.now,
    )
    db.add(row)
    db.flush()
    opened: list[Flag] = []
    alerts: list[Alert] = []
    check_origin = "filing" if own_filing else "feed"  # only its own filing counts as one
    for hit in hits:
        if not tags.opens_check(hit, kind=link.kind, origin=check_origin, source_tags=source_tags):
            continue
        flag, is_new, alert = open_check(db, ctx, company, hit, row)
        if is_new:
            opened.append(flag)
        if alert is not None:
            alerts.append(alert)
    if own_filing:
        alerts += _filing_effects(db, ctx, company, row)
    return Linked(row, tuple(opened), tuple(alerts))


def link_feed_item(
    db: Session, ctx: Context, item: NewsItem, companies: Sequence[Company]
) -> list[Linked]:
    """Match one story of the spider against the tracked companies and link it."""
    by_id = {c.id: c for c in companies}
    story = Story(item.title, item.summary or "", origin="feed")
    out: list[Linked] = []
    for link in matcher.match(story, [as_tracked(c) for c in companies]):
        done = _save(
            db,
            ctx,
            by_id[link.company_id],
            link,
            origin="feed",
            story_key=f"feed:{item.id}",
            title=item.title,
            summary=item.summary or "",
            url=item.url,
            published_at=item.published_at,
            news_item_id=item.id,
            source_tags=tuple(item.tags or ()),
        )
        if done is not None:
            out.append(done)
    return out


def link_feed(
    db: Session, ctx: Context, after_id: int | None, companies: Sequence[Company]
) -> tuple[list[Linked], int]:
    """Link every story of the spider newer than the cursor. Returns (the links written, the
    new cursor). The first run starts three days back. The spider's rows are not modified."""
    query = select(NewsItem).order_by(NewsItem.id)
    if after_id is None:
        query = query.where(NewsItem.fetched_at >= ctx.now - FIRST_RUN_WINDOW)
    else:
        query = query.where(NewsItem.id > after_id)
    written: list[Linked] = []
    cursor = after_id or 0
    for item in db.scalars(query):
        cursor = max(cursor, item.id)
        if companies:
            written += link_feed_item(db, ctx, item, companies)
    return written, cursor


def store_story(
    db: Session, ctx: Context, story: CompanyStory, companies: Sequence[Company]
) -> list[Linked]:
    """Keep one story of a company source. A story a feed already carried is linked instead of
    stored a second time; a filing is always about its filer."""
    draft = story.draft
    title = plain_text(draft.title, TITLE_MAX)
    url = draft.url.strip()
    if not title or not url.startswith(("https://", "http://")) or len(url) > URL_MAX:
        return []
    summary = plain_text(draft.summary, SUMMARY_MAX)
    published = min(draft.published_at or ctx.now, ctx.now)
    by_id = {c.id: c for c in companies}
    filer = story.company_ids[0] if story.origin == "filing" and story.company_ids else None
    read = Story(
        title, summary, origin=story.origin, filing_of=filer, asked=frozenset(story.company_ids)
    )
    feed_item = None if story.origin == "filing" else _spider_item(db, title, url, published)
    _, _, url_key = dedupe_keys(title, url)
    key = f"filing:{story.accession or draft.external_id}" if filer else f"url:{url_key[:60]}"
    out: list[Linked] = []
    for link in matcher.match(read, [as_tracked(c) for c in companies]):
        company = by_id[link.company_id]
        own = filer == company.id
        if story.origin == "filing" and not own:
            continue  # a filing is its filer's story
        done = _save(
            db,
            ctx,
            company,
            link,
            origin="feed" if feed_item is not None else story.origin,
            story_key=f"feed:{feed_item.id}" if feed_item is not None else key,
            title=title,
            summary=summary,
            url=url,
            published_at=published,
            news_item_id=feed_item.id if feed_item is not None else None,
            accession=story.accession,
            form=story.form,
            items=story.items,
            source_tags=tuple(feed_item.tags or ()) if feed_item is not None else (),
            own_filing=own,
        )
        if done is not None:
            out.append(done)
    return out


def _filing_effects(db: Session, ctx: Context, company: Company, row: CompanyNews) -> list[Alert]:
    """What a company's own filing does besides its tags: an earnings 8-K marks "results out"
    (no number changes), and bankruptcy or unreliable statements (8-K 1.03, 4.02) break the
    thesis of a held company at once (rule TB1)."""
    snapshot = stages.ensure_snapshot(db, company, ctx.today)
    if "2.02" in tags.item_numbers(row.items):
        stages.set_extras(snapshot, results_out=row.published_at.date().isoformat())
    broken = tags.thesis_break_items(row.items)
    if not broken or book.open_position(db, company.id) is None:
        return []
    words = {
        "1.03": "bankruptcy filing (8-K item 1.03)",
        "4.02": "financial statements can't be relied on (8-K item 4.02)",
    }
    stages.set_extras(snapshot, thesis_break=words[broken[0]])
    applied = stages.apply(
        db, ctx, company, session=snapshot.as_of, price=snapshot.price, ref=row.story_key
    )
    return list(applied.alerts)


def dismiss(db: Session, news: CompanyNews, by: str, now: datetime) -> list[Flag]:
    """ "Not about this company": the link is dismissed and never counts again. A check that
    rested on dismissed stories alone is closed as intact, with :data:`DISMISSED` as its note;
    such a check takes no further story (:func:`open_check`), and its open proposal expires."""
    if news.dismissed_at is not None:
        return []
    news.dismissed_at, news.dismissed_by = now, by
    db.flush()
    closed: list[Flag] = []
    flag_ids = db.scalars(
        select(FlagEvidence.flag_id).where(FlagEvidence.company_news_id == news.id)
    ).all()
    for flag in db.scalars(select(Flag).where(Flag.id.in_(flag_ids), Flag.resolved_at.is_(None))):
        live = db.scalar(
            select(CompanyNews.id)
            .join(FlagEvidence, FlagEvidence.company_news_id == CompanyNews.id)
            .where(FlagEvidence.flag_id == flag.id, CompanyNews.dismissed_at.is_(None))
            .limit(1)
        )
        if live is None:
            flag.resolved_at, flag.resolved_by = now, by
            flag.resolved_outcome = "intact"
            flag.resolved_note = DISMISSED
            closed.append(flag)
            for proposal in open_proposals(db, flag.company_id):
                if proposal.flag_id == flag.id:
                    proposal.expired_at = now
    db.flush()
    return closed


def company_news(
    db: Session,
    company_id: int,
    *,
    kind: str | None = None,
    tag: str | None = None,
    limit: int = 100,
    include_dismissed: bool = False,
) -> list[CompanyNews]:
    """A company's stories, newest first. ``kind``: about, mention or filing."""
    query = (
        select(CompanyNews)
        .where(CompanyNews.company_id == company_id)
        .order_by(CompanyNews.published_at.desc(), CompanyNews.id.desc())
    )
    if not include_dismissed:
        query = query.where(CompanyNews.dismissed_at.is_(None))
    if kind == "filing":
        query = query.where(CompanyNews.origin == "filing")
    elif kind in ("about", "mention"):
        query = query.where(CompanyNews.kind == kind)
    rows = list(db.scalars(query))
    if tag:
        rows = [r for r in rows if any(t.get("tag") == tag for t in r.tags or [])]
    return rows[:limit]


# ----------------------------------------------------------------------- thesis checks


def open_flags(
    db: Session, company_id: int | None = None, severity: str | None = None
) -> list[Flag]:
    query = select(Flag).where(Flag.resolved_at.is_(None)).order_by(Flag.id)
    if company_id is not None:
        query = query.where(Flag.company_id == company_id)
    if severity is not None:
        query = query.where(Flag.severity == severity)
    return list(db.scalars(query))


def flags(db: Session, status: str | None = None, company_id: int | None = None) -> list[Flag]:
    query = select(Flag).order_by(Flag.opened_at.desc(), Flag.id.desc())
    if status == "open":
        query = query.where(Flag.resolved_at.is_(None))
    elif status == "resolved":
        query = query.where(Flag.resolved_at.is_not(None))
    if company_id is not None:
        query = query.where(Flag.company_id == company_id)
    return list(db.scalars(query))


def evidence(db: Session, flag_id: int) -> list[tuple[FlagEvidence, CompanyNews | None]]:
    rows = db.execute(
        select(FlagEvidence, CompanyNews)
        .outerjoin(CompanyNews, CompanyNews.id == FlagEvidence.company_news_id)
        .where(FlagEvidence.flag_id == flag_id)
        .order_by(FlagEvidence.seen_at, FlagEvidence.id)
    )
    return [(e, n) for e, n in rows]


def distress(db: Session, company: Company) -> list[str]:
    """Criterion C12's first half: the open major checks of the kinds accounting, debt
    distress and delisting."""
    return [
        f"{f.tag}: {f.label}" if f.label else f.tag
        for f in open_flags(db, company.id, "major")
        if f.tag in DISTRESS_TAGS
    ]


def _attach(db: Session, flag: Flag, news: CompanyNews | None, now: datetime) -> None:
    news_id = news.id if news is not None else None
    known = db.scalar(
        select(FlagEvidence.id).where(
            FlagEvidence.flag_id == flag.id, FlagEvidence.company_news_id == news_id
        )
    )
    if known is None:
        db.add(FlagEvidence(flag_id=flag.id, company_news_id=news_id, seen_at=now))
        db.flush()


def open_check(
    db: Session, ctx: Context, company: Company, hit: TagHit, news: CompanyNews | None
) -> tuple[Flag, bool, Alert | None]:
    """Open a thesis check, or add the story to the one that is there.

    One open check per company and tag: a further story attaches to it as evidence
    and sends nothing. A minor story attaches to an open major check of its tag too; a major
    story while only a minor check of its tag is open opens a major check beside it (a check's
    severity is never raised in place: checks are append-only). A story within seven days of
    the first story of a check the owner already answered attaches to that check too (the same
    news wave does not re-open what the owner just resolved); a check closed because its only
    story was dismissed takes nothing more. Returns (the check, whether it is new, its alert).
    """
    found = _covering_check(db, ctx, company, hit, news)
    if found is not None:
        _attach(db, found, news, ctx.now)
        return found, False, None
    flag = Flag(
        company_id=company.id,
        tag=hit.tag,
        severity=hit.severity,
        label=hit.label[:200],
        source=(news.story_key if news is not None else FUNDAMENTALS)[:120],
        opened_at=ctx.now,
    )
    db.add(flag)
    db.flush()
    _attach(db, flag, news, ctx.now)
    alert = None
    if hit.severity == "major":
        held = book.open_position(db, company.id) is not None
        proposal = propose_discount(db, ctx, company, flag, news) if held else None
        terms = None
        if proposal is not None and proposal.current_value and proposal.proposed_value:
            terms = (
                float(proposal.basis.get("discount", 0.0)),
                proposal.current_value,
                proposal.proposed_value,
            )
        text = alert_rules.thesis_check(company.symbol, hit.label, terms, company.currency)
        alert = outbox.add(
            db, alert_rules.draft("thesis_check", text, flag.id, company.id, held=held), ctx
        )
    return flag, True, alert


def _covering_check(
    db: Session, ctx: Context, company: Company, hit: TagHit, news: CompanyNews | None
) -> Flag | None:
    """The check a story of this tag and severity belongs to, if there is one: an open check
    of the tag at least as grave (the gravest, then the newest), else the newest answered one
    at least as grave whose news wave (seven days from its first story) the story is in."""
    rank = RANK.get(hit.severity, len(RANK))
    rows = db.scalars(
        select(Flag)
        .where(Flag.company_id == company.id, Flag.tag == hit.tag)
        .order_by(Flag.id.desc())
    ).all()
    covering = [f for f in rows if RANK.get(f.severity, len(RANK)) <= rank]
    still_open = [f for f in covering if f.resolved_at is None]
    if still_open:
        return min(still_open, key=lambda f: RANK.get(f.severity, len(RANK)))
    answered = next((f for f in covering if f.resolved_note != DISMISSED), None)
    if answered is None:
        return None
    window = timedelta(days=ctx.params.news.check_window_days)
    first = db.scalar(
        select(func.min(CompanyNews.published_at))
        .join(FlagEvidence, FlagEvidence.company_news_id == CompanyNews.id)
        .where(FlagEvidence.flag_id == answered.id, CompanyNews.dismissed_at.is_(None))
    )
    began = first if first is not None else answered.opened_at
    at = news.published_at if news is not None else ctx.now
    return answered if at - began < window else None


def fundamentals_check(
    db: Session,
    ctx: Context,
    company: Company,
    before: Iterable[dict[str, object]],
    now: Iterable[dict[str, object]],
) -> Flag | None:
    """C5, C7 or C10 newly failing on a held company opens a minor check "fundamentals"."""
    was = {str(c.get("id")): bool(c.get("passed")) for c in before}
    failing = [
        f"{c.get('id')} {c.get('name', '')}".strip()
        for c in now
        if c.get("id") in WATCHED_CRITERIA and not c.get("passed") and was.get(str(c.get("id")))
    ]
    if not failing:
        return None
    hit = TagHit(FUNDAMENTALS, "minor", "now fails: " + ", ".join(failing), False, "words")
    flag, _, _ = open_check(db, ctx, company, hit, None)
    return flag


# --------------------------------------------------------------------------- proposals


def open_proposals(
    db: Session, company_id: int | None = None, kind: str | None = None
) -> list[Proposal]:
    query = (
        select(Proposal)
        .where(Proposal.decided_at.is_(None), Proposal.expired_at.is_(None))
        .order_by(Proposal.id)
    )
    if company_id is not None:
        query = query.where(Proposal.company_id == company_id)
    if kind is not None:
        query = query.where(Proposal.kind == kind)
    return list(db.scalars(query))


def proposals(
    db: Session, status: str | None = None, company_id: int | None = None
) -> list[Proposal]:
    query = select(Proposal).order_by(Proposal.created_at.desc(), Proposal.id.desc())
    if company_id is not None:
        query = query.where(Proposal.company_id == company_id)
    rows = list(db.scalars(query))
    return [p for p in rows if status is None or proposal_status(p) == status]


def proposal_status(p: Proposal) -> str:
    """open, accepted, rejected or expired: derived from the stamps."""
    if p.decided_at is not None:
        return p.decided_decision or "rejected"
    return "expired" if p.expired_at is not None else "open"


def expire_proposals(db: Session, now: datetime) -> int:
    """An unanswered proposal expires after 30 days."""
    rows = [p for p in open_proposals(db) if p.expires_at <= now]
    for p in rows:
        p.expired_at = now
    db.flush()
    return len(rows)


def add_proposal(
    db: Session,
    ctx: Context,
    company: Company,
    kind: str,
    *,
    current: float | None,
    proposed: float | None,
    basis: dict[str, object],
    flag_id: int | None = None,
) -> Proposal:
    """Write a proposal. One open proposal per company and kind: an older open one of the same
    kind is closed as expired (its numbers are out of date)."""
    for old in open_proposals(db, company.id, kind):
        old.expired_at = ctx.now
    snapshot = db.get(Snapshot, company.id)
    version = store_version_no(db, snapshot)
    row = Proposal(
        company_id=company.id,
        kind=kind,
        flag_id=flag_id,
        valuation_version_no=version,
        current_value=current,
        proposed_value=proposed,
        basis=basis,
        created_at=ctx.now,
        expires_at=ctx.now + timedelta(days=ctx.params.lifecycle.proposal_days),
    )
    db.add(row)
    db.flush()
    return row


def store_version_no(db: Session, snapshot: Snapshot | None) -> int | None:
    """The number of the valuation version a snapshot shows."""
    if snapshot is None or snapshot.valuation_version_id is None:
        return None
    version = db.get(ValuationVersion, snapshot.valuation_version_id)
    return version.version_no if version is not None else None


def active_discount(db: Session, company_id: int) -> tuple[float, Override | None]:
    """(the risk discount in force, the override that set it)."""
    row = db.scalars(
        select(Override)
        .where(
            Override.company_id == company_id,
            Override.field == "risk_discount",
            Override.cleared_at.is_(None),
        )
        .order_by(Override.id.desc())
        .limit(1)
    ).first()
    try:
        return (float(row.value), row) if row is not None else (0.0, None)
    except (TypeError, ValueError):
        return 0.0, row


def propose_discount(
    db: Session, ctx: Context, company: Company, flag: Flag, news: CompanyNews | None
) -> Proposal | None:
    """A major check on a held company proposes a risk discount on its sell point, from the
    discount table. ``None`` when the tag has no discount, there is no sell point, or a
    discount at least as large is already in force."""
    discount = float(ctx.params.news.risk_discounts.get(flag.tag, 0.0))
    snapshot = db.get(Snapshot, company.id)
    if discount <= 0 or snapshot is None or not snapshot.sell_point or not snapshot.fair_base:
        return None
    now, _ = active_discount(db, company.id)
    if discount <= now:
        return None
    basis: dict[str, object] = {
        "tag": flag.tag,
        "label": flag.label,
        "discount": discount,
        "discount_now": now,
        "fair_base": snapshot.fair_base,
    }
    if news is not None:
        basis.update(news_id=news.id, title=news.title, url=news.url)
    return add_proposal(
        db,
        ctx,
        company,
        "risk_discount",
        current=snapshot.sell_point,
        proposed=snapshot.fair_base * (1.0 - discount),
        basis=basis,
        flag_id=flag.id,
    )


def propose_removal(db: Session, ctx: Context, company: Company, flag: Flag) -> Proposal | None:
    """A check resolved "intact" while the discount it brought is active proposes to remove
    that discount."""
    discount, override = active_discount(db, company.id)
    snapshot = db.get(Snapshot, company.id)
    if override is None or discount <= 0 or snapshot is None or not snapshot.fair_base:
        return None
    accepted = db.scalars(
        select(Proposal).where(
            Proposal.company_id == company.id,
            Proposal.kind == "risk_discount",
            Proposal.flag_id == flag.id,
            Proposal.decided_decision == "accepted",
        )
    ).first()
    if accepted is None:
        return None
    return add_proposal(
        db,
        ctx,
        company,
        "remove_discount",
        current=snapshot.sell_point,
        proposed=snapshot.fair_base,
        basis={"override_id": override.id, "discount_now": discount, "label": flag.label},
        flag_id=flag.id,
    )


def propose_model_target(
    db: Session,
    ctx: Context,
    company: Company,
    *,
    target: float,
    model_now: float,
    model_before: float | None,
    source: str,
) -> Proposal:
    """A new filing moved the model's sell point while the owner's own target is set: "The
    model now says $142 (was $131). Your target is $150." Applied only when accepted."""
    return add_proposal(
        db,
        ctx,
        company,
        "model_target",
        current=target,
        proposed=model_now,
        basis={"model_now": model_now, "model_before": model_before, "source": source},
    )
