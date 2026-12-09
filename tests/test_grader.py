import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from wallet_grader import grade_wallet, parse_delay  # noqa: E402
from wallet_grader.analysis import PriceBook, build_positions, concentration, simulate_copy, wilson  # noqa: E402
from wallet_grader.cli import main  # noqa: E402
from wallet_grader.demo import demo_dataset  # noqa: E402
from wallet_grader.model import Dataset, Trade  # noqa: E402
from wallet_grader.rpc import WSOL, Rpc, RpcError, parse_swap  # noqa: E402

W = "WalletWalletWalletWalletWalletWalletWallet1"
MINT = "MintMintMintMintMintMintMintMintMintMint1"


def tx(pre_sol, post_sol, pre_tok=None, post_tok=None, fee=5000, err=None, wsol=None, sig="sig1"):
    def bal(i, mint, amt, dec=6):
        return {"accountIndex": i, "mint": mint, "owner": W,
                "uiTokenAmount": {"amount": str(int(amt * 10 ** dec)), "decimals": dec, "uiAmountString": str(amt)}}
    pre_t, post_t = [], []
    if pre_tok is not None:
        pre_t.append(bal(3, MINT, pre_tok))
    if post_tok is not None:
        post_t.append(bal(3, MINT, post_tok))
    for a, b in (wsol or []):
        pre_t.append(bal(4, WSOL, a, 9))
        post_t.append(bal(4, WSOL, b, 9))
    return {"blockTime": 1_765_000_000,
            "transaction": {"signatures": [sig], "message": {"accountKeys": [{"pubkey": W}, {"pubkey": "x"}]}},
            "meta": {"err": err, "fee": fee, "preBalances": [pre_sol, 0], "postBalances": [post_sol, 0],
                     "preTokenBalances": pre_t, "postTokenBalances": post_t}}


class ParseSwap(unittest.TestCase):
    def test_buy(self):
        # spent 1 SOL + 5000 lamport fee; token account already existed
        t, why = parse_swap(tx(5_000_000_000, 3_999_995_000, pre_tok=10.0, post_tok=1010.0), W)
        self.assertEqual(why, "")
        self.assertEqual(t.side, "buy")
        self.assertAlmostEqual(t.sol, 1.0, places=6)
        self.assertAlmostEqual(t.qty, 1000.0)
        self.assertAlmostEqual(t.fee_sol, 0.000005)

    def test_sell(self):
        t, _ = parse_swap(tx(1_000_000_000, 1_499_995_000, pre_tok=500.0, post_tok=0.0), W)
        self.assertEqual(t.side, "sell")
        self.assertAlmostEqual(t.sol, 0.5, places=6)
        self.assertAlmostEqual(t.qty, 500.0)

    def test_buy_with_new_token_account_rent_not_counted(self):
        rent = 2_039_280
        t, _ = parse_swap(tx(5_000_000_000, 5_000_000_000 - 1_000_000_000 - rent - 5000, post_tok=1000.0), W)
        self.assertAlmostEqual(t.sol, 1.0, places=6)

    def test_wrapped_sol_leg(self):
        # paid with wrapped SOL: native balance only moves by the fee
        t, _ = parse_swap(tx(5_000_000_000, 4_999_995_000, pre_tok=0.0, post_tok=200.0, wsol=[(2.0, 1.0)]), W)
        self.assertEqual(t.side, "buy")
        self.assertAlmostEqual(t.sol, 1.0, places=6)

    def test_skips(self):
        self.assertEqual(parse_swap(tx(1, 1, err={"x": 1}), W)[1], "failed tx")
        self.assertEqual(parse_swap(tx(5_000_000_000, 4_999_995_000), W)[1], "no token change")
        # tokens arrive but no SOL leaves: an airdrop or transfer, not a swap
        self.assertEqual(parse_swap(tx(5_000_000_000, 4_999_995_000, pre_tok=0.0, post_tok=5.0), W)[1],
                         "transfer, no SOL moved")
        self.assertIsNone(parse_swap({"meta": None}, W)[0])

    def test_two_tokens_skipped(self):
        t = tx(5_000_000_000, 3_999_995_000, pre_tok=0.0, post_tok=10.0)
        t["meta"]["postTokenBalances"].append({"accountIndex": 9, "mint": "Other", "owner": W,
                                                "uiTokenAmount": {"amount": "5", "decimals": 0, "uiAmountString": "5"}})
        self.assertEqual(parse_swap(t, W)[1], "more than one token moved")


class FakeResp:
    def __init__(self, body):
        self.body = body
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    def read(self):
        return json.dumps(self.body).encode()


class RpcClient(unittest.TestCase):
    def test_raises_tx_version_and_retries(self):
        calls = []
        def opener(req, timeout):
            calls.append(json.loads(req.data)["params"][1].get("maxSupportedTransactionVersion"))
            if calls[-1] == 0:
                return FakeResp({"error": {"code": -32015, "message": 'not supported: "maxSupportedTransactionVersion": 1'}})
            return FakeResp({"result": {"ok": True}})
        r = Rpc("http://x", pause=0, opener=opener)
        self.assertEqual(r.transaction("s"), {"ok": True})
        self.assertEqual(calls, [0, 1])

    def test_gives_clear_error(self):
        r = Rpc("http://x", pause=0, retries=1, opener=lambda req, timeout: FakeResp({"error": {"code": 1, "message": "boom"}}))
        with self.assertRaises(RpcError):
            r.call("getHealth", [])


def T(ts, side, sol, qty, mint="M", fee=0.0):
    return Trade(ts, mint, side, sol, qty, fee)


