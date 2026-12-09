"""Read a wallet's swaps from a Solana RPC (public data only).

Only read methods are used: getSignaturesForAddress and getTransaction.
A swap is detected from balance changes: the wallet's SOL went one way and exactly one
other token went the other way. Anything else is skipped and counted, never guessed.
"""

import json
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional, Tuple

from .model import Dataset, Trade

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
WSOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
STABLES = {USDC, USDT}
LAMPORTS = 1e9
TOKEN_ACCOUNT_RENT = 2_039_280 / LAMPORTS   # approx; Token-2022 accounts cost a little more
DUST_SOL = 0.00005


class RpcError(Exception):
    pass


class Rpc:
    def __init__(self, url: str = DEFAULT_RPC, pause: float = 0.25, retries: int = 6,
                 opener: Optional[Callable] = None):
        self.url, self.pause, self.retries = url, pause, retries
        self._open = opener or urllib.request.urlopen
        self._id = 0
        self.max_version = 0     # raised automatically if the RPC says a newer tx version exists

    def call(self, method: str, params: list):
        self._id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}).encode()
        wait = 1.0
        for attempt in range(self.retries):
            req = urllib.request.Request(self.url, data=body, headers={
                "content-type": "application/json", "user-agent": "solana-copytrade-wallet-grader/0.1"})
            try:
                with self._open(req, timeout=30) as r:
                    out = json.loads(r.read().decode())
                if "error" in out:
                    code = out["error"].get("code")
                    if code in (429, -32005) and attempt < self.retries - 1:
                        time.sleep(wait); wait *= 2
                        continue
                    raise RpcError(f"{method}: {out['error'].get('message')}")
                time.sleep(self.pause)
                return out.get("result")
            except urllib.error.HTTPError as e:
                if e.code in (429, 502, 503) and attempt < self.retries - 1:
                    time.sleep(wait); wait *= 2
                    continue
                raise RpcError(f"{method}: HTTP {e.code}")
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempt < self.retries - 1:
                    time.sleep(wait); wait *= 2
                    continue
                raise RpcError(f"{method}: {e}")
        raise RpcError(f"{method}: gave up after {self.retries} tries")

    def signatures(self, wallet: str, limit: int, before: Optional[str] = None) -> List[dict]:
        out: List[dict] = []
        while len(out) < limit:
            opts = {"limit": min(1000, limit - len(out))}
            if before:
                opts["before"] = before
            page = self.call("getSignaturesForAddress", [wallet, opts]) or []
            out.extend(page)
            if len(page) < opts["limit"]:
                break
            before = page[-1]["signature"]
        return out

    def transaction(self, sig: str) -> Optional[dict]:
        for _ in range(3):
            try:
                return self.call("getTransaction", [sig, {"encoding": "jsonParsed",
                                                          "maxSupportedTransactionVersion": self.max_version,
                                                          "commitment": "confirmed"}])
            except RpcError as e:
                m = re.search(r'"maxSupportedTransactionVersion": (\d+)', str(e))
                if not m or int(m.group(1)) <= self.max_version:
                    raise
                self.max_version = int(m.group(1))
        raise RpcError("getTransaction: transaction version not supported")


def _owner_balances(meta: dict, key: str, wallet: str) -> Dict[int, Tuple[str, float]]:
    out = {}
    for b in meta.get(key) or []:
        if b.get("owner") != wallet:
            continue
        ui = b.get("uiTokenAmount") or {}
        amt = ui.get("uiAmountString")
        try:
            val = float(amt) if amt is not None else float(ui.get("amount", 0)) / 10 ** int(ui.get("decimals", 0))
        except (TypeError, ValueError):
            val = 0.0
        out[b["accountIndex"]] = (b["mint"], val)
    return out


