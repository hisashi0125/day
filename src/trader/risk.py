"""Hard deterministic risk layer. No model output can change these limits or
bypass ``RiskManager.check``. Once tripped, the kill switch stays tripped until
a human calls ``reset`` with an explicit reason."""

from __future__ import annotations

from dataclasses import dataclass, field

from .state import Snapshot


@dataclass(frozen=True)
class RiskLimits:
    max_drawdown: float = 0.15  # trips the kill switch
    max_daily_loss: float = 0.03  # blocks new risk for the rest of the UTC day
    max_position_notional_frac: float = 0.25  # |position * mid| / equity
    max_spread_bps: float = 25.0  # refuse to trade into a wide book
    near_limit_frac: float = 0.7  # fraction of a limit at which state becomes near_limit


@dataclass
class KillSwitch:
    tripped: bool = False
    reason: str = ""
    log: list[str] = field(default_factory=list)

    def trip(self, reason: str) -> None:
        if not self.tripped:
            self.tripped = True
            self.reason = reason
            self.log.append(f"TRIP: {reason}")

    def reset(self, operator_reason: str) -> None:
        if not operator_reason.strip():
            raise ValueError("reset requires a human-written reason")
        self.log.append(f"RESET: {operator_reason}")
        self.tripped = False
        self.reason = ""


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str
    reduce_only: bool = False


@dataclass
class RiskManager:
    limits: RiskLimits = field(default_factory=RiskLimits)
    kill: KillSwitch = field(default_factory=KillSwitch)

    def risk_state(self, s: Snapshot) -> str:
        L = self.limits
        if self.kill.tripped or s.drawdown >= L.max_drawdown or -s.daily_pnl_frac >= L.max_daily_loss:
            return "reduce"
        pos_frac = abs(s.position * s.mid) / s.equity if s.equity > 0 else 1.0
        if (s.drawdown >= L.near_limit_frac * L.max_drawdown
                or -s.daily_pnl_frac >= L.near_limit_frac * L.max_daily_loss
                or pos_frac >= L.near_limit_frac * L.max_position_notional_frac):
            return "near_limit"
        return "safe"

    def check(self, s: Snapshot, target_position: float) -> Verdict:
        """Called before EVERY order. ``target_position`` is the signed position after the order."""
        L = self.limits
        if s.drawdown >= L.max_drawdown:
            self.kill.trip(f"drawdown {s.drawdown:.4f} >= {L.max_drawdown}")
        reducing = abs(target_position) < abs(s.position) and (
            target_position == 0 or (target_position > 0) == (s.position > 0))
        if self.kill.tripped:
            return Verdict(reducing, f"kill switch: {self.kill.reason}", reduce_only=True)
        if s.equity <= 0:
            self.kill.trip("non-positive equity")
            return Verdict(reducing, "non-positive equity", reduce_only=True)
        if -s.daily_pnl_frac >= L.max_daily_loss:
            return Verdict(reducing, "daily loss limit", reduce_only=True)
        if reducing:
            return Verdict(True, "reduce ok")
        if s.spread_bps > L.max_spread_bps:
            return Verdict(False, f"spread {s.spread_bps:.1f}bps > {L.max_spread_bps}")
        notional_frac = abs(target_position * s.mid) / s.equity
        if notional_frac > L.max_position_notional_frac + 1e-12:
            return Verdict(False, f"position {notional_frac:.3f} > {L.max_position_notional_frac}")
        return Verdict(True, "ok")