class Positions(unittest.TestCase):
    def test_round_trip_and_partial_sells(self):
        closed, open_, un = build_positions([
            T(0, "buy", 1.0, 100), T(10, "sell", 0.9, 50), T(20, "sell", 1.2, 50, fee=0.01)])
        self.assertEqual(len(closed), 1)
        self.assertAlmostEqual(closed[0].cost, 1.0)
        self.assertAlmostEqual(closed[0].proceeds, 2.1)
        self.assertAlmostEqual(closed[0].pnl, 1.1 - 0.01)
        self.assertEqual((open_, un), ([], 0))

    def test_open_and_unmatched(self):
        closed, open_, un = build_positions([T(0, "buy", 1.0, 100, "A"), T(1, "sell", 1.0, 10, "B")])
        self.assertEqual(closed, [])
        self.assertEqual(len(open_), 1)
        self.assertEqual(un, 1)

    def test_rebuy_after_close_is_new_position(self):
        closed, _, _ = build_positions([T(0, "buy", 1, 100), T(1, "sell", 2, 100), T(2, "buy", 1, 100), T(3, "sell", 0.5, 100)])
        self.assertEqual([round(p.pnl, 2) for p in closed], [1.0, -0.5])


class Maths(unittest.TestCase):
    def test_parse_delay(self):
        self.assertEqual(parse_delay("5s"), 5)
        self.assertEqual(parse_delay("2m"), 120)
        self.assertEqual(parse_delay("1h"), 3600)
        self.assertEqual(parse_delay("90"), 90)
        with self.assertRaises(ValueError):
            parse_delay("soon")

    def test_wilson_is_wide_for_small_samples(self):
        lo, hi = wilson(8, 8)
        self.assertLess(lo, 0.7)
        self.assertGreater(hi, 0.9)
        lo2, hi2 = wilson(80, 100)
        self.assertGreater(lo2, lo)

    def test_concentration(self):
        c = concentration([10.0, -1.0, -1.0, -1.0])
        self.assertTrue(c["one_trade_story"])
        self.assertAlmostEqual(c["pnl_without_best"], -3.0)
        c2 = concentration([1.0] * 10 + [-0.5] * 4)
        self.assertFalse(c2["one_trade_story"])

    def test_free_instant_copy_reproduces_wallet_pnl(self):
        ds = demo_dataset("patient")
        closed, _, _ = build_positions(ds.trades)
        gross = sum(p.proceeds - p.cost for p in closed)
        r = simulate_copy(ds.trades, PriceBook(ds.trades, ds.market), 0.0, 0.0, 0.0, 1.0)
        self.assertAlmostEqual(r.pnl, gross, places=6)

    def test_delay_hurts_a_fast_wallet(self):
        res = grade_wallet(demo_dataset("sniper"))
        rois = {c["delay_s"]: c["roi"] for c in res["copy"]}
        self.assertGreater(rois[5.0], rois[60.0])
        self.assertGreater(rois[60.0], rois[300.0])
        self.assertLess(rois[60.0], 0)

    def test_wallet_only_prices_are_flagged_as_estimate(self):
        ds = demo_dataset("patient")
        ds.market = {}
        res = grade_wallet(ds)
        self.assertIn("estimate", res["price_data"])
        self.assertTrue(any("market-prices" in r for r in res["reasons"]))


class Verdicts(unittest.TestCase):
    def test_demo_wallets(self):
        got = {p: grade_wallet(demo_dataset(p)) for p in ("sniper", "patient", "onehit", "small")}
        self.assertTrue(got["sniper"]["verdict"].startswith("NOT WORTH"))
        self.assertTrue(got["patient"]["verdict"].startswith("LOOKS COPYABLE"))
        self.assertTrue(got["onehit"]["verdict"].startswith("NOT WORTH"))
        self.assertTrue(got["onehit"]["concentration"]["one_trade_story"])
        self.assertEqual(got["small"]["verdict"], "UNPROVEN")
        self.assertTrue(got["small"]["could_be_luck"])
        self.assertLessEqual(got["small"]["score"], 49)

    def test_fewer_than_30_always_flagged(self):
        ds = demo_dataset("patient")
        ds.trades = [t for t in ds.trades if int(t.mint[-3:]) < 20]
        res = grade_wallet(ds)
        self.assertTrue(res["could_be_luck"])
        self.assertNotIn("LOOKS COPYABLE", res["verdict"])

    def test_no_trades(self):
        res = grade_wallet(Dataset(wallet="w", trades=[]))
        self.assertEqual(res["verdict"], "NOT ENOUGH DATA")
        self.assertEqual(res["score"], 0)

    def test_losing_wallet(self):
        trades = []
        for i in range(40):
            trades += [T(i * 100, "buy", 1.0, 100, f"M{i}"), T(i * 100 + 50, "sell", 0.8, 100, f"M{i}")]
        res = grade_wallet(Dataset(wallet="w", trades=trades))
        self.assertTrue(res["verdict"].startswith("NOT WORTH"))
        self.assertLessEqual(res["score"], 20)


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(list(args))
        return code, buf.getvalue()

    def test_demo_works_with_network_blocked(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")), \
             mock.patch("socket.socket", side_effect=AssertionError("network used")):
            code, out = self.run_cli("--demo")
        self.assertEqual(code, 0)
        for word in ("VERDICT", "could be luck", "Copy-delay test", "Concentration", "Not financial advice"):
            self.assertIn(word, out)

    def test_demo_json(self):
        code, out = self.run_cli("--demo", "sniper", "--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["closed_positions"], 60)

    def test_bad_args(self):
        self.assertEqual(self.run_cli("--demo", "nope")[0], 2)
        self.assertEqual(self.run_cli("shortaddr")[0], 2)
        self.assertEqual(self.run_cli("--demo", "--delays", "soon")[0], 2)


if __name__ == "__main__":
    unittest.main()
