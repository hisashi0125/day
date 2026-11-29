"""Overnight review: label each directional call with what actually happened,
measure calibration (Brier, reliability buckets) and net PnL, and emit a
*proposal*. Nothing here changes the live config; a human approves changes."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ReviewReport:
    n_calls: int
    brier: float | None
    brier_baseline: float | None  # always predicting the base rate
    buckets: list[dict]
    n_fills: int
    fees_paid: float
    escalations: int
    proposals: list[str]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


def label_outcomes(records: list[dict], horizon: int) -> list[tuple[float, int]]:
    """(prob, hit) for each directional decision, where hit = mid moved the
    predicted way ``horizon`` decisions later. Calls without a future are dropped."""
    out = []
    for i, r in enumerate(records):
        d = r.get("decision")
        if not d or d["direction"] == "neutral" or i + horizon >= len(records):
            continue
        move = records[i + horizon]["mid"] - r["mid"]
        hit = int(move > 0) if d["direction"] == "long" else int(move < 0)
        out.append((d["direction_prob"], hit))
    return out


def brier(pairs: list[tuple[float, int]]) -> float:
    return sum((p - y) ** 2 for p, y in pairs) / len(pairs)


def review(records: list[dict], fills: list[dict], escalations: list[dict], horizon: int = 10) -> ReviewReport:
    pairs = label_outcomes(records, horizon)
    proposals: list[str] = []
    if not pairs:
        return ReviewReport(0, None, None, [], len(fills), sum(f["fee"] for f in fills),
                            len(escalations), ["insufficient directional calls; change nothing"])
    b = brier(pairs)
    base = sum(y for _, y in pairs) / len(pairs)
    b0 = brier([(base, y) for _, y in pairs])
    buckets = []
    for lo in (0.0, 0.6, 0.7, 0.8, 0.9):
        hi = lo + (0.6 if lo == 0.0 else 0.1)
        sel = [(p, y) for p, y in pairs if lo <= p < hi or (hi >= 1.0 and p == 1.0)]
        if sel:
            buckets.append({"lo": lo, "hi": min(hi, 1.0), "n": len(sel),
                            "mean_prob": sum(p for p, _ in sel) / len(sel),
                            "hit_rate": sum(y for _, y in sel) / len(sel)})
    if b >= b0:
        proposals.append(f"judge Brier {b:.4f} >= base-rate Brier {b0:.4f}: no skill; disable trading")
    for bk in buckets:
        if bk["n"] >= 30 and bk["mean_prob"] - bk["hit_rate"] > 0.10:
            proposals.append(f"overconfident in [{bk['lo']:.1f},{bk['hi']:.1f}): "
                             f"says {bk['mean_prob']:.2f}, hits {bk['hit_rate']:.2f}; recalibrate before use")
    if len(pairs) < 200:
        proposals.append(f"only {len(pairs)} labelled calls; treat all metrics as noise")
    return ReviewReport(len(pairs), b, b0, buckets, len(fills), sum(f["fee"] for f in fills),
                        len(escalations), proposals or ["no change proposed"])
