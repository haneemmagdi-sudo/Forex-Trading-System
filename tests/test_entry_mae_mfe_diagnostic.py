"""
Tests for backtest/entry_mae_mfe_diagnostic.py (v2).

Pure-statistics tests run on synthetic SignalSets (fast). One slow test proves the tool's signal gating is
identical to Replay._pipeline (the live pipeline), and one smoke test drives main() end to end.
"""

from __future__ import annotations

import argparse
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import numpy as np

import backtest.entry_mae_mfe_diagnostic as D

MEMBERS = ("a", "b", "c", "d")


# ── synthetic signal generator ──────────────────────────────────────────────
def make_rows(rng, *, n_sym=3, bursts=120, block=5, edge=0.0, fr=0.15, horizons=(3,), alpha_member=None,
              alpha_strength=0.0, alpha_only_is=False, dead_member="d", oos_cut=0.7):
    """Bursty signals (like the live system): runs of same-direction signals sharing one price shock."""
    rows = []
    for si in range(n_sym):
        t = 1000.0
        for bi in range(bursts):
            t += float(rng.integers(8, 60))
            sign = 1.0 if rng.random() < 0.5 else -1.0
            shock = rng.normal(0, 1.0)
            for k in range(block):
                move_buy = shock + rng.normal(0, 0.5) + sign * edge
                votes = {}
                for m in MEMBERS:
                    if m == dead_member:
                        votes[m] = 0.0
                    elif rng.random() < 0.85:
                        votes[m] = sign
                    else:
                        votes[m] = -sign
                if alpha_member:
                    is_part = (bi < int(oos_cut * bursts)) if alpha_only_is else True
                    # the member sees the sign of the future move with probability `alpha_strength`
                    if is_part and rng.random() < alpha_strength:
                        votes[alpha_member] = 1.0 if move_buy > 0 else -1.0
                exc = {}
                for h in horizons:
                    exc[h] = {"up": max(move_buy, 0) + abs(rng.normal(0, 0.3)), "dn": max(-move_buy, 0) + abs(rng.normal(0, 0.3)),
                              "move": move_buy, "fr": fr}
                rows.append({"symbol": f"S{si}", "hours": t + k, "is_oos": False, "regime": "R", "session": "LONDON",
                             "direction": "BUY" if sign > 0 else "SELL", "confidence": 70.0, "votes": votes, "exc": exc})
    hrs = sorted(r["hours"] for r in rows)
    cut = hrs[int(len(hrs) * oos_cut)]
    for r in rows:
        r["is_oos"] = r["hours"] >= cut
    return rows


class TestTime(unittest.TestCase):
    def test_us_dst_offsets_and_boundaries(self) -> None:
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 12, 1, 10), "us_dst"), 2)
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 7, 1, 10), "us_dst"), 3)
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 3, 7, 10), "us_dst"), 2)   # day before 2nd Sunday
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 3, 8, 10), "us_dst"), 3)   # 2nd Sunday of March 2026
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 10, 31, 10), "us_dst"), 3)
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 11, 1, 10), "us_dst"), 2)  # 1st Sunday of Nov 2026
        self.assertEqual(D.broker_to_utc(datetime(2026, 12, 1, 10), "us_dst"), datetime(2026, 12, 1, 8))
        self.assertEqual(D.broker_to_utc(datetime(2026, 7, 1, 10), "us_dst"), datetime(2026, 7, 1, 7))

    def test_other_modes(self) -> None:
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 3, 28, 10), "eu_dst"), 2)
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 3, 29, 10), "eu_dst"), 3)
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 10, 25, 10), "eu_dst"), 2)
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 7, 1), "fixed:2"), 2)
        self.assertEqual(D.broker_utc_offset_hours(datetime(2026, 7, 1), "none"), 0)
        with self.assertRaises(ValueError):
            D.broker_utc_offset_hours(datetime(2026, 7, 1), "bogus")

    def test_session_buckets_use_utc_after_conversion(self) -> None:
        # broker 02:00 in winter is 00:00 UTC (ASIAN); treating it as UTC would also say ASIAN, but 09:00 broker is 07:00 UTC (LONDON)
        self.assertEqual(D.classify_utc_session(D.broker_to_utc(datetime(2026, 12, 1, 9), "us_dst")), "LONDON")
        self.assertEqual(D.classify_utc_session(D.broker_to_utc(datetime(2026, 12, 1, 8), "us_dst")), "ASIAN")
        self.assertEqual(D.classify_utc_session(datetime(2026, 12, 1, 13)), "LONDON_NY_OVERLAP")
        self.assertEqual(D.classify_utc_session(datetime(2026, 12, 1, 22)), "ROLLOVER_OFF_HOURS")

    def test_week_open_histogram(self) -> None:
        import pandas as pd
        idx = pd.DatetimeIndex(["2026-12-07 00:00", "2026-12-07 01:00", "2026-12-14 00:00", "2026-12-14 01:00"])
        self.assertEqual(D.week_open_hour_histogram(idx), {0: 2})


