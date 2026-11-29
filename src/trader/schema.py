"""Typed decision schema a Judge must return. Anything malformed is rejected
and treated as HOLD by the caller, never "best-effort parsed"."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

REGIMES = ("trending", "mean_reverting", "high_vol", "crisis")
DIRECTIONS = ("long", "short", "neutral")
RISK_STATES = ("safe", "near_limit", "reduce")

SCHEMA_VERSION = "1"

# JSON-Schema form, for any LLM provider that supports structured output.
JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["regime", "direction", "direction_prob", "toxic_flow",
                 "setup_quality", "risk_state"],
    "properties": {
        "regime": {"enum": list(REGIMES)},
        "direction": {"enum": list(DIRECTIONS)},
        "direction_prob": {"type": "number", "minimum": 0, "maximum": 1,
                           "description": "Probability the chosen direction is right over the holding horizon."},
        "toxic_flow": {"type": "boolean"},
        "setup_quality": {"type": "integer", "minimum": 0, "maximum": 3},
        "risk_state": {"enum": list(RISK_STATES),
                       "description": "Advisory only. Code computes its own risk state and takes the stricter."},
    },
}


class SchemaError(ValueError):
    pass


@dataclass(frozen=True)
class Decision:
    regime: str
    direction: str
    direction_prob: float
    toxic_flow: bool
    setup_quality: int
    risk_state: str

    @classmethod
    def parse(cls, d: Any) -> "Decision":
        if not isinstance(d, dict):
            raise SchemaError("decision must be an object")
        extra = set(d) - set(JSON_SCHEMA["properties"])
        if extra:
            raise SchemaError(f"unexpected fields {sorted(extra)}")
        try:
            regime, direction, prob = d["regime"], d["direction"], d["direction_prob"]
            toxic, quality, risk = d["toxic_flow"], d["setup_quality"], d["risk_state"]
        except KeyError as e:
            raise SchemaError(f"missing field {e}") from None
        if regime not in REGIMES:
            raise SchemaError(f"bad regime {regime!r}")
        if direction not in DIRECTIONS:
            raise SchemaError(f"bad direction {direction!r}")
        if isinstance(prob, bool) or not isinstance(prob, (int, float)) or not 0.0 <= prob <= 1.0:
            raise SchemaError(f"bad direction_prob {prob!r}")
        if not isinstance(toxic, bool):
            raise SchemaError("toxic_flow must be bool")
        if isinstance(quality, bool) or not isinstance(quality, int) or not 0 <= quality <= 3:
            raise SchemaError(f"bad setup_quality {quality!r}")
        if risk not in RISK_STATES:
            raise SchemaError(f"bad risk_state {risk!r}")
        return cls(regime, direction, float(prob), toxic, quality, risk)
