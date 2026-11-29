"""Paper broker: fills at the touch plus slippage, pays taker fees. No network."""

from __future__ import annotations

from dataclasses import dataclass, field

from .state import BookUpdate


@dataclass
class PaperBroker:
    cash: float
    fee_bps: float = 5.0  # taker fee, one side
    slippage_bps: float = 2.0  # beyond the touch, one side
    position: float = 0.0
    fills: list[dict] = field(default_factory=list)

    def equity(self, mid: float) -> float:
        return self.cash + self.position * mid

    def execute(self, book: BookUpdate, target: float) -> dict | None:
        qty = target - self.position
        if abs(qty) < 1e-12:
            return None
        if qty > 0:
            px = book.asks[0][0] * (1 + self.slippage_bps / 1e4)
        else:
            px = book.bids[0][0] * (1 - self.slippage_bps / 1e4)
        fee = abs(qty) * px * self.fee_bps / 1e4
        self.cash -= qty * px + fee
        self.position = target
        fill = {"ts_ms": book.ts_ms, "qty": qty, "px": px, "fee": fee}
        self.fills.append(fill)
        return fill
