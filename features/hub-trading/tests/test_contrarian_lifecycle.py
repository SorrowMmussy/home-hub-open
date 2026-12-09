"""Sleeve D: the sell-point lifecycle.

Two halves: the pure state machine (:func:`lifecycle.next_stage`, one test per row of the
transition table of 5.1 and each 3 % band), and the same transitions stored by
:func:`stages.apply` on the Hub test database (one stage event per change, the alert of the
change, nothing on a replay). Fixture: Northwind Tools (made up): buy price 32.26,
sell point 73.27, near target 65.94; first tranche at 30.10, stop 16.555.
"""

from datetime import date, timedelta
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import Session, sessionmaker

from homehub_trading.contrarian import book, follow, lifecycle, stages
from homehub_trading.contrarian.lifecycle import (
    BUY_ZONE,
    CANDIDATE,
    CLOSED,
    HELD,
    NEAR_TARGET,
    SELL_POINT,
    SELL_SIGNAL,
    STOP,
    THESIS_BREAK,
    WATCHING,
    Facts,
    Stage,
)
from homehub_trading.contrarian.models import Alert, StageEvent
from homehub_trading.contrarian.params import LifecycleParams
from tests import dbook as b

P = LifecycleParams()
BUY, SELL, STOP_AT = 32.26, 73.27, 16.555
NEAR = 0.90 * SELL

NONE = Stage()
CAND, WATCH, ZONE = Stage(CANDIDATE), Stage(WATCHING), Stage(BUY_ZONE)
HOLD, NEAR_T = Stage(HELD), Stage(NEAR_TARGET)
AT_SELL, AT_STOP, BROKEN = (
    Stage(SELL_SIGNAL, SELL_POINT),
    Stage(SELL_SIGNAL, STOP),
    Stage(SELL_SIGNAL, THESIS_BREAK),
)
HELD_STAGES = (HOLD, NEAR_T, AT_SELL, AT_STOP, BROKEN)


def open_facts(**kw: object) -> Facts:
    """A company with no position, watched by the owner, with the fixture's buy price."""
    values: dict[str, object] = {"tracked": True, "tier": "gem", "tier_before": "gem"}
    values |= {"buy_price": BUY, "sell_point": SELL, "near_target": NEAR, "price": 40.0}
    return Facts(**(values | kw))  # type: ignore[arg-type]


def held_facts(**kw: object) -> Facts:
    """An open position with the fixture's levels."""
    values: dict[str, object] = {"held": True, "tracked": True, "tier": "gem"}
    values |= {"buy_price": BUY, "sell_point": SELL, "near_target": NEAR, "stop": STOP_AT}
    values |= {"price": 40.0}
    return Facts(**(values | kw))  # type: ignore[arg-type]


def nxt(stage: Stage, f: Facts) -> tuple[Stage, str, str | None] | None:
    t = lifecycle.next_stage(stage, f, P)
    return None if t is None else (t.stage, t.cause, t.alert)


# ======================================================================= the pure machine


def test_none_to_candidate_when_the_tier_becomes_near_or_on_sale_with_no_alert() -> None:
    for tier in ("near", "on_sale"):
        f = Facts(tier=tier, tier_before=None, buy_price=BUY, price=40.0)
        assert nxt(NONE, f) == (CAND, "tier", None)
        assert nxt(CAND, f) is None  # it stays a candidate
    assert nxt(NONE, Facts(tier="approaching")) is None  # a count in the funnel only
    assert nxt(CAND, Facts(tier=None)) == (NONE, "tier", None)  # dropped out of every tier


@pytest.mark.parametrize("before", [NONE, CAND])
def test_a_new_gem_goes_to_the_buy_zone_and_is_tracked_with_the_gem_alert(before: Stage) -> None:
    f = Facts(tier="gem", tier_before="near", buy_price=BUY, price=30.10)
    t = lifecycle.next_stage(before, f, P)
    assert t is not None and (t.stage, t.cause, t.alert, t.track) == (ZONE, "tier", "new_gem", True)
    # a gem that was a gem at the scan before is no news; a full tracked list leaves it listed
    assert nxt(before, Facts(tier="gem", tier_before="gem")) in (None, (CAND, "tier", None))
    full = Facts(tier="gem", tier_before="near", can_track=False)
    assert nxt(before, full) in (None, (CAND, "tier", None))


