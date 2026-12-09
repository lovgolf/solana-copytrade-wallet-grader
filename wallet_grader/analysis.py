"""All the grading maths. Pure functions, no network."""

import bisect
import math
import re
from dataclasses import dataclass, field
from statistics import median
from typing import Dict, List, Optional, Sequence, Tuple

from .model import Dataset, Position, Trade


def fmt_sol(x, signed=True):
    """SOL amounts: 2 decimals normally, 4 when tiny, 6 when very tiny."""
    a = abs(x)
    d = 6 if 0 < a < 0.001 else 4 if 0 < a < 0.1 else 2
    return f"{x:+.{d}f}" if signed else f"{x:.{d}f}"

DUST = 0.01            # a position is closed when <= 1% of its peak token amount is left
MIN_SAMPLE = 30        # fewer closed positions than this: "could be luck"
DEFAULT_DELAYS = (5.0, 30.0, 60.0, 300.0)


def parse_delay(text: str) -> float:
    """'5s' -> 5, '90' -> 90, '2m' -> 120, '1h' -> 3600."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smh]?)\s*", str(text).lower())
    if not m:
        raise ValueError(f"bad delay {text!r}; use for example 5s, 30s, 2m or 1h")
    n = float(m.group(1))
    return n * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]


def fmt_delay(s: float) -> str:
    if s < 60:
        return f"{s:g}s"
    if s < 3600:
        return f"{s / 60:g}m"
    return f"{s / 3600:g}h"


# ---------------------------------------------------------------- positions

def build_positions(trades: Sequence[Trade]):
    """Average-cost accounting per token. Returns (closed, open_, unmatched_sells).

    A position is one buy-to-sold cycle in one token. Sells of tokens the trades never
    show a purchase for (airdrops, transfers in) are ignored and counted.
    """
    state: Dict[str, dict] = {}
    closed: List[Position] = []
    unmatched = 0
    for t in sorted(trades, key=lambda x: x.ts):
        if t.qty <= 0 or t.sol <= 0:
            continue
        s = state.get(t.mint)
        if t.side == "buy":
            if s is None:
                s = state[t.mint] = {"qty": 0.0, "peak": 0.0, "cost": 0.0, "proc": 0.0,
                                     "fees": 0.0, "n": 0, "open": t.ts}
            if s["qty"] <= 0:
                s.update(qty=0.0, peak=0.0, cost=0.0, proc=0.0, fees=0.0, n=0, open=t.ts)
            s["qty"] += t.qty
            s["peak"] = max(s["peak"], s["qty"])
            s["cost"] += t.sol
            s["fees"] += t.fee_sol
            s["n"] += 1
        else:
            if s is None or s["qty"] <= 0:
                unmatched += 1
                continue
            matched = min(t.qty, s["qty"])
            if t.qty > s["qty"] * 1.000001:
                unmatched += 1
            s["proc"] += t.sol * matched / t.qty
            s["qty"] -= matched
            s["fees"] += t.fee_sol
            s["n"] += 1
            if s["qty"] <= DUST * s["peak"]:
                closed.append(Position(t.mint, s["open"], t.ts, s["cost"], s["proc"], s["fees"], s["n"]))
                s["qty"] = 0.0
    open_ = [(m, s["cost"]) for m, s in state.items() if s["qty"] > 0]
    return closed, open_, unmatched


# ------------------------------------------------------------------- prices

class PriceBook:
    """Price (SOL per token) over time for each token.

    Uses market candles when we have them for a token (source "market"), otherwise the
    wallet's own trade prices joined by straight lines (source "wallet"). The second one
    is only an estimate: it cannot see a spike between the wallet's own trades.
    """

    def __init__(self, trades: Sequence[Trade], market: Optional[Dict[str, list]] = None):
        self._series: Dict[str, Tuple[List[float], List[float]]] = {}
        self.kind: Dict[str, str] = {}
        for mint, pts in (market or {}).items():
            pts = sorted(p for p in pts if p[1] > 0)
            if len(pts) >= 2:
                self._series[mint] = ([p[0] for p in pts], [p[1] for p in pts])
                self.kind[mint] = "market"
        own: Dict[str, List[Tuple[float, float]]] = {}
        for t in trades:
            if t.price > 0:
                own.setdefault(t.mint, []).append((t.ts, t.price))
        for mint, pts in own.items():
            if mint in self._series:
                continue
            pts.sort()
            self._series[mint] = ([p[0] for p in pts], [p[1] for p in pts])
            self.kind[mint] = "wallet"

    def price_at(self, mint: str, ts: float) -> float:
        xs, ys = self._series[mint]
        i = bisect.bisect_left(xs, ts)
        if i <= 0:
            return ys[0]
        if i >= len(xs):
            return ys[-1]
        x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
        if x1 == x0:
            return y1
        return y0 + (y1 - y0) * (ts - x0) / (x1 - x0)

    def move(self, mint: str, ts: float, delay: float) -> float:
        """Price at ts+delay divided by price at ts."""
        a = self.price_at(mint, ts)
        b = self.price_at(mint, ts + delay)
        return b / a if a > 0 and b > 0 else 1.0


# ------------------------------------------------------------ copy simulation

@dataclass
class CopyResult:
    delay: float
    pnl: float
    cost: float
    roi: float
    positions: int
    wins: int
    market_share: float        # share of copied trades priced from market data
    pnls: List[float] = field(default_factory=list)

    @property
    def win_rate(self) -> float:
        return self.wins / self.positions if self.positions else 0.0


def simulate_copy(trades: Sequence[Trade], book: PriceBook, delay: float, slip: float,
                  copy_fee: float, scale: float) -> CopyResult:
    """Mirror every buy and sell of the wallet `delay` seconds late, with extra slippage
    on each side and a flat network fee per transaction. Same closing rule as the wallet."""
    st: Dict[str, dict] = {}
    pnls: List[float] = []
    cost_total = 0.0
    from_market = n_priced = 0
    for t in sorted(trades, key=lambda x: x.ts):
        if t.qty <= 0 or t.sol <= 0:
            continue
        s = st.get(t.mint)
        move = book.move(t.mint, t.ts, delay) if delay > 0 else 1.0
        n_priced += 1
        from_market += 1 if book.kind.get(t.mint) == "market" else 0
        if t.side == "buy":
            if s is None or s["wq"] <= 0:
                s = st[t.mint] = {"wq": 0.0, "peak": 0.0, "cq": 0.0, "cost": 0.0, "proc": 0.0, "fees": 0.0}
            spend = t.sol * scale
            price = t.price * move * (1 + slip)
            s["wq"] += t.qty
            s["peak"] = max(s["peak"], s["wq"])
            s["cq"] += spend / price
            s["cost"] += spend
            s["fees"] += copy_fee
        else:
            if s is None or s["wq"] <= 0:
                continue
            matched = min(t.qty, s["wq"])
            frac = matched / s["wq"]
            s["wq"] -= matched
            closing = s["wq"] <= DUST * s["peak"]
            if closing:
                frac = 1.0
            sell_q = s["cq"] * frac
            price = t.price * move * (1 - slip)
            s["proc"] += sell_q * price
            s["cq"] -= sell_q
            s["fees"] += copy_fee
            if closing:
                pnls.append(s["proc"] - s["cost"] - s["fees"])
                cost_total += s["cost"]
                s["wq"] = 0.0
                s["cq"] = 0.0
    total = sum(pnls)
    return CopyResult(delay, total, cost_total, total / cost_total if cost_total else 0.0,
                      len(pnls), sum(1 for p in pnls if p > 0),
                      from_market / n_priced if n_priced else 0.0, pnls)


# -------------------------------------------------------------- statistics

def wilson(wins: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    """95% range for a win rate. Wide when n is small."""
    if n == 0:
        return (0.0, 1.0)
    p = wins / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - r) / d, (c + r) / d)


def concentration(pnls: Sequence[float]) -> dict:
    net = sum(pnls)
    wins = sorted((p for p in pnls if p > 0), reverse=True)
    gross = sum(wins)
    best = wins[0] if wins else 0.0
    top3 = sum(wins[:3])
    return {
        "best_trade": best,
        "best_share_of_gross_profit": best / gross if gross > 0 else 0.0,
        "pnl_without_best": net - best,
        "pnl_without_top3": net - top3,
        "one_trade_story": bool(net > 0 and ((net - best) <= 0 or best / gross > 0.5)),
    }


# ---------------------------------------------------------------- grading

def grade_wallet(ds: Dataset, delays: Sequence[float] = DEFAULT_DELAYS, ref_delay: float = 60.0,
                 slip_pct: float = 1.5, copy_fee_sol: float = 0.001, copy_size_sol: float = 0.5) -> dict:
    """Run every test and return one dict with the numbers and the verdict."""
    trades = sorted(ds.trades, key=lambda t: t.ts)
    closed, open_, unmatched = build_positions(trades)
    pnls = [p.pnl for p in closed]
    n = len(closed)
    wins = sum(1 for p in pnls if p > 0)
    lo, hi = wilson(wins, n)
    gross_win = sum(p for p in pnls if p > 0)
    gross_loss = -sum(p for p in pnls if p < 0)
    cost = sum(p.cost for p in closed)
    fees = sum(p.fees for p in closed)
    buys = [t for t in trades if t.side == "buy"]
    volume = sum(t.sol for t in trades)

    delays = sorted(set(float(d) for d in delays) | {float(ref_delay)})
    book = PriceBook(trades, ds.market)
    med_buy = median([t.sol for t in buys]) if buys else 0.0
    scale = (copy_size_sol / med_buy) if med_buy > 0 else 1.0
    slip = slip_pct / 100.0
    copies = [simulate_copy(trades, book, d, slip, copy_fee_sol, scale) for d in delays]
    ref = next(c for c in copies if c.delay == float(ref_delay))
    # sanity check: copying instantly, for free, must reproduce the wallet's own gross PnL
    free = simulate_copy(trades, book, 0.0, 0.0, 0.0, 1.0)
    wallet_gross = sum(p.proceeds - p.cost for p in closed)
    # cost drag: same instant copy, with the assumed slippage and fees
    instant_cost = simulate_copy(trades, book, 0.0, slip, copy_fee_sol, scale)
    free_scaled = simulate_copy(trades, book, 0.0, 0.0, 0.0, scale)
    drag = (free_scaled.pnl - instant_cost.pnl)
    drag_pct = drag / instant_cost.cost if instant_cost.cost else 0.0

    conc = concentration(pnls)
    med_hold = median([p.hold_s for p in closed]) if closed else 0.0
    market_cov = ref.market_share

    stats = {
        "wallet": ds.wallet,
        "source": ds.source,
        "notes": list(ds.notes),
        "transactions_seen": ds.tx_seen,
        "swaps_found": len(trades),
        "skipped": dict(ds.skipped),
        "closed_positions": n,
        "open_positions": len(open_),
        "open_cost_basis_sol": sum(c for _, c in open_),
        "unmatched_sells": unmatched,
        "wins": wins,
        "win_rate": wins / n if n else 0.0,
        "win_rate_95_low": lo,
        "win_rate_95_high": hi,
        "could_be_luck": n < MIN_SAMPLE,
        "net_pnl_sol": sum(pnls),
        "gross_pnl_sol": wallet_gross,
        "roi_on_cost": sum(pnls) / cost if cost else 0.0,
        "total_cost_sol": cost,
        "volume_sol": volume,
        "median_position_return": median([p.ret for p in closed]) if closed else 0.0,
        "avg_win_sol": gross_win / wins if wins else 0.0,
        "avg_loss_sol": -gross_loss / (n - wins) if n - wins else 0.0,
        "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else (float("inf") if gross_win > 0 else 0.0),
        "median_hold_s": med_hold,
        "first_trade_ts": trades[0].ts if trades else 0,
        "last_trade_ts": trades[-1].ts if trades else 0,
        "wallet_network_fees_sol": fees,
        "wallet_fee_pct_of_volume": fees / volume if volume else 0.0,
        "assumptions": {"slip_pct_per_side": slip_pct, "copy_fee_sol_per_tx": copy_fee_sol,
                        "copy_size_sol": copy_size_sol, "ref_delay_s": float(ref_delay)},
        "copy_drag_pct_of_copied_cost": drag_pct,
        "replication_check": {"wallet_gross_pnl": wallet_gross, "instant_free_copy_pnl": free.pnl},
        "price_data": "market candles" if market_cov >= 0.5 else "wallet's own trade prices (estimate)",
        "market_price_share": market_cov,
        "concentration": conc,
        "copy": [{"delay_s": c.delay, "pnl_sol": c.pnl, "roi": c.roi, "positions": c.positions,
                  "win_rate": c.win_rate} for c in copies],
        "ref_copy_roi": ref.roi,
        "ref_copy_pnl_sol": ref.pnl,
    }
    stats.update(verdict(stats))
    return stats


def verdict(s: dict) -> dict:
    """Score 0-100 and a plain-English verdict. The rules are in the README."""
    n = s["closed_positions"]
    conc = s["concentration"]
    ref_roi = s["ref_copy_roi"]
    pts = 0.0
    pts += 0 if n < 10 else 8 if n < 30 else 16 if n < 60 else 25
    pts += 0 if ref_roi <= 0 else min(35.0, 35.0 * ref_roi / 0.20)
    pf = s["profit_factor"]
    if s["net_pnl_sol"] > 0:
        pts += 15.0 if pf >= 1.5 else 8.0
    pts += 0 if conc["one_trade_story"] else 15
    fee_pct = s["copy_drag_pct_of_copied_cost"]
    pts += 10.0 if fee_pct < 0.02 else 5.0 if fee_pct < 0.05 else 0.0
    score = int(round(pts))

    reasons: List[str] = []
    if n == 0:
        label = "NOT ENOUGH DATA"
        score = 0
        reasons.append("No finished buy-then-sell positions were found, so there is nothing to grade.")
    else:
        ref = fmt_delay(s["assumptions"]["ref_delay_s"])
        if s["net_pnl_sol"] <= 0:
            score = min(score, 20)
            reasons.append(f"The wallet itself lost {fmt_sol(abs(s['net_pnl_sol']), False)} SOL over {n} closed positions. Copying a loser just copies the loss.")
        if ref_roi <= 0:
            score = min(score, 25)
            reasons.append(f"Copying {ref} late and paying realistic slippage and fees would have lost money ({ref_roi * 100:+.1f}%). Whatever edge the wallet has, a copier does not get it.")
        if conc["one_trade_story"]:
            score = min(score, 45)
            reasons.append(f"The profit leans on one trade ({fmt_sol(conc['best_trade'], False)} SOL). Without it the wallet is at {fmt_sol(conc['pnl_without_best'])} SOL. That looks like luck, not a repeatable method.")
        if n < MIN_SAMPLE:
            score = min(score, 49)
            reasons.append(f"Only {n} closed positions. Under {MIN_SAMPLE} could easily be luck: the win rate could really be anywhere from {s['win_rate_95_low'] * 100:.0f}% to {s['win_rate_95_high'] * 100:.0f}%.")
        if s["median_hold_s"] < 120 and min(d["delay_s"] for d in s["copy"]) < 60:
            reasons.append("This wallet usually sells within two minutes, and price data is only 1-minute resolution at best, so the 5s and 30s rows are rough. Treat them as direction, not exact numbers.")
        if s["market_price_share"] < 0.5:
            reasons.append("The late-entry test used only the wallet's own trade prices, so it can miss a price spike between its trades. Re-run with --market-prices if you can.")
        # after caps, the score can land below 50 even when no single test "failed"; say why
        if 0 < s["roi_on_cost"] < 0.10 and s["net_pnl_sol"] > 0:
            reasons.append(f"The wallet's own profit is thin ({s['roi_on_cost'] * 100:+.1f}% on the money it spent), so there is little for a copier to collect after costs.")
        elif s["net_pnl_sol"] > 0 and 0 < ref_roi < 0.05:
            reasons.append(f"A copier {ref} late would only have made {ref_roi * 100:+.1f}%, too thin to rely on.")
        if score >= 70 and s["net_pnl_sol"] > 0 and ref_roi > 0 and not conc["one_trade_story"] and n >= MIN_SAMPLE:
            label = "LOOKS COPYABLE (NOT A PROMISE)"
            reasons.insert(0, f"{n} closed positions, positive after costs, and still positive copying {ref} late. Past results can stop working at any time.")
        elif n < MIN_SAMPLE and s["net_pnl_sol"] > 0 and ref_roi > 0:
            label = "UNPROVEN"
        elif score >= 50:
            label = "MIXED"
        else:
            label = "NOT WORTH COPYING"
    return {"score": score, "verdict": label, "reasons": reasons}