class TestMath(unittest.TestCase):
    def test_excursion_with_friction_long_and_short(self) -> None:
        mfe, mae, gross, net = D.compute_bar_excursion(
            direction="BUY", entry_price=1.1000, forward_highs=[1.1010, 1.1040, 1.1025], forward_lows=[1.0990, 1.1005, 1.1015],
            exit_close=1.1020, atr=0.0020, spread_price=0.00015, commission_price=0.00005)
        self.assertAlmostEqual(mfe, 1.9, places=6); self.assertAlmostEqual(mae, 0.6, places=6)
        self.assertAlmostEqual(gross, 1.0, places=6); self.assertAlmostEqual(net, 0.9, places=6)
        mfe, mae, gross, net = D.compute_bar_excursion(
            direction="SELL", entry_price=1.1000, forward_highs=[1.1010, 1.0995, 1.0985], forward_lows=[1.0990, 1.0960, 1.0975],
            exit_close=1.0980, atr=0.0020, spread_price=0.00015, commission_price=0.00005)
        self.assertAlmostEqual(mfe, 1.9, places=6); self.assertAlmostEqual(mae, 0.6, places=6)
        self.assertAlmostEqual(gross, 1.0, places=6); self.assertAlmostEqual(net, 0.9, places=6)

    def test_assigned_stats_matches_compute_bar_excursion(self) -> None:
        # same signal expressed in ATR units must give the same MFE/MAE/net as the scalar function
        atr = 0.0020
        up, dn, mv, fr = (1.1040 - 1.1000) / atr, (1.1000 - 1.0990) / atr, (1.1020 - 1.1000) / atr, 0.0002 / atr
        st = D.assigned_stats(np.array([up]), np.array([dn]), np.array([mv]), np.array([fr]), np.array([1.0]))
        self.assertAlmostEqual(st["mean_net"], 0.9, places=6)
        self.assertAlmostEqual(st["edge_ratio"], 1.9 / 0.6, places=6)
        st_s = D.assigned_stats(np.array([up]), np.array([dn]), np.array([mv]), np.array([fr]), np.array([-1.0]))
        self.assertAlmostEqual(st_s["mean_gross"], -1.0, places=6)           # opposite direction loses the move
        self.assertAlmostEqual(st_s["edge_ratio"], max(0.0, dn - fr) / (up + fr), places=6)

    def test_percentile_and_legacy_quadrants(self) -> None:
        vals = [float(i) for i in range(1, 101)]
        self.assertAlmostEqual(D.percentile_sorted(vals, 95.0), 95.05, places=2)
        self.assertEqual(D.classify_quadrant(1.3, 1.2)[0], "Q1_COHERENT")
        self.assertEqual(D.classify_quadrant(1.3, 0.8)[0], "Q2_BROKEN_EXIT")
        self.assertEqual(D.classify_quadrant(0.8, 1.2)[0], "Q3_FRAGILE_SURVIVAL")
        self.assertEqual(D.classify_quadrant(0.8, 0.8)[0], "Q4_BROKEN_ENTRY")

    def test_cluster_t_discounts_duplicated_observations(self) -> None:
        rng = np.random.default_rng(1)
        base = rng.normal(0.2, 1.0, 200)
        cl = np.arange(200)
        t_base, g_base = D.cluster_mean_t(base, cl)
        naive_dup = np.repeat(base, 10)
        cl_dup = np.repeat(cl, 10)
        t_dup, g_dup = D.cluster_mean_t(naive_dup, cl_dup)
        self.assertEqual(g_dup, 200)
        self.assertAlmostEqual(t_dup, t_base, delta=0.05 * abs(t_base) + 0.05)      # duplicates add no information
        naive_t = naive_dup.mean() / (naive_dup.std(ddof=1) / np.sqrt(naive_dup.size))
        self.assertGreater(naive_t, 2.5 * abs(t_dup) * 0.9)                         # whereas the naive t is inflated ~sqrt(10)

    def test_bonferroni_z(self) -> None:
        self.assertAlmostEqual(D.bonferroni_z(1), 1.95996, places=3)
        self.assertGreater(D.bonferroni_z(36), 3.0)