def test_a_new_gem_settles_in_the_buy_zone_once_it_is_tracked() -> None:
    f = Facts(tier="gem", tier_before=None, buy_price=BUY, price=30.10)
    assert [t.stage for t in lifecycle.settle(NONE, f, P)] == [ZONE]


def test_candidate_to_watching_when_the_owner_clicks_watch() -> None:
    assert nxt(CAND, open_facts(tier="near")) == (WATCH, "watch", None)
    assert nxt(NONE, open_facts(tier=None)) == (WATCH, "watch", None)


def test_watching_to_buy_zone_at_or_under_the_buy_price() -> None:
    assert nxt(WATCH, open_facts(price=BUY)) == (ZONE, "price", "buy_zone")
    assert nxt(WATCH, open_facts(price=BUY - 0.01)) == (ZONE, "price", "buy_zone")
    assert nxt(WATCH, open_facts(price=BUY + 0.01)) is None
    assert nxt(WATCH, open_facts(price=None)) is None
    assert nxt(WATCH, open_facts(price=10.0, buy_price=None)) is None  # not valued


def test_buy_zone_to_watching_only_above_1_03_times_the_buy_price() -> None:
    edge = 1.03 * BUY
    assert nxt(ZONE, open_facts(price=edge)) is None  # inside the band
    assert nxt(ZONE, open_facts(price=BUY + 0.5)) is None
    assert nxt(ZONE, open_facts(price=edge + 0.01)) == (WATCH, "price", None)
    assert nxt(ZONE, open_facts(buy_price=None)) == (WATCH, "levels", None)  # no buy price left


@pytest.mark.parametrize("before", [WATCH, ZONE, CAND, NONE])
def test_the_first_buy_makes_it_held(before: Stage) -> None:
    assert nxt(before, held_facts()) == (HOLD, "first_buy", None)


def test_held_to_near_target_at_90_percent_of_the_sell_point() -> None:
    assert nxt(HOLD, held_facts(price=NEAR)) == (NEAR_T, "price", "near_target")
    assert nxt(HOLD, held_facts(price=NEAR - 0.01)) is None


def test_near_target_back_to_held_only_under_87_percent_of_the_sell_point() -> None:
    assert nxt(NEAR_T, held_facts(price=0.87 * SELL + 0.001)) is None
    assert nxt(NEAR_T, held_facts(price=0.88 * SELL)) is None
    assert nxt(NEAR_T, held_facts(price=0.87 * SELL - 0.01)) == (HOLD, "price", None)


@pytest.mark.parametrize("before", [HOLD, NEAR_T])
def test_the_sell_point_is_hit_at_or_above_it(before: Stage) -> None:
    assert nxt(before, held_facts(price=SELL)) == (AT_SELL, "sell_point", "sell_point")
    assert nxt(before, held_facts(price=SELL - 0.01)) in (None, (NEAR_T, "price", "near_target"))


def test_a_sell_point_signal_goes_back_to_near_target_under_97_percent_logged_not_alerted() -> None:
    assert nxt(AT_SELL, held_facts(price=0.97 * SELL)) is None
    assert nxt(AT_SELL, held_facts(price=SELL * 1.5)) is None
    assert nxt(AT_SELL, held_facts(price=0.97 * SELL - 0.01)) == (NEAR_T, "price", None)


@pytest.mark.parametrize("before", [HOLD, NEAR_T, AT_SELL])
def test_a_thesis_break_gives_the_sell_signal(before: Stage) -> None:
    f = held_facts(price=50.0, thesis_break="TB4: revenue 20% below a year ago")
    assert nxt(before, f) == (BROKEN, "thesis_break", "thesis_break")


