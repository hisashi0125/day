"""Policy: validate the judge, gate in code, size with capped fractional Kelly."""

from __future__ import annotations

from dataclasses import dataclass

from .judge import Judge
from .risk import RiskManager
from .schema import Decision, SchemaError
from .state import Snapshot

_STRICTNESS = {"safe": 0, "near_limit": 1, "reduce": 2}


@dataclass(frozen=True)
class PolicyConfig:
    min_setup_quality: int = 2
    min_prob_to_trade: float = 0.80  # strictly greater-than
    escalate_below_prob: float = 0.60
    kelly_fraction: float = 0.25  # quarter Kelly is the cap, not the default target
    payoff_ratio: float = 1.0  # expected win/loss ratio of the strategy (measure it; do not guess)
    round_trip_cost_frac: float = 0.0015  # fees + slippage, as fraction of notional
    stop_frac: float = 0.01  # loss per trade if wrong, as fraction of price


@dataclass(frozen=True)
class Action:
    target_position: float
    reason: str
    escalate: bool = False
    decision: Decision | None = None


def kelly_fraction(p: float, b: float) -> float:
    """Full-Kelly bet fraction for win prob p and win/loss ratio b; 0 if no edge."""
    if b <= 0:
        return 0.0
    return max(0.0, p - (1 - p) / b)


def decide(judge: Judge, s: Snapshot, risk: RiskManager, cfg: PolicyConfig = PolicyConfig()) -> Action:
    hold = s.position  # default: do nothing
    try:
        d = Decision.parse(judge.judge(s.to_prompt(), s))
    except SchemaError as e:
        return Action(hold, f"schema reject: {e}", escalate=True)
    except Exception as e:  # judge timeout / transport error -> no new risk
        return Action(hold, f"judge error: {type(e).__name__}", escalate=True)

    escalate = d.direction_prob < cfg.escalate_below_prob or d.regime == "crisis"

    # Code computes its own risk state; the model's value can only make things stricter.
    code_state = risk.risk_state(s)
    state = max(code_state, d.risk_state, key=_STRICTNESS.__getitem__)

    if state == "reduce" or d.regime == "crisis":
        return Action(0.0 if s.position else hold, f"flatten: risk_state={state} regime={d.regime}",
                      escalate=escalate, decision=d)
    if escalate:
        return Action(hold, "escalated: low confidence", escalate=True, decision=d)
    if (d.direction == "neutral" or d.toxic_flow or state != "safe"
            or d.setup_quality < cfg.min_setup_quality or not d.direction_prob > cfg.min_prob_to_trade):
        return Action(hold, f"gate closed (q={d.setup_quality} p={d.direction_prob:.2f} "
                            f"state={state} toxic={d.toxic_flow})", decision=d)

    # Trade model: win +b*R, lose -R (R = stop distance), each side also pays cost c.
    R, c = cfg.stop_frac, cfg.round_trip_cost_frac
    b_net = (cfg.payoff_ratio * R - c) / (R + c)
    risk_frac = cfg.kelly_fraction * kelly_fraction(d.direction_prob, b_net)  # equity at risk
    notional_frac = min(risk_frac / R, risk.limits.max_position_notional_frac)
    if notional_frac <= 0:
        return Action(hold, "no edge after costs", decision=d)
    f = notional_frac
    qty = f * s.equity / s.mid
    target = qty if d.direction == "long" else -qty
    return Action(target, f"enter {d.direction} f={f:.4f}", decision=d)
