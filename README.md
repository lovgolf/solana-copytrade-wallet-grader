![banner](assets/banner.png)

# solana-copytrade-wallet-grader

[![tests](https://github.com/lovgolf/solana-copytrade-wallet-grader/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/lovgolf/solana-copytrade-wallet-grader/actions/workflows/tests.yml) ![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)

Before you copy a Solana wallet, find out whether copying it would actually have worked.

Give it a wallet address. It reads that wallet's past swaps from public data and answers, in plain words:

- **Realized PnL**: rebuilt from the swaps (buy-to-sell positions, in SOL, after network fees)
- **Win rate and sample size**: fewer than 30 closed positions is flagged **"could be luck"**, with a 95% range for the true win rate
- **Copy-delay test**: the same trades, copied 5 seconds, 30 seconds, 1 minute and 5 minutes late, at a worse price, with extra slippage and fees
- **Fees and slippage drag**: what a copier pays that the wallet's PnL never shows
- **Concentration**: is the profit one lucky trade? What is left without it?
- **A verdict** and a 0-100 score, with the reasons written out

Why the delay test matters: by the time you see a wallet buy, its price is already paid. Public write-ups of copy-trading
on memecoins keep finding that copiers mostly end up buying from the wallet they copy. This tool lets you check a specific
wallet with its own numbers instead of trusting a screenshot.

It only reads. No API key, no wallet connection, no signing, no trading. Python standard library only.

## Quickstart (works offline, no network)

```bash
git clone https://github.com/lovgolf/solana-copytrade-wallet-grader && cd solana-copytrade-wallet-grader && python -m wallet_grader --demo
```

That grades four **made-up** wallets (a fast sniper, a slow holder, a "one lucky trade" wallet and an 8-trade wallet).
They are synthetic and not real people.

Grade a real wallet (public RPC, no key):

```bash
python -m wallet_grader <WALLET_ADDRESS>                       # newest 300 transactions
python -m wallet_grader <WALLET_ADDRESS> --max-tx 1000         # read more history
python -m wallet_grader <WALLET_ADDRESS> --market-prices       # add 1-minute prices from GeckoTerminal (free, slower)
python -m wallet_grader <WALLET_ADDRESS> --sol-usd auto        # also count USDC/USDT-quoted swaps (rough)
python -m wallet_grader <WALLET_ADDRESS> --rpc-url https://your-own-rpc   # faster, fewer rate limits
python -m wallet_grader <WALLET_ADDRESS> --delays 10s,45s,2m --slip-pct 3 --copy-size-sol 1
python -m wallet_grader <WALLET_ADDRESS> --json
python -m unittest discover -s tests -v                          # offline tests
```

From Python:

```python
from wallet_grader import grade_wallet
from wallet_grader.rpc import fetch_dataset
r = grade_wallet(fetch_dataset("<WALLET_ADDRESS>"))
print(r["verdict"], r["score"], r["reasons"])
```

## Real output

### Demo (synthetic data)

One of the four demo wallets, a made-up wallet that buys in the first seconds of a launch:

```text
Wallet: DEMO-sniper (synthetic, not a real wallet)
Data:   synthetic demo data, no network used; 120 swaps from 120 transactions, 2025-12-06 to 2025-12-09 (UTC)

VERDICT: NOT WORTH COPYING   (score 25/100)
  - Copying 1m late and paying realistic slippage and fees would have lost money (-18.4%). Whatever edge the wallet has, a copier does not get it.
  - This wallet usually sells within two minutes, and price data is only 1-minute resolution at best, so the 5s and 30s rows are rough. Treat them as direction, not exact numbers.

1. Realized PnL (rebuilt from the swaps, in SOL)
   closed positions 60   still open 0 (ignored)
   net PnL +43.47 SOL on 75.73 SOL spent (+57.4%), after network fees
   median position +57.5%   avg win +0.83   avg loss -0.19   profit factor 39.50   median hold 95 s
2. Win rate: 90% (54/60); 95% range for the true win rate: 80% to 95%

3. Copy-delay test: copy every trade N later, +1.5% slippage each side, 0.001 SOL fee per tx
   prices from: market candles
   delay      copier PnL   return on cost   win rate
   ----------------------------------------------------
   5s            +12.87         +41.7%       78%
   30s            +0.92          +3.0%       62%
   1m             -5.68         -18.4%        0%  <- reference
   5m             -7.95         -25.8%        0%
   (copier sizes each buy to about 0.5 SOL; the wallet's own size is not copied)

4. Fees and slippage
   the wallet paid 0.4800 SOL in network fees (0.25% of its volume)
   a copier's assumed costs eat 5.1% of the money it puts to work, even with zero delay

5. Concentration
   best single trade +2.31 SOL = 5% of all gross profit
   PnL without the best trade +41.16 SOL; without the best 3 +36.78 SOL

Note: Demo wallet: buys in the first seconds of a launch and sells within about two minutes. All numbers are made up.

Read-only check of public data. Not financial advice. A past record does not predict the future.
```

The four demo verdicts, side by side (all synthetic):

| Demo wallet | Own PnL | Copied 1 min late | Verdict |
|---|---|---|---|
| sniper: buys in the first seconds of a launch | +43.47 SOL (+57.4%) | -18.4% | NOT WORTH COPYING (25/100) |
| patient: holds for hours | +8.05 SOL (+14.9%) | +11.0% | LOOKS COPYABLE (NOT A PROMISE) (70/100) |
| onehit: one 12x trade carries the profit | +8.71 SOL (+19.2%) | +15.1% | NOT WORTH COPYING (45/100) |
| small: 8 trades, all wins | +1.20 SOL (+16.9%) | +13.4% | UNPROVEN (49/100) |

### A real public wallet

A public wallet picked from recent trades in new Solana pools, run on 9 Dec 2026 with
`--max-tx 250 --market-prices`. It is shown as **statistics only**: the grade is about whether a late copier would have
made money, not a judgement of the wallet or whoever runs it.

```text
Wallet: 2x72mzu84rGMpB1jD7wBURwz2YsEENFxqM431D4pnzkQ
Data:   Solana RPC https://api.mainnet-beta.solana.com; 245 swaps from 246 transactions, 2026-12-08 to 2026-12-09 (UTC)
Skipped: token and SOL moved the same way x1

VERDICT: NOT WORTH COPYING   (score 20/100)
  - The wallet itself lost 0.0211 SOL over 121 closed positions. Copying a loser just copies the loss.
  - Copying 1m late and paying realistic slippage and fees would have lost money (-4.9%). Whatever edge the wallet has, a copier does not get it.
  - This wallet usually sells within two minutes, and price data is only 1-minute resolution at best, so the 5s and 30s rows are rough. Treat them as direction, not exact numbers.

1. Realized PnL (rebuilt from the swaps, in SOL)
   closed positions 121   still open 2 (ignored)
   net PnL -0.0211 SOL on 3.22 SOL spent (-0.7%), after network fees
   median position -2.7%   avg win +0.0106   avg loss -0.0044   profit factor 0.94   median hold under 2 min
2. Win rate: 28% (34/121); 95% range for the true win rate: 21% to 37%

3. Copy-delay test: copy every trade N later, +1.5% slippage each side, 0.001 SOL fee per tx
   prices from: wallet's own trade prices (estimate)
   delay      copier PnL   return on cost   win rate
   ----------------------------------------------------
   5s             -3.13          -5.0%        2%
   30s            -3.01          -4.8%        3%
   1m             -3.06          -4.9%        4%  <- reference
   5m             -2.95          -4.8%        4%
   (copier sizes each buy to about 0.5 SOL; the wallet's own size is not copied)

4. Fees and slippage
   the wallet paid 0.0068 SOL in network fees (0.11% of its volume)
   a copier's assumed costs eat 3.3% of the money it puts to work, even with zero delay

5. Concentration
   best single trade +0.0454 SOL = 13% of all gross profit
   PnL without the best trade -0.0665 SOL; without the best 3 -0.12 SOL

Read-only check of public data. Not financial advice. A past record does not predict the future.
```

Reading it: 121 finished positions over about a day, 28% of them winners, and the wallet itself ended slightly down
(-0.02 SOL, -0.7%). A copier one minute late, paying the assumed slippage and fees, would have been down about 4.9%.
So the stats say this wallet would not have been worth copying. Market candles were only available for a minority of
its tokens (tiny, very new pools), so the late-entry rows are the estimate described under Limits.

## How the grading works

1. **Swaps from balance changes.** For each transaction the wallet signed, it compares the wallet's SOL and token balances
   before and after. If SOL went one way and exactly one other token went the other way, that is a swap. Token-account rent
   is taken out. Anything else (transfers, multi-token routes, failed transactions, stablecoin-only trades) is skipped
   and counted in a "Skipped" line, never guessed.
2. **Positions.** Average-cost accounting per token. A position is closed when 99% of the tokens bought have been sold.
   Positions still open are ignored. PnL is after network fees.
3. **Copy test.** For every buy and sell the wallet made, the copier trades the same fraction `N` later at the price then,
   plus `--slip-pct` extra slippage each side and `--copy-fee-sol` per transaction, sized to `--copy-size-sol` per buy.
   Prices come from market candles when you pass `--market-prices`. Otherwise the tool uses the wallet's own trade prices
   joined by straight lines, which is only an estimate (it can't see a price spike between two of the wallet's trades,
   so it can make a fast wallet look more copyable than it is). The report says which one was used.
   A built-in check confirms that copying instantly and for free reproduces the wallet's own PnL.
4. **Score (0-100).** Up to 25 for sample size, 35 for how much a copier still makes at the reference delay (1 minute by
   default), 15 for the wallet's own profitability, 15 for not depending on one trade, 10 for low cost drag. Caps apply:
   a wallet that lost money is capped at 20, a copy that loses at the reference delay at 25, a one-trade story at 45, and fewer
   than 30 closed positions at 49.
5. **Verdicts.** `LOOKS COPYABLE (NOT A PROMISE)` needs a score of 70+, 30+ closed positions, positive after costs, still
   positive when late, and no one-trade story. Then `UNPROVEN`, `MIXED`, `NOT WORTH COPYING` and `NOT ENOUGH DATA`.

## Limits (please read)

- **A good grade is not a prediction.** It says the past would have worked for a late copier under these assumptions.
  Wallets stop working, and you can still lose everything.
- The public RPC is slow and rate limited, and returns only recent history. Reading 300 transactions can take several
  minutes. Use `--rpc-url` with your own endpoint for more.
- It only understands simple swaps: SOL (or wrapped SOL) against exactly one token. Multi-hop routes that touch several
  tokens, perps, LP, lending and transfers are skipped. A wallet that mostly does those will show too few swaps.
- Tokens received by transfer or airdrop have no known cost, so sells of them are ignored.
- Only your chosen `--max-tx` window is read, so a position opened before it can look unmatched, and one still open is ignored.
- Without `--market-prices` the late-entry test is an estimate. With it, only tokens that still have a SOL pool on
  GeckoTerminal get market candles; the rest fall back to the estimate. Slippage is an assumption you set, not a measurement
  of what you would really get, and a copier is slower than any simulation if the market is moving.
- Stablecoin-quoted swaps use one SOL price for all dates, so they are only rough.
- Wallets that look like one person may be several wallets, and one wallet may be a bot. This tool says nothing about who
  runs a wallet. The numbers describe trades, not people.

## Disclaimer

For education and research only. **Not financial advice.** No profit is promised or implied. Do not copy any wallet because of
a grade from this tool. Use it to rule wallets out, not to rule them in.

## More free tools

Read-only research tools from the same author. None of them trade, sign or need a wallet.

- [solana-token-safety-check](https://github.com/lovgolf/solana-token-safety-check): mint/freeze authority, transfer fee, LP locked %, top holders for any Solana token
- [liquidity-volume-check](https://github.com/lovgolf/liquidity-volume-check): 24h volume vs pool liquidity, with a wash-volume warning
- [trading-repo-safety-scanner](https://github.com/lovgolf/trading-repo-safety-scanner): scan a "free trading bot" repo for key-stealing code before you run it
- [backtest-fee-reality-check](https://github.com/lovgolf/backtest-fee-reality-check): see how fees and slippage turn a "winning" backtest into a loser
- [lookahead-bias-checker](https://github.com/lovgolf/lookahead-bias-checker): find backtests that secretly use tomorrow's price
- [awesome-solana-token-safety](https://github.com/lovgolf/awesome-solana-token-safety): free checks to run before buying a Solana token, and their limits
- [solana-rugcheck-toolkit](https://github.com/lovgolf/solana-rugcheck-toolkit) · [honest-crypto-backtester](https://github.com/lovgolf/honest-crypto-backtester) · [paper-trading-bot-template](https://github.com/lovgolf/paper-trading-bot-template) · [crypto-trading-research-notes](https://github.com/lovgolf/crypto-trading-research-notes)

## License

MIT, see [LICENSE](LICENSE).
