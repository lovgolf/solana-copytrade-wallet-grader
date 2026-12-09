"""Plain data types. Everything is denominated in SOL."""

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Trade:
    ts: float          # unix seconds
    mint: str          # the non-SOL token
    side: str          # "buy" or "sell" (of the token)
    sol: float         # SOL paid (buy) or received (sell), before the network fee
    qty: float         # token amount (UI units)
    fee_sol: float = 0.0   # network fee paid for this transaction
    sig: str = ""

    @property
    def price(self) -> float:
        return self.sol / self.qty if self.qty else 0.0


@dataclass
class Position:
    mint: str
    open_ts: float
    close_ts: float
    cost: float        # SOL spent buying
    proceeds: float    # SOL received selling
    fees: float        # network fees on its trades
    trades: int

    @property
    def pnl(self) -> float:
        return self.proceeds - self.cost - self.fees

    @property
    def ret(self) -> float:
        return self.pnl / self.cost if self.cost else 0.0

    @property
    def hold_s(self) -> float:
        return self.close_ts - self.open_ts


@dataclass
class Dataset:
    """What the grader needs: the wallet's swaps, and optional market price series."""
    wallet: str
    trades: List[Trade]
    market: Dict[str, List[tuple]] = field(default_factory=dict)  # mint -> [(ts, price_sol)]
    skipped: Dict[str, int] = field(default_factory=dict)         # reason -> count
    tx_seen: int = 0
    source: str = ""
    notes: List[str] = field(default_factory=list)
