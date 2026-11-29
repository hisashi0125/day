import math
import random

import pytest

from trader.judge import RuleJudge, ScriptedJudge
from trader.loop import Session
from trader.paper import PaperBroker
from trader.policy import PolicyConfig, decide, kelly_fraction
from trader.review import brier, review
from trader.risk import RiskLimits, RiskManager
from trader.schema import Decision, SchemaError
from trader.state import BookUpdate, CausalityError, Snapshot, StateEngine


def book(ts, mid, spread=1.0, bid_sz=1.0, ask_sz=1.0):
    return BookUpdate(ts, ((mid - spread / 2, bid_sz),), ((mid + spread / 2, ask_sz),))


def snap(**kw):
    base = dict(symbol="BTC-USD", as_of_ms=1, mid=60000.0, spread_bps=1.0, imbalance=0.0,
                rv_ann=0.5, ret_window=0.0, n_obs=100, position=0.0, equity=10000.0,
                drawdown=0.0, daily_pnl_frac=0.0)
    base.update(kw)
    return Snapshot(**base)


GOOD = {"regime": "trending", "direction": "long", "direction_prob": 0.85,
        "toxic_flow": False, "setup_quality": 2, "risk_state": "safe"}


# --- state engine ---------------------------------------------------------

def test_rejects_out_of_order_and_duplicate_timestamps():
    e = StateEngine("BTC-USD")
    e.on_book(book(2, 100))
    with pytest.raises(CausalityError):
        e.on_book(book(2, 100))
    with pytest.raises(CausalityError):
        e.on_book(book(1, 100))


def test_snapshot_only_uses_past_data():
    e = StateEngine("X", window=5)
    for t, m in enumerate([100, 101, 102], start=1):
        e.on_book(book(t, m))
    s = e.snapshot(position=0, equity=1, peak_equity=1, day_start_equity=1)
    assert s.as_of_ms == 3 and s.mid == 102
    assert s.ret_window == pytest.approx(math.log(102 / 100))


def test_snapshot_features_and_prompt_budget():
    e = StateEngine("BTC-USD")
    e.on_book(BookUpdate(1, ((99.0, 3.0),), ((101.0, 1.0),)))
    s = e.snapshot(position=0.5, equity=900, peak_equity=1000, day_start_equity=950)
    assert s.spread_bps == pytest.approx(200.0)
    assert s.imbalance == pytest.approx(0.5)
    assert s.drawdown == pytest.approx(0.1)
    assert len(s.to_prompt()) < 400 * 3  # well under 400 tokens


def test_crossed_book_rejected():
    with pytest.raises(ValueError):
        BookUpdate(1, ((101.0, 1.0),), ((100.0, 1.0),))


# --- schema ---------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    {**GOOD, "direction_prob": 1.2},
    {**GOOD, "setup_quality": True},
    {**GOOD, "regime": "moon"},
    {**GOOD, "extra": 1},
    {k: v for k, v in GOOD.items() if k != "toxic_flow"},
    "buy",
])
def test_schema_rejects_malformed(bad):
    with pytest.raises(SchemaError):
        Decision.parse(bad)


# --- risk -----------------------------------------------------------------

def test_drawdown_trips_kill_switch_and_stays_tripped():
    r = RiskManager()
    v = r.check(snap(drawdown=0.15, position=0.0), target_position=0.01)
    assert not v.ok and r.kill.tripped
    # Even after recovery, still tripped until a human resets.
    assert not r.check(snap(drawdown=0.0), 0.01).ok
    with pytest.raises(ValueError):
        r.kill.reset("  ")
    r.kill.reset("operator reviewed incident 2026-11-29")
    assert r.check(snap(), 0.01).ok


def test_kill_switch_allows_reducing_only():
    r = RiskManager()
    r.kill.trip("manual")
    assert r.check(snap(position=0.1), 0.0).ok
    assert not r.check(snap(position=0.1), 0.2).ok
    assert not r.check(snap(position=0.1), -0.1).ok  # flipping is not reducing