@pytest.mark.parametrize("before", (*HELD_STAGES[:3], BROKEN))
def test_a_close_at_or_under_the_stop_gives_the_stop_signal_from_any_held_stage(
    before: Stage,
) -> None:
    assert nxt(before, held_facts(price=STOP_AT)) == (AT_STOP, "stop", "stop")
    assert nxt(before, held_facts(price=STOP_AT - 1)) == (AT_STOP, "stop", "stop")
    if before != BROKEN:  # a cent over the stop is no stop signal
        assert nxt(before, held_facts(price=STOP_AT + 0.001)) in (
            None,
            (HOLD, "price", None),
            (NEAR_T, "price", None),
        )


def test_a_stop_or_thesis_break_signal_never_clears_by_a_later_price() -> None:
    for price in (STOP_AT + 0.01, 30.0, NEAR, SELL, SELL * 2):
        assert nxt(AT_STOP, held_facts(price=price)) is None
        assert nxt(AT_STOP, held_facts(price=price, thesis_break="TB1")) is None
        assert nxt(BROKEN, held_facts(price=price)) is None
        assert nxt(BROKEN, held_facts(price=price, thesis_break="")) is None
    assert AT_STOP.exit_due and BROKEN.exit_due and not AT_SELL.exit_due


@pytest.mark.parametrize("before", HELD_STAGES)
def test_the_last_share_sold_closes_and_the_company_is_watched_again(before: Stage) -> None:
    f = open_facts(price=40.0)
    assert nxt(before, f) == (Stage(CLOSED), "sold", None)
    assert nxt(Stage(CLOSED), f) == (WATCH, "closed", None)
    assert [t.stage.name for t in lifecycle.settle(before, f, P)] == [CLOSED, WATCHING]


def test_buy_zone_levels_apply_only_without_a_position_and_target_levels_only_with_one() -> None:
    # a held company under its buy price is not "in the buy zone"; a watched one over its sell
    # point has no sell signal
    assert nxt(HOLD, held_facts(price=BUY - 5)) is None
    assert nxt(WATCH, open_facts(price=SELL * 1.2)) is None
    assert nxt(ZONE, open_facts(price=BUY - 5, sell_point=1.0, near_target=0.9)) is None


def test_a_held_company_with_no_sell_point_stays_held() -> None:
    assert nxt(HOLD, held_facts(sell_point=None, near_target=None, price=500.0)) is None
    assert nxt(NEAR_T, held_facts(sell_point=None, near_target=None)) == (HOLD, "levels", None)
    assert nxt(HOLD, held_facts(sell_point=None, price=1.0)) == (AT_STOP, "stop", "stop")


def test_unwatching_drops_back_to_where_the_screen_puts_it() -> None:
    assert nxt(WATCH, Facts(tier="near")) == (CAND, "unwatch", None)
    assert nxt(ZONE, Facts(tier=None)) == (NONE, "unwatch", None)


def test_a_first_buy_above_the_sell_point_settles_on_the_sell_signal() -> None:
    steps = lifecycle.settle(WATCH, held_facts(price=SELL + 1), P)
    assert [(t.stage, t.cause) for t in steps] == [
        (HOLD, "first_buy"),
        (AT_SELL, "sell_point"),
    ]


def test_a_stage_and_its_reason_go_together() -> None:
    with pytest.raises(ValueError):
        Stage(SELL_SIGNAL)
    with pytest.raises(ValueError):
        Stage(HELD, STOP)
    with pytest.raises(ValueError):
        Stage("bought")
    assert AT_STOP.text == "sell_signal (stop)" and NONE.text == "none"


def test_buy_zone_alerts_first_again_or_nothing() -> None:
    assert lifecycle.buy_zone_alert(True, None, P) == "first"
    assert lifecycle.buy_zone_alert(False, 5, P) == "again"
    assert lifecycle.buy_zone_alert(False, 4, P) == ""
    assert lifecycle.buy_zone_alert(False, None, P) == ""


