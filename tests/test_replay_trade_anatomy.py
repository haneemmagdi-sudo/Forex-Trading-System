"""Tests for backtest/replay_trade_anatomy.py: basket grouping must match the replay's own accounting exactly."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

import backtest.replay_trade_anatomy as A


def _pos(ticket, symbol, direction, open_t, close_t, gross, comm, reason, entry=1.1, exit_=1.1, atr_pips=10.0, regime="SLOW_TREND", vol=0.01):
    return {"ticket": ticket, "symbol": symbol, "direction": direction, "volume": vol, "entry": entry, "exit": exit_,
            "open_time": open_t + "+00:00", "close_time": close_t, "gross": gross, "commission": comm, "net": gross - comm,
            "reason": reason, "magic": 1, "regime": regime, "atr_pips": atr_pips, "sl_moved": False}


def _sample_trades():
    t = []
    # basket of 3 layers closed together by the basket rule (same symbol/close_time/reason)
    t += [_pos(1, "EURUSD", "BUY", "2026-01-05T08:00:00", "2026-01-05T14:00:00", 2.0, 0.07, "Basket_TP"),
          _pos(2, "EURUSD", "BUY", "2026-01-05T09:00:00", "2026-01-05T14:00:00", 1.5, 0.07, "Basket_TP"),
          _pos(3, "EURUSD", "BUY", "2026-01-05T10:00:00", "2026-01-05T14:00:00", 1.0, 0.07, "Basket_TP")]
    # two broker stops (stay per position even at the same close time)
    t += [_pos(4, "GBPUSD", "SELL", "2026-01-06T08:00:00", "2026-01-06T09:00:00", -3.0, 0.07, "Broker_SL"),
          _pos(5, "GBPUSD", "SELL", "2026-01-06T08:00:00", "2026-01-06T09:00:00", -2.0, 0.07, "Broker_SL")]
    # same-bar close, losing basket stop of 2 layers
    t += [_pos(6, "USDJPY", "BUY", "2026-01-07T10:00:00", "2026-01-07T10:00:00", -1.0, 0.07, "Basket_SL"),
          _pos(7, "USDJPY", "BUY", "2026-01-07T10:00:00", "2026-01-07T10:00:00", -1.0, 0.07, "Basket_SL")]
    # long-lived loser
    t += [_pos(8, "EURUSD", "SELL", "2026-01-08T00:00:00", "2026-01-13T12:00:00", -9.0, 0.07, "Basket_SL")]
    # mixed timestamp formats (with / without microseconds) occur in real trades.csv files
    t += [_pos(11, "EURUSD", "BUY", "2026-01-09T00:00:00", "2026-01-09T03:00:00.250000", 0.5, 0.07, "Target_Reached")]
    # excluded from stats like the replay does
    t += [_pos(9, "EURUSD", "BUY", "2026-01-14T00:00:00", "2026-01-14T05:00:00", 0.4, 0.03, "Partial"),
          _pos(10, "EURUSD", "BUY", "2026-01-15T00:00:00", "2026-01-15T05:00:00", 0.9, 0.07, "End_Of_Data")]
    return t


class TestBaskets(unittest.TestCase):
    def test_grouping_matches_replay_compute_metrics(self) -> None:
        from backtest.replay_backtest import compute_metrics
        trades = _sample_trades()
        ref = compute_metrics([dict(x) for x in trades], 1000.0)["baskets"]
        with tempfile.TemporaryDirectory() as td:
            pd.DataFrame(trades).to_csv(Path(td) / "trades.csv", index=False)
            b, info = A.build_baskets(A.load_trades(str(Path(td) / "trades.csv")))
        self.assertEqual(len(b), ref["n"])
        self.assertAlmostEqual(float(b["net"].sum()), ref["net"], places=2)
        self.assertEqual(info["end_of_data_n"], 1)
        self.assertEqual(int(b[b["reason"] == "Basket_TP"]["n_layers"].iloc[0]), 3)
        self.assertEqual(int((b["reason"] == "Broker_SL").sum()), 2)

    def test_lifetime_and_buckets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pd.DataFrame(_sample_trades()).to_csv(Path(td) / "trades.csv", index=False)
            b, _ = A.build_baskets(A.load_trades(str(Path(td) / "trades.csv")))
        life = dict(zip(b["reason"] + b["symbol"], b["lifetime_h"]))
        self.assertAlmostEqual(life["Basket_TPEURUSD"], 6.0)          # first layer opened 08:00, closed 14:00
        self.assertAlmostEqual(life["Basket_SLUSDJPY"], 0.0)
        labels = list(A.lifetime_bucket(b))
        by = dict(zip(b["reason"] + b["symbol"], labels))
        self.assertEqual(by["Basket_SLUSDJPY"], "same_bar")
        self.assertEqual(by["Basket_TPEURUSD"], "(3,6]h")
        self.assertEqual(by["Broker_SLGBPUSD"], "(0,3]h")
        self.assertEqual(by["Basket_SLEURUSD"], ">120h")               # 5.5 days

    def test_stats_and_loss_concentration(self) -> None:
        b = pd.DataFrame({"net": [1.0] * 8 + [-1.0] * 1 + [-9.0], "gross": [1.1] * 8 + [-0.9, -8.9], "commission": [0.1] * 10,
                          "lifetime_h": [1.0] * 10})
        st = A.basket_stats(b)
        self.assertEqual(st["n"], 10)
        self.assertAlmostEqual(st["win_rate"], 0.8)
        self.assertAlmostEqual(st["pf_net"], 0.8, places=3)               # 8 / 10
        self.assertAlmostEqual(st["pf_before_commission"], 8.8 / 9.8, places=3)
        self.assertAlmostEqual(st["breakeven_win_rate"], 1.0 / (1.0 + 1.0 / 5.0), places=3)   # payoff = 1/5
        lc = A.loss_concentration(b)
        self.assertAlmostEqual(lc["worst_10pct"]["share_of_total_loss_pct"], 90.0, places=1)   # worst of 10 baskets = 9 of 10 loss
        self.assertAlmostEqual(lc["worst_10pct"]["net_without_them"], -2.0 + 9.0, places=2)

    def test_give_back_counts_losers_that_were_once_winning(self) -> None:
        idx = pd.date_range("2026-01-05 08:00", periods=6, freq="h")
        h1 = pd.DataFrame({"open": 1.1, "high": [1.1000, 1.1030, 1.1005, 1.1000, 1.0990, 1.0985], "low": [1.0995, 1.0998, 1.0990, 1.0985, 1.0975, 1.0970],
                           "close": 1.1, "volume": 1}, index=idx)
        b = pd.DataFrame([{"symbol": "EURUSD", "direction": "BUY", "open_time": idx[0], "close_time": idx[5], "entry": 1.1000, "exit": 1.0980,
                           "atr_pips": 10.0, "net": -2.0, "gross": -1.9, "commission": 0.1, "lifetime_h": 5.0}])
        out = A.add_excursions(b, {"EURUSD": h1})
        self.assertAlmostEqual(float(out["mfe_atr"].iloc[0]), 3.0, places=2)    # 30 pips / 10 pip ATR
        gb = A.give_back(out)
        self.assertEqual(gb["losers_with_mfe_ge_2.0atr_pct"], 100.0)

    def test_compare_with_controls(self) -> None:
        primary = {"net": -100.0}
        controls = {f"random_s{i}": {"net": float(n), "commission": 50.0, "pf_net": 0.9} for i, n in enumerate([-200, -150, -120, -80, -50, 10, 30])}
        controls["invert"] = {"net": 500.0, "commission": 50.0, "pf_net": 1.5}
        out = A.compare_with_controls(primary, controls)
        self.assertEqual(out["n_random_controls"], 7)
        self.assertAlmostEqual(out["real_net_percentile_among_random"], 3 / 7 * 100, places=1)

    def test_main_end_to_end_and_reconcile(self) -> None:
        from backtest.replay_backtest import compute_metrics
        trades = _sample_trades()
        with tempfile.TemporaryDirectory() as td:
            for name in ("real", "random_s1"):
                d = Path(td) / name; d.mkdir()
                pd.DataFrame(trades).to_csv(d / "trades.csv", index=False)
                (d / "report.json").write_text(json.dumps({"all": compute_metrics([dict(x) for x in trades], 1000.0), "oos_cut": "2026-01-07 00:00:00"}), encoding="utf-8")
            out = Path(td) / "o" / "a.md"
            rc = A.main(["--run", f"real={Path(td) / 'real'}", "--run", f"random_s1={Path(td) / 'random_s1'}", "--data-dir", str(Path(td) / "nodata"), "--out", str(out)])
            self.assertEqual(rc, 0)
            txt = out.read_text(encoding="utf-8")
            self.assertIn("RECONCILED", txt)
            self.assertNotIn("MISMATCH", txt)
            self.assertIn("By exit reason", txt)


if __name__ == "__main__":
    unittest.main()