class TestNullAndVerdicts(unittest.TestCase):
    def _verdict(self, rows, h=3, k=400, seed=3):
        S = D.build_signal_set(rows, (h,), MEMBERS)
        rep = D.analyze(S, (h,), k, seed)
        return rep["horizons"][str(h)]["all"], S, rep

    def test_shifted_signs_preserve_symbol_mix_but_break_alignment(self) -> None:
        rng = np.random.default_rng(2)
        S = D.build_signal_set(make_rows(rng), (3,), MEMBERS)
        sm = D.shifted_sign_matrix(S, 50, np.random.default_rng(5))
        for sl in D._symbol_slices(S.symbol):
            self.assertTrue(np.all(sm[:, sl].sum(axis=1) == int(S.sign[sl].sum())))
        self.assertTrue(np.any(sm != S.sign.astype(np.int8)[None, :]))

    def test_zero_edge_is_not_called_an_edge_even_with_bursts(self) -> None:
        false_pos = 0
        for seed in range(20):
            res, _, _ = self._verdict(make_rows(np.random.default_rng(100 + seed)), seed=seed)
            if res["verdict"] in ("NET_EDGE", "GROSS_EDGE_BELOW_COST", "NEGATIVE_EDGE"):
                false_pos += 1
        self.assertLessEqual(false_pos, 3, f"too many false edges: {false_pos}/20")   # nominal rate ~10% (two-sided gate), allow slack

    def test_planted_gross_edge_below_cost_is_detected_as_such(self) -> None:
        found = 0
        for seed in range(10):
            res, _, _ = self._verdict(make_rows(np.random.default_rng(200 + seed), edge=0.12, fr=0.2, bursts=250), seed=seed)
            if res["verdict"] == "GROSS_EDGE_BELOW_COST":
                found += 1
            self.assertLess(res["mean_net"], 0.0)
        self.assertGreaterEqual(found, 7, f"edge detected in only {found}/10 runs")

    def test_planted_net_edge(self) -> None:
        res, _, _ = self._verdict(make_rows(np.random.default_rng(7), edge=0.45, fr=0.1, bursts=250))
        self.assertEqual(res["verdict"], "NET_EDGE")

    def test_inverse_signal_is_negative_edge(self) -> None:
        res, _, _ = self._verdict(make_rows(np.random.default_rng(8), edge=-0.35, fr=0.1, bursts=250))
        self.assertEqual(res["verdict"], "NEGATIVE_EDGE")

    def test_small_sample_is_insufficient(self) -> None:
        res, _, _ = self._verdict(make_rows(np.random.default_rng(9), bursts=3, n_sym=1))
        self.assertEqual(res["verdict"], "INSUFFICIENT_SAMPLE")


class TestMembers(unittest.TestCase):
    def test_alpha_member_found_dead_member_flagged_noise_members_clean(self) -> None:
        rows = make_rows(np.random.default_rng(11), bursts=300, alpha_member="a", alpha_strength=0.6, edge=0.0)
        S = D.build_signal_set(rows, (3,), MEMBERS)
        rep = D.analyze(S, (3,), 100, 1)
        mem = rep["horizons"]["3"]["members"]
        self.assertEqual(mem["a"]["status"], "ALPHA_CONTRIBUTOR")
        self.assertEqual(mem["d"]["status"], "DEAD_MEMBER")
        # excess is relative to the ensemble mean, so peers of a strong member may read negative; their absolute value must not
        for m in ("b", "c"):
            self.assertLess(mem[m]["z_raw"], 2.5)
        self.assertGreater(mem["a"]["z_raw"], mem["b"]["z_raw"])

    def test_no_false_labels_when_nothing_is_planted(self) -> None:
        flagged = 0
        for seed in range(15):
            S = D.build_signal_set(make_rows(np.random.default_rng(300 + seed), bursts=200, horizons=(3, 6)), (3, 6), MEMBERS)
            rep = D.analyze(S, (3, 6), 50, seed)
            for h in ("3", "6"):
                flagged += sum(1 for s in rep["horizons"][h]["members"].values() if s["status"] in ("ALPHA_CONTRIBUTOR", "TOXIC_DRAG"))
        self.assertLessEqual(flagged, 1, f"{flagged} spurious member labels across 15 zero-edge runs")

    def test_in_sample_only_alpha_is_not_confirmed(self) -> None:
        rows = make_rows(np.random.default_rng(12), bursts=300, alpha_member="a", alpha_strength=0.6, alpha_only_is=True)
        S = D.build_signal_set(rows, (3,), MEMBERS)
        rep = D.analyze(S, (3,), 50, 1)
        self.assertEqual(rep["horizons"]["3"]["members"]["a"]["status"], "IN_SAMPLE_ONLY_UNCONFIRMED")