def test_reminders_come_every_five_sessions_and_stop_at_the_third() -> None:
    due = [lifecycle.reminder_due(n, P) for n in range(0, 30)]
    assert due[:5] == [0] * 5 and due[5] == 1 and due[10] == 2 and due[15] == 3
    assert set(due[15:]) == {3}  # the third stays the third: its key stops a repeat


# --------------------------------------------------------------------------- property 8

BANDS = {
    # (stage, the facts it stands on, the price range of its band)
    "buy_zone": (ZONE, open_facts, BUY * 0.5, 1.03 * BUY),
    # at exactly 0.87 x the sell point it stays (float noise aside: prices are cents)
    "near_target": (NEAR_T, held_facts, 0.87 * SELL + 1e-9, SELL - 1e-6),
    "sell_point": (AT_SELL, held_facts, 0.97 * SELL, SELL * 3),
}


@given(
    band=st.sampled_from(sorted(BANDS)),
    shares=st.lists(st.floats(0.0, 1.0, allow_nan=False), min_size=1, max_size=30),
)
def test_property_8_a_price_moving_inside_a_band_never_changes_the_stage(
    band: str, shares: list[float]
) -> None:
    stage, make, low, high = BANDS[band]
    for share in shares:
        price = low + (high - low) * share
        assert lifecycle.settle(stage, make(price=price), P) == [], (band, price)


@given(
    held=st.booleans(),
    tracked=st.booleans(),
    tier=st.sampled_from([None, "gem", "near", "on_sale", "approaching"]),
    tier_before=st.sampled_from([None, "gem", "near"]),
    price=st.one_of(st.none(), st.floats(0.01, 300.0, allow_nan=False)),
    start=st.sampled_from([NONE, CAND, WATCH, ZONE, *HELD_STAGES, Stage(CLOSED)]),
    broken=st.booleans(),
)
def test_property_8_replaying_a_session_adds_no_event(
    held: bool,
    tracked: bool,
    tier: str | None,
    tier_before: str | None,
    price: float | None,
    start: Stage,
    broken: bool,
) -> None:
    make = held_facts if held else open_facts
    f = make(
        tracked=tracked or held,
        tier=tier,
        tier_before=tier_before,
        price=price,
        thesis_break="TB2" if broken else "",
    )
    steps = lifecycle.settle(start, f, P)
    final = steps[-1].stage if steps else start
    tracked_now = f.tracked or any(t.track for t in steps)
    again = Facts(**{**f.__dict__, "tracked": tracked_now})
    assert lifecycle.settle(final, again, P) == []


# ===================================================================== stored by apply


def apply(
    db: Session, c: book.Context, scene: b.Scene, price: float | None, day: date = b.FRIDAY
) -> stages.Applied:
    b.set_price(db, scene.company, price or 0.0, day) if price is not None else None
    return stages.apply(db, c, scene.company, session=day, price=price)


def kinds(db: Session) -> list[str]:
    return [a.kind for a in b.alerts(db)]


def test_stored_a_scan_that_finds_a_new_gem_tracks_it_and_sends_the_gem_line(
    session: Session, tmp_path: Path
) -> None:
    c = b.ctx(tmp_path)
    s = b.scene(
        session, drawdown=0.62, revenue_multiple=2.4, extras={"old_price_day": "2019-03-15"}
    )
    done = stages.apply(session, c, s.company, session=b.FRIDAY, price=30.10, scan=True)
    assert done.stage == ZONE and s.company.tracking == "system"
    assert b.stages_of(session, s.company) == [(BUY_ZONE, "", "tier")]
    (alert,) = b.alerts(session)
    assert alert.text == (
        "🟢 GEM NWTL $30.10 · buy ≤ $32.26 · sell point $73.27 (+143%) · down 62%, back to its "
        "2019 price, revenue 2.4× · plan 3 × €98, stop $16.56"  # noqa: RUF001
    )
    # the same session again: nothing new
    again = stages.apply(session, c, s.company, session=b.FRIDAY, price=30.10, scan=True)
    assert not again.changed and len(b.alerts(session)) == 1
    # and the next scan, still a gem, is no new gem
    later = stages.apply(
        session, c, s.company, session=b.sessions(b.FRIDAY, 1), price=30.0, scan=True,
        tier_before="gem",
    )  # fmt: skip
    assert not later.changed


