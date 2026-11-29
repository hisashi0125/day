"""Judges: the only model-facing part. A Judge maps snapshot text to a raw
dict; the policy validates it with ``Decision.parse``. Swap in any provider
(Claude, a third-party fast model, ...) by implementing ``Judge``."""

from __future__ import annotations

from typing import Any, Protocol

from .state import Snapshot


class Judge(Protocol):
    name: str

    def judge(self, snapshot_text: str, snapshot: Snapshot) -> Any: ...


class RuleJudge:
    """Transparent baseline. Any model judge must beat this out-of-sample,
    net of costs, before it is allowed to replace it."""

    name = "rule-baseline-v1"

    def __init__(self, crisis_rv: float = 1.5, trend_ret: float = 0.01, toxic_spread_bps: float = 15.0):
        self.crisis_rv = crisis_rv
        self.trend_ret = trend_ret
        self.toxic_spread_bps = toxic_spread_bps

    def judge(self, snapshot_text: str, s: Snapshot) -> dict:
        if s.rv_ann >= self.crisis_rv:
            regime = "crisis"
        elif abs(s.ret_window) >= self.trend_ret:
            regime = "trending"
        elif s.rv_ann >= 0.8:
            regime = "high_vol"
        else:
            regime = "mean_reverting"

        direction, quality, prob = "neutral", 0, 0.5
        if regime == "trending":
            agree = (s.ret_window > 0 and s.imbalance > 0.2) or (s.ret_window < 0 and s.imbalance < -0.2)
            direction = "long" if s.ret_window > 0 else "short"
            quality = 2 if agree else 1
            # Deliberately uncalibrated placeholder; the nightly review measures it.
            prob = 0.82 if agree else 0.6
        return {
            "regime": regime, "direction": direction, "direction_prob": prob,
            "toxic_flow": s.spread_bps > self.toxic_spread_bps,
            "setup_quality": quality, "risk_state": "safe",
        }


class ScriptedJudge:
    """Test helper: returns pre-set outputs in order."""

    name = "scripted"

    def __init__(self, outputs: list[Any]):
        self._outputs = list(outputs)

    def judge(self, snapshot_text: str, s: Snapshot) -> Any:
        out = self._outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out