class TestOutputs(unittest.TestCase):
    def test_render_and_records_csv(self) -> None:
        rows = make_rows(np.random.default_rng(13), bursts=40)
        for r in rows:
            r["bar_time_broker"] = r["entry_utc"] = "2026-01-01T00:00:00"; r["atr"] = 0.001
        S = D.build_signal_set(rows, (3,), MEMBERS)
        rep = D.analyze(S, (3,), 30, 1)
        md = D.render_markdown(rep, {"generated_at": "x", "oos_start": "y", "broker_tz": "us_dst", "week_open_hist": {0: 3}})
        self.assertIn("Gross edge vs null vs cost", md)
        self.assertIn("Per-member attribution", md)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "r.csv"
            D.write_records_csv(rows, (3,), p)
            lines = p.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), len(rows) + 1)
            self.assertIn("move_3", lines[0])


def _synthetic_h1(path_dir: Path, sym: str = "EURUSD", n: int = 900, ar: float = 0.25, seed: int = 4) -> None:
    import pandas as pd
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-11-03 00:00", periods=n * 2, freq="h")
    idx = idx[idx.dayofweek < 5][:n]
    vol = 0.0004 * np.exp(0.3 * np.sin(np.arange(n) / 300.0))
    r = np.zeros(n)
    for t in range(1, n):
        r[t] = ar * r[t - 1] + rng.normal() * vol[t]
    close = 1.10 + np.cumsum(r)
    open_ = np.concatenate([[1.10], close[:-1]])
    rg = np.abs(rng.normal(0, 0.5, n)) * vol
    spread = np.round(np.abs(rng.normal(0.2, 0.1, n)), 2)
    spread[rng.random(n) < 0.05] = 9.0          # spikes above the spread limit exercise the gating
    pd.DataFrame({"time": idx, "open": open_, "high": np.maximum(open_, close) + rg, "low": np.minimum(open_, close) - rg,
                  "close": close, "volume": rng.integers(100, 2000, n), "spread_pips": spread}).to_csv(path_dir / f"{sym}_H1.csv", index=False)


class TestPipelineEquivalence(unittest.TestCase):
    def test_signal_set_identical_to_replay_pipeline(self) -> None:
        try:
            from backtest.replay_backtest import Replay, load_data
        except Exception as exc:                                  # pragma: no cover
            self.skipTest(f"replay_backtest not importable: {exc}")
        import pandas as pd
        with tempfile.TemporaryDirectory() as td:
            _synthetic_h1(Path(td))
            data = D.load_replay_csvs(td)
            rows = D.collect_signals(data, horizons=(3,), oos_fraction=0.3, warmup=200, commission_per_lot=7.0,
                                     default_spread_pips=1.0, broker_tz="us_dst", progress=False)
            df = data["EURUSD"]
            pos = {t: i for i, t in enumerate(df.index)}
            diag = {pos[pd.Timestamp(r["bar_time_broker"])] - 1 for r in rows}
            args = argparse.Namespace(seed=1, balance=1000.0, commission_per_lot=7.0, warmup=200, legacy_basket=False,
                                      cache_dir="none", signal_mode="real", regimes="", default_spread_pips=1.0, path_order="ohlc")
            rp = Replay(load_data(td, ["EURUSD"], 1.0), args)
            passed = {int(k) for k in rp._signals_for("EURUSD")["passed"].keys()}
            lim = len(df) - 3 - 2
            self.assertGreater(len(diag), 5, "synthetic data produced too few signals to be a meaningful check")
            self.assertEqual(diag, {i for i in passed if i <= lim})

    def test_main_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ddir = Path(td) / "data"; ddir.mkdir()
            _synthetic_h1(ddir)
            out = Path(td) / "out" / "d.md"
            rc = D.main(["--data-dir", str(ddir), "--horizons", "3,6", "--permutations", "40", "--out", str(out)])
            self.assertEqual(rc, 0)
            self.assertTrue(out.exists() and out.with_suffix(".json").exists() and (out.parent / "d_records.csv").exists())


if __name__ == "__main__":
    unittest.main()