def test_stored_a_candidate_is_listed_without_an_alert_and_dropped_when_it_leaves(
    session: Session, tmp_path: Path
) -> None:
    c = b.ctx(tmp_path)
    s = b.scene(session, tier="near", price=35.0)
    stages.apply(session, c, s.company, session=b.FRIDAY, price=35.0, scan=True)
    s.snapshot.tier = None
    stages.apply(
        session, c, s.company, session=b.sessions(b.FRIDAY, 1), price=60.0, scan=True,
        tier_before="near",
    )  # fmt: skip
    assert b.stages_of(session, s.company) == [(CANDIDATE, "", "tier"), ("", "", "tier")]
    assert b.alerts(session) == []


def test_stored_buy_zone_first_entry_a_short_absence_and_a_re_entry(
    session: Session, tmp_path: Path
) -> None:
    """ "BUY ZONE" the first time, nothing after a short absence (under 5 sessions
    outside), "BUY ZONE again" after 5 or more."""
    c = b.ctx(tmp_path)
    s = b.scene(session, tier="near", price=40.0, tracking="owner")
    day = b.FRIDAY
    assert apply(session, c, s, 40.0, day).stage == WATCH  # watched, above the buy price

    def at(n: int, price: float) -> stages.Applied:
        return apply(session, c, s, price, b.sessions(day, n))

    assert at(1, 32.0).stage == ZONE
    assert at(2, 33.0).stage == ZONE  # inside the 3 % band: stays, no alert
    assert at(3, 33.3).stage == WATCH  # over 1.03 x 32.26 = 33.23
    assert at(6, 32.0).stage == ZONE  # 3 sessions outside: no alert
    assert at(7, 34.0).stage == WATCH
    assert at(12, 31.5).stage == ZONE  # 5 sessions outside: "again"
    texts = [a.text for a in b.alerts(session)]
    assert texts == [
        "🟢 BUY ZONE NWTL $32.00 ≤ $32.26 · sell point $73.27 · plan 3 × €98, stop $17.60",  # noqa: RUF001
        "🟢 BUY ZONE again NWTL $31.50 ≤ $32.26 · sell point $73.27 · plan 3 × €98, stop $17.33",  # noqa: RUF001
    ]
    assert [e.to_stage for e in b.stage_events(session, s.company)] == [
        WATCHING,
        BUY_ZONE,
        WATCHING,
        BUY_ZONE,
        WATCHING,
        BUY_ZONE,
    ]


def test_stored_a_watched_company_that_fails_a_hard_check_says_so_in_its_buy_zone_line(
    session: Session, tmp_path: Path
) -> None:
    c = b.ctx(tmp_path)
    s = b.scene(session, tier=None, price=40.0, tracking="owner", criteria=b.criteria("C5"))
    stages.set_extras(s.snapshot, failed_hard=["C5"])
    apply(session, c, s, 40.0)
    apply(session, c, s, 31.0, b.sessions(b.FRIDAY, 1))
    (alert,) = b.alerts(session)
    assert alert.text.startswith("🟢 BUY ZONE NWTL $31.00 ≤ $32.26 · sell point $73.27 · ")
    assert "Screen fails: C5" in alert.text


