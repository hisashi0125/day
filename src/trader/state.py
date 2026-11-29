"""Deterministic state engine.

Turns order-book updates into one compact numeric snapshot. All features are
computed in code from inputs whose timestamp is <= the snapshot's ``as_of``.
Out-of-order input is rejected, so no field can contain future information.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field


class CausalityError(ValueError):
    """Raised when an input would break strict causal ordering."""


@dataclass(frozen=True)
class BookUpdate:
    ts_ms: int  # exchange event time, epoch milliseconds
    bids: tuple[tuple[float, float], ...]  # (price, size), best first
    asks: tuple[tuple[float, float], ...]

    def __post_init__(self) -> None:
        if not self.bids or not self.asks:
            raise ValueError("book must have at least one bid and one ask")
        if self.bids[0][0] >= self.asks[0][0]:
            raise ValueError("crossed or locked book")


@dataclass(frozen=True)
class Snapshot:
    symbol: str
    as_of_ms: int
    mid: float
    spread_bps: float
    imbalance: float  # (bid_vol - ask_vol) / (bid_vol + ask_vol) over top N levels, in [-1, 1]
    rv_ann: float  # annualised realised vol of mid log-returns over the window
    ret_window: float  # mid log-return over the window
    n_obs: int
    position: float  # signed base units
    equity: float
    drawdown: float  # from peak equity, in [0, 1]
    daily_pnl_frac: float  # today's PnL / start-of-day equity

    def to_prompt(self) -> str:
        """Compact, fixed-format text. This is the ONLY thing a Judge sees."""
        return (
            f"sym={self.symbol} t={self.as_of_ms} mid={self.mid:.6g} "
            f"spr_bps={self.spread_bps:.2f} imb={self.imbalance:+.3f} "
            f"rv_ann={self.rv_ann:.3f} ret_win={self.ret_window:+.4f} n={self.n_obs} "
            f"pos={self.position:+.6g} dd={self.drawdown:.4f} dpnl={self.daily_pnl_frac:+.4f}"
        )


@dataclass
class StateEngine:
    symbol: str
    window: int = 300  # number of book updates in the rolling window
    depth_levels: int = 10
    updates_per_year: float = 365 * 24 * 60  # default assumes 1-minute sampling
    _mids: deque = field(default_factory=deque, init=False)
    _last_ts: int | None = field(default=None, init=False)
    _last: BookUpdate | None = field(default=None, init=False)

    def on_book(self, u: BookUpdate) -> None:
        if self._last_ts is not None and u.ts_ms <= self._last_ts:
            raise CausalityError(f"non-monotonic ts {u.ts_ms} <= {self._last_ts}")
        self._last_ts = u.ts_ms
        self._last = u
        mid = (u.bids[0][0] + u.asks[0][0]) / 2
        self._mids.append(mid)
        while len(self._mids) > self.window + 1:
            self._mids.popleft()

    def snapshot(self, *, position: float, equity: float, peak_equity: float,
                 day_start_equity: float) -> Snapshot:
        if self._last is None:
            raise RuntimeError("no book data yet")
        u = self._last
        bid, ask = u.bids[0][0], u.asks[0][0]
        mid = (bid + ask) / 2
        bv = sum(s for _, s in u.bids[: self.depth_levels])
        av = sum(s for _, s in u.asks[: self.depth_levels])
        imb = (bv - av) / (bv + av) if (bv + av) > 0 else 0.0

        mids = list(self._mids)
        rets = [math.log(b / a) for a, b in zip(mids, mids[1:])]
        if len(rets) >= 2:
            m = sum(rets) / len(rets)
            var = sum((r - m) ** 2 for r in rets) / (len(rets) - 1)
            rv = math.sqrt(var * self.updates_per_year)
        else:
            rv = 0.0
        ret_win = math.log(mids[-1] / mids[0]) if len(mids) >= 2 else 0.0

        dd = max(0.0, 1.0 - equity / peak_equity) if peak_equity > 0 else 0.0
        dpnl = (equity - day_start_equity) / day_start_equity if day_start_equity > 0 else 0.0
        return Snapshot(
            symbol=self.symbol, as_of_ms=u.ts_ms, mid=mid,
            spread_bps=(ask - bid) / mid * 1e4, imbalance=imb, rv_ann=rv,
            ret_window=ret_win, n_obs=len(rets), position=position,
            equity=equity, drawdown=dd, daily_pnl_frac=dpnl,
        )