def test_daily_loss_and_position_limits():
    r = RiskManager(RiskLimits(max_daily_loss=0.03, max_position_notional_frac=0.25))
    assert not r.check(snap(daily_pnl_frac=-0.031), 0.01).ok
    assert not r.check(snap(), 10000 * 0.26 / 60000).ok
    assert r.check(snap(), 10000 * 0.24 / 60000).ok


# --- policy ---------------------------------------------------------------

def test_kelly():
    assert kelly_fraction(0.5, 1.0) == 0.0
    assert kelly_fraction(0.6, 1.0) == pytest.approx(0.2)
    assert kelly_fraction(0.3, 1.0) == 0.0


def test_gate_opens_only_when_all_conditions_hold():
    r = RiskManager()
    a = decide(ScriptedJudge([GOOD]), snap(), r)
    assert a.target_position > 0
    for override in ({"setup_quality": 1}, {"direction_prob": 0.80}, {"toxic_flow": True},
                     {"direction": "neutral"}, {"risk_state": "near_limit"}):
        a = decide(ScriptedJudge([{**GOOD, **override}]), snap(), r)
        assert a.target_position == 0, override


def test_model_cannot_loosen_code_risk_state():
    # Model says safe, but code sees near-limit drawdown -> no entry.
    a = decide(ScriptedJudge([GOOD]), snap(drawdown=0.12), RiskManager())
    assert a.target_position == 0


def test_size_capped_by_position_limit():
    r = RiskManager()
    a = decide(ScriptedJudge([{**GOOD, "direction_prob": 0.99}]), snap(), r)
    assert abs(a.target_position) * 60000 / 10000 <= r.limits.max_position_notional_frac + 1e-12


def test_costs_can_kill_the_edge():
    cfg = PolicyConfig(round_trip_cost_frac=0.02, stop_frac=0.01)
    a = decide(ScriptedJudge([GOOD]), snap(), RiskManager(), cfg)
    assert a.target_position == 0 and "no edge" in a.reason


def test_escalation_on_low_confidence_crisis_and_bad_output():
    r = RiskManager()
    assert decide(ScriptedJudge([{**GOOD, "direction_prob": 0.55}]), snap(), r).escalate
    a = decide(ScriptedJudge([{**GOOD, "regime": "crisis"}]), snap(position=0.05), r)
    assert a.escalate and a.target_position == 0.0
    assert decide(ScriptedJudge(["garbage"]), snap(), r).escalate
    assert decide(ScriptedJudge([TimeoutError()]), snap(position=0.05), r).target_position == 0.05


# --- loop + review --------------------------------------------------------

def _walk(n, seed=0, drift=0.0, vol=0.001):
    rng = random.Random(seed)
    m = 60000.0
    for t in range(n):
        m *= math.exp(drift + rng.gauss(0, vol))
        yield book(1_700_000_000_000 + t * 60_000, m, spread=m * 1e-4,
                   bid_sz=rng.uniform(0.5, 2), ask_sz=rng.uniform(0.5, 2))


def test_session_never_breaches_hard_limits():
    s = Session(StateEngine("BTC-USD", window=60), RuleJudge(), PaperBroker(cash=10000.0), warmup=61)
    s.run(_walk(3000, seed=1, drift=-0.0005, vol=0.004))  # hostile: falling, volatile
    for r in s.records:
        if r["filled"] and r["target"] != 0:
            assert abs(r["target"]) * r["mid"] <= 0.25 * r["equity"] + 1e-6
    if s.risk.kill.tripped:
        # after trip, no fill may increase exposure
        trip_idx = next(i for i, r in enumerate(s.records) if "kill switch" in r.get("risk", ""))
        for r in s.records[trip_idx:]:
            if r["filled"]:
                assert r["target"] == 0.0


def test_review_flags_no_skill():
    s = Session(StateEngine("BTC-USD", window=60), RuleJudge(), PaperBroker(cash=10000.0), warmup=61)
    s.run(_walk(4000, seed=2, vol=0.002))
    rep = review(s.records, s.broker.fills, s.escalations, horizon=10)
    assert rep.proposals
    if rep.brier is not None:
        assert 0 <= rep.brier <= 1


def test_brier():
    assert brier([(1.0, 1), (0.0, 0)]) == 0.0
    assert brier([(0.5, 1), (0.5, 0)]) == 0.25
