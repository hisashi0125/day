"""Paper-trading-only crypto agent core.

Design rule: the model (any Judge) only *judges*. Every threshold, size,
limit and side effect lives in deterministic code in this package.
"""

PAPER_ONLY = True  # There is intentionally no live-exchange adapter in this package.