def test_stored_held_near_target_sell_point_and_back_through_the_bands(
    session: Session, tmp_path: Path
) -> None:
    c = b.ctx(tmp_path)
    s = b.held(session, c)
    assert b.stages_of(session, s.company) == [(HELD, "", "first_buy")]
    sell = s.snapshot.sell_point
    assert sell is not None and round(sell, 2) == 73.27
    day = b.FRIDAY
    path = [
        (65.95, NEAR_T),  # >= 0.90 x 73.27 = 65.943: near target, alert
        (63.75, NEAR_T),  # inside the band (0.87 x 73.27 = 63.745)
        (63.74, HOLD),  # under 0.87: back to held, no alert
        (65.94, HOLD),  # under 0.90: held stays held
        (73.27, AT_SELL),  # sell point hit: alert
        (71.08, AT_SELL),  # inside the band (0.97 x 73.27 = 71.072)
        (71.07, NEAR_T),  # back to near target: logged, no alert
        (69.60, NEAR_T),
    ]
    for n, (price, want) in enumerate(path, 1):
        assert apply(session, c, s, price, b.sessions(day, n)).stage == want, n
    assert [(e.from_stage, e.to_stage, e.cause) for e in b.stage_events(session, s.company)] == [
        ("", HELD, "first_buy"),
        (HELD, NEAR_TARGET, "price"),
        (NEAR_TARGET, HELD, "price"),
        (HELD, SELL_SIGNAL, "sell_point"),
        (SELL_SIGNAL, NEAR_TARGET, "price"),
    ]
    assert kinds(session) == ["near_target", "sell_point"]


def test_stored_a_stop_signal_blocks_adds_and_a_higher_close_does_not_clear_it(
    session: Session, tmp_path: Path
) -> None:
    c = b.ctx(tmp_path)
    s = b.held(session, c)
    done = apply(session, c, s, 16.55, b.sessions(b.FRIDAY, 1))
    assert done.stage == AT_STOP and [a.kind for a in done.alerts] == ["stop"]
    assert done.alerts[0].essential and done.alerts[0].priority == 0
    for n, price in enumerate((20.0, 31.0, 80.0), 2):
        assert apply(session, c, s, price, b.sessions(b.FRIDAY, n)).stage == AT_STOP
    assert kinds(session) == ["stop"]
    view = book.sleeve(session, c)
    (holding,) = view.holdings
    from homehub_trading.contrarian import planner

    number, decision = planner.gate(session, c, holding, view)
    assert number == 2 and decision is not None and not decision.allowed
    assert "due to be sold" in decision.reason


def test_stored_a_thesis_break_signal_from_the_snapshot(session: Session, tmp_path: Path) -> None:
    c = b.ctx(tmp_path)
    s = b.held(session, c)
    stages.set_extras(s.snapshot, thesis_break="free cash flow negative two filings in a row")
    done = apply(session, c, s, 28.0, b.sessions(b.FRIDAY, 1))
    assert done.stage == BROKEN
    (alert,) = done.alerts
    assert alert.text == (
        "🔴 THESIS BREAK NWTL · free cash flow negative two filings in a row · sell"
    )
    assert apply(session, c, s, 60.0, b.sessions(b.FRIDAY, 2)).stage == BROKEN
    assert apply(session, c, s, 16.0, b.sessions(b.FRIDAY, 3)).stage == AT_STOP


def test_stored_the_last_share_sold_closes_and_watches(session: Session, tmp_path: Path) -> None:
    c = b.ctx(tmp_path)
    s = b.held(session, c)
    b.sell(session, c, s.company, price=40.0, quantity=b.TRANCHE, lesson="Sold early, on purpose.")
    events = b.stage_events(session, s.company)
    assert [(e.from_stage, e.to_stage, e.cause) for e in events][1:] == [
        (HELD, CLOSED, "sold"),
        (CLOSED, WATCHING, "closed"),
        (WATCHING, BUY_ZONE, "price"),  # 30.10 is under the buy price: watched in its zone
    ]
    assert events[1].position_id is not None  # the closed event names its position
    assert s.company.tracking == "owner"
    assert stages.current(s.snapshot) == ZONE


def test_stored_a_price_inside_a_band_writes_no_event_and_no_alert(
    session: Session, tmp_path: Path
) -> None:
    c = b.ctx(tmp_path)
    s = b.held(session, c)
    sell = s.snapshot.sell_point or 0
    apply(session, c, s, round(0.91 * sell, 2), b.sessions(b.FRIDAY, 1))
    before = (len(b.stage_events(session, s.company)), len(b.alerts(session)))
    for n, share in enumerate((0.88, 0.899, 0.871, 0.95, 0.999), 2):
        assert not apply(session, c, s, round(share * sell, 2), b.sessions(b.FRIDAY, n)).changed
    assert (len(b.stage_events(session, s.company)), len(b.alerts(session))) == before


