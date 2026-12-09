from .analysis import MIN_SAMPLE, fmt_delay, fmt_sol

FOOT = "Read-only check of public data. Not financial advice. A past record does not predict the future."




def _t(ts):
    import datetime
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d") if ts else "n/a"


def _hold(s):
    if s < 120:
        return f"{s:.0f} s"
    if s < 3600:
        return f"{s / 60:.0f} min"
    if s < 172800:
        return f"{s / 3600:.1f} h"
    return f"{s / 86400:.1f} days"


def render(r: dict) -> str:
    c = r["concentration"]
    a = r["assumptions"]
    L = []
    L.append(f"Wallet: {r['wallet']}")
    L.append(f"Data:   {r['source']}; {r['swaps_found']} swaps from {r['transactions_seen']} transactions, {_t(r['first_trade_ts'])} to {_t(r['last_trade_ts'])} (UTC)")
    if r["skipped"]:
        L.append("Skipped: " + ", ".join(f"{k} x{v}" for k, v in sorted(r["skipped"].items())))
    L.append("")
    L.append(f"VERDICT: {r['verdict']}   (score {r['score']}/100)")
    for x in r["reasons"]:
        L.append(f"  - {x}")
    if r["closed_positions"] == 0:
        L.append("")
        L.append(f"Found {r['swaps_found']} swaps but no finished buy-then-sell position. Try a larger --max-tx, or this wallet may not swap through normal SOL pairs.")
        for n in r.get("notes", []):
            L.append("Note: " + n)
        L.append("")
        L.append(FOOT)
        return "\n".join(L)
    L.append("")
    luck = "  <-- could be luck" if r["could_be_luck"] else ""
    L.append("1. Realized PnL (rebuilt from the swaps, in SOL)")
    L.append(f"   closed positions {r['closed_positions']}{luck}   still open {r['open_positions']} (ignored)")
    L.append(f"   net PnL {fmt_sol(r['net_pnl_sol'])} SOL on {fmt_sol(r['total_cost_sol'], False)} SOL spent ({r['roi_on_cost'] * 100:+.1f}%), after network fees")
    pf = "n/a" if r["profit_factor"] == float("inf") else f"{r['profit_factor']:.2f}"
    L.append(f"   median position {r['median_position_return'] * 100:+.1f}%   avg win {fmt_sol(r['avg_win_sol'])}   avg loss {fmt_sol(r['avg_loss_sol'])}   profit factor {pf}   median hold {_hold(r['median_hold_s'])}")
    L.append(f"2. Win rate: {r['win_rate'] * 100:.0f}% ({r['wins']}/{r['closed_positions']}); 95% range for the true win rate: {r['win_rate_95_low'] * 100:.0f}% to {r['win_rate_95_high'] * 100:.0f}%")
    L.append("")
    L.append(f"3. Copy-delay test: copy every trade N later, +{a['slip_pct_per_side']:g}% slippage each side, {a['copy_fee_sol_per_tx']:g} SOL fee per tx")
    L.append(f"   prices from: {r['price_data']}")
    L.append("   delay      copier PnL   return on cost   win rate")
    L.append("   ----------------------------------------------------")
    for x in r["copy"]:
        mark = "  <- reference" if x["delay_s"] == a["ref_delay_s"] else ""
        L.append(f"   {fmt_delay(x['delay_s']):<9}  {fmt_sol(x['pnl_sol']):>9}    {x['roi'] * 100:>+10.1f}%    {x['win_rate'] * 100:>5.0f}%{mark}")
    L.append(f"   (copier sizes each buy to about {a['copy_size_sol']:g} SOL; the wallet's own size is not copied)")
    L.append("")
    L.append("4. Fees and slippage")
    L.append(f"   the wallet paid {r['wallet_network_fees_sol']:.4f} SOL in network fees ({r['wallet_fee_pct_of_volume'] * 100:.2f}% of its volume)")
    L.append(f"   a copier's assumed costs eat {r['copy_drag_pct_of_copied_cost'] * 100:.1f}% of the money it puts to work, even with zero delay")
    L.append("")
    L.append("5. Concentration")
    L.append(f"   best single trade {fmt_sol(c['best_trade'])} SOL = {c['best_share_of_gross_profit'] * 100:.0f}% of all gross profit")
    L.append(f"   PnL without the best trade {fmt_sol(c['pnl_without_best'])} SOL; without the best 3 {fmt_sol(c['pnl_without_top3'])} SOL")
    for n in r.get("notes", []):
        L.append("")
        L.append("Note: " + n)
    L.append("")
    L.append(FOOT)
    return "\n".join(L)
