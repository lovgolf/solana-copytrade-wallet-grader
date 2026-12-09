"""Synthetic demo wallets. Every number here is made up by a seeded random generator.

They exist to show what the grader does on four very different shapes of wallet. They are
NOT real wallets and say nothing about any real person or token.
"""

import math
import random
from typing import Dict, List, Tuple

from .model import Dataset, Trade

BASE_TS = 1_765_000_000
PROFILES = ("sniper", "patient", "onehit", "small")

BLURB = {
    "sniper": "buys in the first seconds of a launch and sells within about two minutes",
    "patient": "holds for hours, with a small real edge built into the made-up price paths",
    "onehit": "loses a little on most trades and hit one 12x trade",
    "small": "looks perfect, but only 8 trades",
}


def _pump_path(rng, t0, win):
    peak = rng.uniform(1.4, 2.6) if win else rng.uniform(1.0, 1.1)
    t_peak = rng.uniform(80, 150)
    tau = 200.0
    pts = []
    for k in range(0, 241):
        t = k * 5.0
        if t <= t_peak:
            u = t / t_peak
            base = peak ** (1 - (1 - u) ** 3)
        else:
            base = 0.35 + (peak - 0.35) * math.exp(-(t - t_peak) / tau)
        pts.append((t0 + t, 1e-6 * base * math.exp(rng.gauss(0, 0.02))))
    return pts, t_peak


def _walk(rng, t0, hold, mu, sigma, step=300.0, jump_at=None, jump=1.0):
    pts, p, t = [], 1e-6, -step
    end = hold + 900
    while t <= end:
        pts.append((t0 + t, p))
        p *= math.exp(rng.gauss(mu, sigma))
        if jump_at is not None and t < jump_at <= t + step:
            p *= jump
        t += step
    return pts


def _px(pts, ts):
    prev = pts[0]
    for q in pts:
        if q[0] >= ts:
            if q[0] == prev[0]:
                return q[1]
            return prev[1] + (q[1] - prev[1]) * (ts - prev[0]) / (q[0] - prev[0])
        prev = q
    return pts[-1][1]


def _make(profile: str, seed: int) -> Dataset:
    rng = random.Random(seed)
    trades: List[Trade] = []
    market: Dict[str, list] = {}
    n = {"sniper": 60, "patient": 45, "onehit": 40, "small": 8}[profile]
    fee = 0.004 if profile == "sniper" else 0.0008
    for i in range(n):
        mint = f"DEMO{profile.upper()}{i:03d}"
        size = rng.uniform(0.5, 2.0)
        if profile == "sniper":
            t0 = BASE_TS + i * 5400
            pts, t_peak = _pump_path(rng, t0, rng.random() < 0.62)
            buy_t, sell_t = t0 + 2, t0 + max(20.0, t_peak * 0.9)
            if pts[-1][1] > 0 and _px(pts, sell_t) < _px(pts, buy_t):
                sell_t = t0 + 240
            legs = [(buy_t, "buy", 1.0), (sell_t, "sell", 1.0)]
        else:
            t0 = BASE_TS + i * 172800
            hold = rng.uniform(4, 30) * 3600
            mu = {"patient": 0.0009, "onehit": -0.0003, "small": 0.0012}[profile]
            jump_at = jump = None
            if profile == "onehit" and i == 17:
                jump_at, jump = hold * 0.4, 12.0
            pts = _walk(rng, t0, hold, mu, 0.012, jump_at=jump_at, jump=jump or 1.0)
            legs = [(t0, "buy", 1.0), (t0 + hold * 0.5, "sell", 0.5), (t0 + hold, "sell", 1.0)]
            if profile == "onehit" and i == 17:
                legs = [(t0, "buy", 1.0), (t0 + hold, "sell", 1.0)]
        market[mint] = [(ts, p) for ts, p in pts]
        held, qty = 0.0, 0.0
        for ts, side, frac in legs:
            price = _px(pts, ts) * math.exp(rng.gauss(0, 0.004))
            if side == "buy":
                price *= 1.01
                qty = size / price
                held = qty
                trades.append(Trade(ts, mint, "buy", size, qty, fee, f"{mint}-b"))
            else:
                q = held * frac if frac < 1.0 else held
                price *= 0.99
                trades.append(Trade(ts, mint, "sell", q * price, q, fee, f"{mint}-s{int(ts)}"))
                held -= q
    trades.sort(key=lambda t: t.ts)
    return Dataset(wallet=f"DEMO-{profile} (synthetic, not a real wallet)", trades=trades, market=market,
                   tx_seen=len(trades), source="synthetic demo data, no network used",
                   notes=[f"Demo wallet: {BLURB[profile]}. All numbers are made up."])


def demo_dataset(profile: str, seed: int = 7) -> Dataset:
    if profile not in PROFILES:
        raise ValueError(f"demo profile must be one of {', '.join(PROFILES)}")
    return _make(profile, seed)
