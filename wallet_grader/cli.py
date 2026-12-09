import argparse
import json
import sys

from . import __version__
from .analysis import DEFAULT_DELAYS, grade_wallet, parse_delay
from .demo import PROFILES, demo_dataset
from .report import render
from .rpc import DEFAULT_RPC, RpcError, fetch_dataset


def build_parser():
    p = argparse.ArgumentParser(
        prog="wallet_grader",
        description="Grade whether copying a Solana wallet is likely to work. Read-only, public data, not financial advice.")
    p.add_argument("wallet", nargs="?", help="Solana wallet address (public key)")
    p.add_argument("--demo", nargs="?", const="all", metavar="PROFILE",
                   help=f"offline demo on synthetic data: all or one of {', '.join(PROFILES)}")
    p.add_argument("--rpc-url", default=DEFAULT_RPC, help="Solana RPC URL (default: the free public one; pass your own for speed)")
    p.add_argument("--max-tx", type=int, default=300, help="newest transactions to read (default 300)")
    p.add_argument("--before", help="only read transactions older than this signature")
    p.add_argument("--delays", default=",".join(str(int(d)) + "s" for d in DEFAULT_DELAYS),
                   help="copy delays to test, e.g. 5s,30s,1m,5m (default 5s,30s,1m,5m)")
    p.add_argument("--ref-delay", default="1m", help="the delay the verdict is based on (default 1m)")
    p.add_argument("--slip-pct", type=float, default=1.5, help="extra slippage per side for a copier, in %% (default 1.5)")
    p.add_argument("--copy-fee-sol", type=float, default=0.001, help="fee + tip per copied tx in SOL (default 0.001)")
    p.add_argument("--copy-size-sol", type=float, default=0.5, help="how much you would put in per buy, in SOL (default 0.5)")
    p.add_argument("--market-prices", action="store_true", help="also download 1-minute prices from GeckoTerminal (free, slower)")
    p.add_argument("--sol-usd", help="SOL price in USD (a number, or 'auto'), to include USDC/USDT-quoted swaps. "
                   "One price is used for all dates, so it is only a rough conversion")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--version", action="version", version=__version__)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        delays = [parse_delay(x) for x in a.delays.split(",") if x.strip()]
        ref = parse_delay(a.ref_delay)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.demo:
        names = PROFILES if a.demo == "all" else (a.demo,)
        if any(n not in PROFILES for n in names):
            print(f"error: --demo must be all or one of {', '.join(PROFILES)}", file=sys.stderr)
            return 2
        datasets = [demo_dataset(n) for n in names]
    elif a.wallet:
        if not (32 <= len(a.wallet) <= 44):
            print("error: that does not look like a Solana wallet address", file=sys.stderr)
            return 2
        sol_usd = None
        if a.sol_usd:
            if a.sol_usd.lower() == "auto":
                from .prices import sol_usd_now
                sol_usd = sol_usd_now()
                if not sol_usd:
                    print("warning: could not fetch the SOL price; stablecoin swaps will be skipped", file=sys.stderr)
            else:
                try:
                    sol_usd = float(a.sol_usd)
                except ValueError:
                    print("error: --sol-usd must be a number or 'auto'", file=sys.stderr)
                    return 2
        try:
            ds = fetch_dataset(a.wallet, a.rpc_url, a.max_tx, a.before, sol_usd)
            if a.market_prices and ds.trades:
                from .prices import fetch_market
                ds.market = fetch_market(ds.trades)
        except RpcError as e:
            print(f"error: could not read the wallet: {e}", file=sys.stderr)
            return 1
        datasets = [ds]
    else:
        build_parser().print_help()
        return 2
    results = [grade_wallet(d, delays, ref, a.slip_pct, a.copy_fee_sol, a.copy_size_sol) for d in datasets]
    if a.json:
        print(json.dumps(results if len(results) > 1 else results[0], indent=2, default=str))
    else:
        print("\n\n".join(render(r) for r in results))
    return 0