@pytest.mark.parametrize(
    "prices", [[40.0, 31.0, 33.0, 34.0, 31.0], [30.0, 16.0, 40.0], [66.0, 74.0, 70.0, 60.0]]
)
def test_stored_replaying_every_session_adds_nothing(
    session: Session, tmp_path: Path, prices: list[float]
) -> None:
    """Property 8, stored: each session applied twice writes its events once."""
    c = b.ctx(tmp_path)
    s = b.held(session, c) if prices[0] != 40.0 else b.scene(session, tracking="owner")
    for n, price in enumerate(prices, 1):
        day = b.sessions(b.FRIDAY, n)
        apply(session, c, s, price, day)
        rows = (b.count(session, StageEvent), b.count(session, Alert))
        assert not apply(session, c, s, price, day).changed
        assert (b.count(session, StageEvent), b.count(session, Alert)) == rows


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    held=st.booleans(),
    prices=st.lists(
        st.floats(10.0, 120.0, allow_nan=False).map(lambda x: round(x, 2)),
        min_size=1,
        max_size=8,
    ),
)
def test_property_8_stored_replaying_any_session_adds_no_event_and_no_alert(
    factory: sessionmaker[Session], tmp_path: Path, held: bool, prices: list[float]
) -> None:
    """Property 8 on the database, for any price path of a held or a watched company: each
    session applied a second time writes no stage event and no alert."""
    c = b.ctx(tmp_path)
    with factory() as db:
        try:
            s = b.held(db, c) if held else b.scene(db, tracking="owner")
            for n, price in enumerate(prices, 1):
                day = b.sessions(b.FRIDAY, n)
                apply(db, c, s, price, day)
                rows = (b.count(db, StageEvent), b.count(db, Alert))
                assert not apply(db, c, s, price, day).changed
                assert (b.count(db, StageEvent), b.count(db, Alert)) == rows
        finally:
            db.rollback()


# ------------------------------------------------------------------ untracking a name


def test_a_system_tracked_name_out_of_every_tier_for_4_weeks_is_let_go_an_owners_never(
    session: Session, tmp_path: Path
) -> None:
    c = b.ctx(tmp_path)
    system = b.scene(session, "SYST", cik=11, tier=None, tracking="system", stage=BUY_ZONE)
    owner = b.scene(session, "OWNR", cik=12, tier=None, tracking="owner", stage=WATCHING)
    since = (c.today - timedelta(days=27)).isoformat()
    for s in (system, owner):
        stages.set_extras(s.snapshot, tierless_since=since)
    notes = follow.Notes()
    follow.untrack_stale(session, c, notes)
    assert system.company.tracking == "system"  # 27 days: not yet
    follow.untrack_stale(session, b.later(c, days=1), notes)
    assert system.company.tracking == "none" and owner.company.tracking == "owner"
    assert notes.counts == {"untracked": 1, "stage_changes": 1}
    assert b.stages_of(session, system.company) == [("", "", "unwatch")]


def test_a_held_system_tracked_name_is_never_let_go(session: Session, tmp_path: Path) -> None:
    c = b.ctx(tmp_path)
    s = b.held(session, c, tracking="system")
    s.company.tracking = "system"  # the buy made it the owner's: put it back to test the rule
    stages.set_extras(s.snapshot, tierless_since=(c.today - timedelta(days=60)).isoformat())
    follow.untrack_stale(session, c, follow.Notes())
    assert s.company.tracking == "system"


def test_tierless_since_is_kept_while_the_name_stays_out() -> None:
    assert follow.tierless_since(None, None, b.FRIDAY) == b.FRIDAY.isoformat()
    assert follow.tierless_since(None, "gem", b.FRIDAY) is None
