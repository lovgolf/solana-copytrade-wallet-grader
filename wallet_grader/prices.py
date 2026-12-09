"""Optional market prices from GeckoTerminal's free public API (no key).

Used only with --market-prices. For each token we take its most liquid SOL pool and
download 1-minute candles around the wallet's trades. If a token has no usable pool
(dead pool, not SOL-quoted, rate-limited) it is skipped, and the grader falls back to
the wallet's own trade prices for that token.
"""

import json
import sys
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional

from .model import Trade

API = "https://api.geckoterminal.com/api/v2/networks/solana"


class Gecko:
    def __init__(self, pause: float = 2.3, opener: Optional[Callable] = None):
        self.pause = pause          # the free tier allows about 30 calls a minute
        self._open = opener or urllib.request.urlopen

    def get(self, path: str, base: str = API):
        wait = 3.0
        for attempt in range(4):
            req = urllib.request.Request(base + path, headers={
                "accept": "application/json", "user-agent": "solana-copytrade-wallet-grader/0.1"})
            try:
                with self._open(req, timeout=30) as r:
                    out = json.loads(r.read().decode())
                time.sleep(self.pause)
                return out
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 3:
                    time.sleep(wait); wait *= 2
                    continue
                return None
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                return None
        return None

    def sol_pool(self, mint: str) -> Optional[str]:
        out = self.get(f"/tokens/{mint}/pools?page=1")
        for p in (out or {}).get("data", []):
            name = (p.get("attributes") or {}).get("name", "")
            if name.replace(" ", "").endswith("/SOL"):
                return p["attributes"]["address"]
        return None

    def candles(self, pool: str, start: float, end: float, max_pages: int = 3) -> List[tuple]:
        pts: Dict[int, float] = {}
        before = int(end)
        for _ in range(max_pages):
            out = self.get(f"/pools/{pool}/ohlcv/minute?aggregate=1&limit=1000&currency=token&before_timestamp={before}")
            rows = (((out or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
            if not rows:
                break
            for ts, o, h, l, c, v in rows:
                pts[int(ts)] = float(c)
            oldest = min(int(r[0]) for r in rows)
            if oldest <= start:
                break
            before = oldest
        return sorted((ts, p) for ts, p in pts.items() if start - 120 <= ts <= end + 120)


def fetch_market(trades: List[Trade], max_mints: int = 25, pad: float = 900.0, gecko: Optional[Gecko] = None,
                 log=None) -> Dict[str, list]:
    gecko = gecko or Gecko()
    log = log or (lambda m: print(m, file=sys.stderr))
    span: Dict[str, List[float]] = {}
    for t in trades:
        s = span.setdefault(t.mint, [t.ts, t.ts])
        s[0], s[1] = min(s[0], t.ts), max(s[1], t.ts)
    mints = sorted(span, key=lambda m: -span[m][1])[:max_mints]
    out: Dict[str, list] = {}
    for n, m in enumerate(mints, 1):
        pool = gecko.sol_pool(m)
        if not pool:
            continue
        pts = gecko.candles(pool, span[m][0] - 60, span[m][1] + pad)
        if len(pts) >= 2:
            out[m] = pts
        log(f"  market prices {n}/{len(mints)}: {len(pts)} candles for {m[:6]}…")
    return out


def sol_usd_now(gecko: Optional[Gecko] = None) -> Optional[float]:
    """Today's SOL price in USD (one call). Used to convert USDC/USDT-quoted swaps to SOL."""
    out = (gecko or Gecko()).get("/token_price/So11111111111111111111111111111111111111112", base="https://api.geckoterminal.com/api/v2/simple/networks/solana")
    try:
        return float(out["data"]["attributes"]["token_prices"]["So11111111111111111111111111111111111111112"])
    except (TypeError, KeyError, ValueError):
        return None
