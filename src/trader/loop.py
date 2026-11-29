"""Live (paper) loop: book update -> snapshot -> judge -> gate -> risk -> paper fill."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .judge import Judge
from .paper import PaperBroker
from .policy import PolicyConfig, decide
from .risk import RiskManager
from .state import BookUpdate, StateEngine

DAY_MS = 86_400_000


@dataclass
class Session:
    engine: StateEngine
    judge: Judge
    broker: PaperBroker
    risk: RiskManager = field(default_factory=RiskManager)
    cfg: PolicyConfig = field(default_factory=PolicyConfig)
    decide_every: int = 1  # call the judge every N book updates (e.g. once per candle)
    warmup: int = 30
    records: list[dict] = field(default_factory=list)
    escalations: list[dict] = field(default_factory=list)
    _peak: float = field(default=0.0, init=False)
    _day: int | None = field(default=None, init=False)
    _day_start: float = field(default=0.0, init=False)
    _n: int = field(default=0, init=False)

    def step(self, u: BookUpdate) -> None:
        self.engine.on_book(u)
        self._n += 1
        mid = (u.bids[0][0] + u.asks[0][0]) / 2
        eq = self.broker.equity(mid)
        self._peak = max(self._peak, eq)
        day = u.ts_ms // DAY_MS
        if day != self._day:
            self._day, self._day_start = day, eq
        if self._n < self.warmup or self._n % self.decide_every:
            return

        s = self.engine.snapshot(position=self.broker.position, equity=eq,
                                 peak_equity=self._peak, day_start_equity=self._day_start)
        act = decide(self.judge, s, self.risk, self.cfg)
        rec = {"ts_ms": s.as_of_ms, "mid": s.mid, "equity": s.equity, "judge": self.judge.name,
               "decision": act.decision.__dict__ if act.decision else None,
               "reason": act.reason, "target": act.target_position, "filled": False}
        if act.escalate:
            self.escalations.append({"ts_ms": s.as_of_ms, "snapshot": s.to_prompt(), "reason": act.reason})

        if abs(act.target_position - s.position) > 1e-12:
            v = self.risk.check(s, act.target_position)  # before EVERY order
            rec["risk"] = v.reason
            if v.ok:
                rec["fill"] = self.broker.execute(u, act.target_position)
                rec["filled"] = True
        self.records.append(rec)

    def run(self, updates: Iterable[BookUpdate]) -> "Session":
        for u in updates:
            self.step(u)
        return self