def parse_swap(tx: dict, wallet: str, sol_usd: Optional[float] = None) -> Tuple[Optional[Trade], str]:
    """Return (Trade, "") or (None, reason it was skipped)."""
    if not tx or not tx.get("meta"):
        return None, "no data"
    meta = tx["meta"]
    if meta.get("err"):
        return None, "failed tx"
    keys = [k["pubkey"] if isinstance(k, dict) else k for k in tx["transaction"]["message"]["accountKeys"]]
    if wallet not in keys:
        return None, "wallet not in tx"
    idx = keys.index(wallet)
    fee = meta.get("fee", 0) / LAMPORTS
    flow = (meta["postBalances"][idx] - meta["preBalances"][idx]) / LAMPORTS
    if idx == 0:
        flow += fee                      # the fee is tracked separately

    pre = _owner_balances(meta, "preTokenBalances", wallet)
    post = _owner_balances(meta, "postTokenBalances", wallet)
    delta: Dict[str, float] = {}
    for i, (m, v) in post.items():
        delta[m] = delta.get(m, 0.0) + v
    for i, (m, v) in pre.items():
        delta[m] = delta.get(m, 0.0) - v
    created = [i for i in post if i not in pre]
    closed = [i for i in pre if i not in post]
    flow += (len(created) - len(closed)) * TOKEN_ACCOUNT_RENT   # not part of the trade
    flow += delta.pop(WSOL, 0.0)
    stable = sum(delta.pop(m, 0.0) for m in list(delta) if m in STABLES)
    if sol_usd:
        flow += stable / sol_usd
    elif stable and abs(flow) < DUST_SOL:
        return None, "stablecoin trade (use --sol-usd)"

    moved = {m: d for m, d in delta.items() if abs(d) > 0}
    if not moved:
        return None, "no token change"
    if len(moved) > 1:
        return None, "more than one token moved"
    mint, d = next(iter(moved.items()))
    if abs(flow) < DUST_SOL:
        return None, "transfer, no SOL moved"
    sig = tx["transaction"]["signatures"][0]
    ts = tx.get("blockTime") or 0
    if d > 0 and flow < 0:
        return Trade(ts, mint, "buy", -flow, d, fee, sig), ""
    if d < 0 and flow > 0:
        return Trade(ts, mint, "sell", flow, -d, fee, sig), ""
    return None, "token and SOL moved the same way"


def fetch_dataset(wallet: str, rpc_url: str = DEFAULT_RPC, max_tx: int = 300, before: Optional[str] = None,
                  sol_usd: Optional[float] = None, rpc: Optional[Rpc] = None, log=None) -> Dataset:
    rpc = rpc or Rpc(rpc_url)
    log = log or (lambda m: print(m, file=sys.stderr))
    sigs = [s for s in rpc.signatures(wallet, max_tx, before) if not s.get("err")]
    log(f"found {len(sigs)} successful transactions; reading them (this can take a while on the public RPC)")
    ds = Dataset(wallet=wallet, trades=[], source=f"Solana RPC {rpc.url}")
    fails = 0
    for n, s in enumerate(sigs, 1):
        try:
            tx = rpc.transaction(s["signature"])
            fails = 0
        except RpcError as e:
            ds.skipped["rpc error"] = ds.skipped.get("rpc error", 0) + 1
            fails += 1
            if fails >= 5:
                raise RpcError(f"5 transactions in a row failed to load (last: {e}). Try --rpc-url with your own endpoint.")
            continue
        ds.tx_seen += 1
        trade, why = parse_swap(tx, wallet, sol_usd)
        if trade:
            ds.trades.append(trade)
        else:
            ds.skipped[why] = ds.skipped.get(why, 0) + 1
        if n % 25 == 0:
            log(f"  {n}/{len(sigs)} read, {len(ds.trades)} swaps so far")
    ds.trades.sort(key=lambda t: t.ts)
    if len(sigs) >= max_tx:
        ds.notes.append(f"Only the newest {max_tx} transactions were read. Older history was not looked at (raise --max-tx).")
    return ds
