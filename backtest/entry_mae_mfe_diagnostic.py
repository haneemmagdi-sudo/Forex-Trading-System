#!/usr/bin/env python
"""
backtest/entry_mae_mfe_diagnostic.py   (v2)
===========================================
Does the base entry signal carry a *directional* edge, and is it larger than costs?
Read-only diagnostic on the exact `data/replay/*_H1.csv` data and the exact live
signal pipeline (TechnicalIndicators -> FSMEngine -> VotingEngine -> H4 filter).

What changed versus v1 (each one was a measured defect):
  1. Broker-time -> UTC conversion before bucketing into sessions (the CSV is in
     broker server time, GMT+2/+3, not UTC).
  2. A null reference. Zero-edge entries do NOT sit at Edge Ratio 1.0 once costs are
     charged, so the 4 quadrants alone cannot separate "no edge" from "edge below cost".
     Real direction labels are compared with circularly-shifted labels (same per-symbol
     BUY/SELL mix and run lengths, alignment with price destroyed).
  3. Overlap-robust inference. ~90% of signals sit within 12 bars of the previous one,
     so naive N / t-stat / z are inflated. All t-stats here are cluster-robust over
     time blocks (shared by every symbol), and the effective sample is the cluster count.
  4. Multiplicity control for member and bucket labels (Bonferroni) + IS/OOS sign agreement.
  5. Gross-of-cost t-stat, so costs cannot hide or fake an edge.
  6. `entry_records.csv` is written, so everything can be re-analysed offline.

Fixed-horizon exits are used on purpose: this tool answers the ENTRY question only.
Exit behaviour (baskets, grid, SL/TP) is analysed by backtest/replay_trade_anatomy.py.

Usage:
  python backtest/entry_mae_mfe_diagnostic.py --data-dir data/replay --out <dir>/entry_diag.md
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import NormalDist
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(ROOT, "backend"), ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except Exception:
    pass


VOTING_MEMBERS: Tuple[str, ...] = ("ema", "ha", "macd", "rsi", "adx", "ichi", "smc", "momentum", "st")
EPOCH = datetime(1970, 1, 1)


# ══════════════════════════════════════════════════════════════════════
# Time handling
# ══════════════════════════════════════════════════════════════════════
def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th (1-based) given weekday (Mon=0..Sun=6) of a month; n=-1 -> last."""
    if n > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    nxt = date(year + (month == 12), (month % 12) + 1, 1)
    d = nxt - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def broker_utc_offset_hours(ts: datetime, mode: str = "us_dst") -> int:
    """
    Broker server offset from UTC, in hours, at broker-local time `ts`.
      us_dst   : +2 in winter, +3 from 2nd Sunday of March to 1st Sunday of November
                 (typical MT5 'New York close' servers, e.g. IC Markets)
      eu_dst   : +2 winter, +3 from last Sunday of March to last Sunday of October
      fixed:N  : constant N hours
      none     : timestamps already UTC
    FX is closed on Sunday during the switch, so date-level resolution is enough.
    """
    m = mode.strip().lower()
    if m == "none":
        return 0
    if m.startswith("fixed:"):
        return int(m.split(":", 1)[1])
    d = ts.date()
    if m == "us_dst":
        start, end = _nth_weekday(d.year, 3, 6, 2), _nth_weekday(d.year, 11, 6, 1)
    elif m == "eu_dst":
        start, end = _nth_weekday(d.year, 3, 6, -1), _nth_weekday(d.year, 10, 6, -1)
    else:
        raise ValueError(f"unknown broker tz mode: {mode}")
    return 3 if start <= d < end else 2


def broker_to_utc(ts: datetime, mode: str = "us_dst") -> datetime:
    return ts - timedelta(hours=broker_utc_offset_hours(ts, mode))


def classify_utc_session(ts_utc: datetime) -> str:
    """Bucket a UTC timestamp into a Forex session."""
    h = ts_utc.hour
    if 12 <= h < 16:
        return "LONDON_NY_OVERLAP"
    if 7 <= h < 12:
        return "LONDON"
    if 16 <= h < 21:
        return "NEW_YORK"
    if 0 <= h < 7:
        return "ASIAN"
    return "ROLLOVER_OFF_HOURS"


def week_open_hour_histogram(index) -> Dict[int, int]:
    """Broker-clock hour of the first bar of each ISO week (sanity check of the tz assumption)."""
    out: Dict[int, int] = {}
    last = None
    for ts in index:
        key = ts.isocalendar()[:2]
        if key != last:
            out[ts.hour] = out.get(ts.hour, 0) + 1
            last = key
    return dict(sorted(out.items()))


# ══════════════════════════════════════════════════════════════════════
# Statistics (pure numpy; unit-testable)
# ══════════════════════════════════════════════════════════════════════
def percentile_sorted(sorted_vals: Sequence[float], pct: float) -> float:
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_vals[0])
    p = max(0.0, min(100.0, float(pct))) / 100.0
    idx = p * (n - 1)
    lo = int(math.floor(idx))
    hi = min(n - 1, lo + 1)
    frac = idx - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def compute_bar_excursion(*, direction: str, entry_price: float, forward_highs: Sequence[float],
                          forward_lows: Sequence[float], exit_close: float, atr: float,
                          spread_price: float = 0.0, commission_price: float = 0.0
                          ) -> Tuple[float, float, float, float]:
    """(mfe_atr, mae_atr, gross_atr, net_atr) for one signal, friction charged (v1-compatible)."""
    if atr <= 0.0 or not math.isfinite(atr) or not len(forward_highs) or not len(forward_lows):
        return 0.0, 0.0, 0.0, 0.0
    max_h = max(float(x) for x in forward_highs)
    min_l = min(float(x) for x in forward_lows)
    friction = max(0.0, float(spread_price)) + max(0.0, float(commission_price))
    if direction == "BUY":
        raw_mfe, raw_mae, gross = max(0.0, max_h - entry_price), max(0.0, entry_price - min_l), float(exit_close) - entry_price
    else:
        raw_mfe, raw_mae, gross = max(0.0, entry_price - min_l), max(0.0, max_h - entry_price), entry_price - float(exit_close)
    return (max(0.0, raw_mfe - friction) / atr, (raw_mae + friction) / atr, gross / atr, (gross - friction) / atr)


def classify_quadrant(edge_ratio: float, profit_factor: float) -> Tuple[str, str]:
    """LEGACY label (v1). Kept only for continuity: it is dominated by costs, see module docstring."""
    if edge_ratio > 1.0 and profit_factor > 1.0:
        return "Q1_COHERENT", "excursion edge and profitable"
    if edge_ratio > 1.0:
        return "Q2_BROKEN_EXIT", "excursion edge but unprofitable at this fixed horizon"
    if profit_factor > 1.0:
        return "Q3_FRAGILE_SURVIVAL", "profitable without excursion edge"
    return "Q4_BROKEN_ENTRY", "no excursion edge net of costs"


def cluster_mean_t(x: np.ndarray, clusters: np.ndarray) -> Tuple[float, int]:
    """
    t-statistic of mean(x) with cluster-robust SE (one-way clustering, G/(G-1) correction).
    Returns (t, number_of_clusters). Overlapping/clustered observations no longer inflate t.
    """
    x = np.asarray(x, dtype=float)
    n = x.size
    if n < 2:
        return 0.0, int(min(n, 1))
    _, inv = np.unique(np.asarray(clusters), return_inverse=True)
    g = int(inv.max()) + 1
    if g < 2:
        return 0.0, g
    m = float(x.mean())
    resid_sum = np.bincount(inv, weights=x - m)
    var = (g / (g - 1.0)) * float(np.sum(resid_sum ** 2)) / (n * n)
    se = math.sqrt(var) if var > 0 else 0.0
    return (m / se if se > 1e-15 else 0.0), g


def pf_from_net(net: np.ndarray) -> float:
    pos = float(net[net > 0].sum())
    neg = float(-net[net < 0].sum())
    if neg <= 1e-12:
        return 99.0 if pos > 0 else 0.0
    return pos / neg


def assigned_stats(up: np.ndarray, dn: np.ndarray, move: np.ndarray, fr: np.ndarray, s: np.ndarray) -> Dict[str, float]:
    """
    Statistics for a direction assignment s in {+1 BUY, -1 SELL} (ATR units).
    up = (max_high-entry)/atr, dn = (entry-min_low)/atr, move = (exit-entry)/atr (BUY coordinates),
    fr = friction/atr. MFE/MAE are net of friction exactly like v1.
    """
    n = move.size
    if n == 0:
        return {"n": 0}
    gross = s * move
    net = gross - fr
    mfe = np.maximum(0.0, np.where(s > 0, up, dn) - fr)
    mae = np.where(s > 0, dn, up) + fr
    sum_mae = float(mae.sum())
    return {
        "n": int(n),
        "mean_gross": float(gross.mean()),
        "mean_net": float(net.mean()),
        "mean_friction": float(fr.mean()),
        "edge_ratio": float(mfe.sum() / sum_mae) if sum_mae > 1e-12 else 0.0,
        "profit_factor": pf_from_net(net),
        "win_rate_pct": float((net > 0).mean() * 100.0),
    }


# ══════════════════════════════════════════════════════════════════════
# Signal container
# ══════════════════════════════════════════════════════════════════════
@dataclass
class SignalSet:
    symbol: np.ndarray        # object, sorted by (symbol, time)
    hours: np.ndarray         # UTC epoch hours of the entry bar
    is_oos: np.ndarray        # bool
    regime: np.ndarray        # object
    session: np.ndarray       # object (UTC sessions)
    sign: np.ndarray          # +1 BUY / -1 SELL (the live signal direction)
    confidence: np.ndarray
    votes: np.ndarray         # (N, M) +1/-1/0, NaN when the member did not report
    members: Tuple[str, ...]
    exc: Dict[int, Dict[str, np.ndarray]]   # horizon -> {up, dn, move, fr}

    @property
    def n(self) -> int:
        return int(self.sign.size)

    def clusters(self, h: int) -> np.ndarray:
        block = max(24.0, 2.0 * h)
        return np.floor(self.hours / block).astype(np.int64)

    def subset(self, mask: np.ndarray) -> "SignalSet":
        return SignalSet(self.symbol[mask], self.hours[mask], self.is_oos[mask], self.regime[mask],
                         self.session[mask], self.sign[mask], self.confidence[mask], self.votes[mask],
                         self.members, {h: {k: v[mask] for k, v in d.items()} for h, d in self.exc.items()})


def build_signal_set(rows: Sequence[Mapping[str, Any]], horizons: Sequence[int],
                     members: Sequence[str] = VOTING_MEMBERS) -> SignalSet:
    """rows: one dict per signal (see collect_signals). Sorted by (symbol, time)."""
    rows = sorted(rows, key=lambda r: (r["symbol"], r["hours"]))
    n = len(rows)
    votes = np.full((n, len(members)), np.nan)
    for i, r in enumerate(rows):
        for j, m in enumerate(members):
            if m in r["votes"]:
                votes[i, j] = r["votes"][m]
    exc = {h: {k: np.array([r["exc"][h][k] for r in rows], dtype=float) for k in ("up", "dn", "move", "fr")} for h in horizons}
    return SignalSet(
        symbol=np.array([r["symbol"] for r in rows], dtype=object),
        hours=np.array([r["hours"] for r in rows], dtype=float),
        is_oos=np.array([bool(r["is_oos"]) for r in rows]),
        regime=np.array([r["regime"] for r in rows], dtype=object),
        session=np.array([r["session"] for r in rows], dtype=object),
        sign=np.array([1.0 if r["direction"] == "BUY" else -1.0 for r in rows]),
        confidence=np.array([r["confidence"] for r in rows], dtype=float),
        votes=votes, members=tuple(members), exc=exc)


# ══════════════════════════════════════════════════════════════════════
# Null reference: circular shift of direction labels within each symbol
# ══════════════════════════════════════════════════════════════════════
def _symbol_slices(symbol: np.ndarray) -> List[slice]:
    out, start = [], 0
    for i in range(1, symbol.size + 1):
        if i == symbol.size or symbol[i] != symbol[start]:
            out.append(slice(start, i))
            start = i
    return out


def shifted_sign_matrix(S: SignalSet, k: int, rng: np.random.Generator) -> np.ndarray:
    """(k, N) int8: per-symbol circular shifts of the real signs (keeps BUY/SELL mix and run structure)."""
    out = np.empty((k, S.n), dtype=np.int8)
    base = S.sign.astype(np.int8)
    for sl in _symbol_slices(S.symbol):
        seg = base[sl]
        m = seg.size
        if m < 2:
            out[:, sl] = seg[None, :]
            continue
        lo = max(1, m // 10)
        hi = m - lo
        shifts = rng.integers(lo, hi + 1, size=k) if hi >= lo else rng.integers(1, m, size=k)
        idx = (np.arange(m)[None, :] - shifts[:, None]) % m
        out[:, sl] = seg[idx]
    return out


def null_distribution(S: SignalSet, h: int, masks: Mapping[str, np.ndarray], sign_mat: np.ndarray) -> Dict[str, Dict[str, np.ndarray]]:
    """Null draws of mean_gross for every mask, plus edge/PF for the 'all' mask."""
    e = S.exc[h]
    out: Dict[str, Dict[str, np.ndarray]] = {}
    for name, mk in masks.items():
        cnt = int(mk.sum())
        if cnt == 0:
            out[name] = {"mean_gross": np.zeros(0)}
            continue
        out[name] = {"mean_gross": (sign_mat[:, mk].astype(float) @ e["move"][mk]) / cnt}
    mk = masks["all"]
    up, dn, mv, fr = e["up"][mk], e["dn"][mk], e["move"][mk], e["fr"][mk]
    edges, pfs = [], []
    for s in sign_mat[:, mk].astype(float):
        net = s * mv - fr
        mfe = np.maximum(0.0, np.where(s > 0, up, dn) - fr)
        mae = np.where(s > 0, dn, up) + fr
        edges.append(mfe.sum() / max(mae.sum(), 1e-12))
        pfs.append(pf_from_net(net))
    out["all"]["edge_ratio"] = np.array(edges)
    out["all"]["profit_factor"] = np.array(pfs)
    return out


def verdict_from(n_clusters: int, t_gross: float, p_greater: float, mean_net: float, t_net: float) -> str:
    if n_clusters < 30:
        return "INSUFFICIENT_SAMPLE"
    if t_gross >= 2.0 and p_greater <= 0.05:
        return "NET_EDGE" if (mean_net > 0 and t_net >= 2.0) else "GROSS_EDGE_BELOW_COST"
    if t_gross <= -2.0 and p_greater >= 0.95:
        return "NEGATIVE_EDGE"
    return "NO_DEMONSTRATED_EDGE"


# ══════════════════════════════════════════════════════════════════════
# Analyses
# ══════════════════════════════════════════════════════════════════════
def analyze_horizon(S: SignalSet, h: int, null: Mapping[str, Mapping[str, np.ndarray]]) -> Dict[str, Any]:
    e = S.exc[h]
    cl = S.clusters(h)
    res: Dict[str, Any] = {}
    for name, mk in (("all", np.ones(S.n, bool)), ("in_sample", ~S.is_oos), ("out_of_sample", S.is_oos)):
        if int(mk.sum()) == 0:
            res[name] = {"n": 0}
            continue
        st = assigned_stats(e["up"][mk], e["dn"][mk], e["move"][mk], e["fr"][mk], S.sign[mk])
        gross = S.sign[mk] * e["move"][mk]
        t_g, g = cluster_mean_t(gross, cl[mk])
        t_n, _ = cluster_mean_t(gross - e["fr"][mk], cl[mk])
        nd = null[name]["mean_gross"]
        if nd.size:
            p_greater = float((1 + np.sum(nd >= st["mean_gross"])) / (nd.size + 1))
            pct = float(np.mean(nd < st["mean_gross"]) * 100.0)
            nd_mean, nd_sd = float(nd.mean()), float(nd.std(ddof=1)) if nd.size > 1 else 0.0
        else:
            p_greater, pct, nd_mean, nd_sd = 1.0, 50.0, 0.0, 0.0
        st.update({
            "n_clusters": g,
            "t_gross_cluster": round(t_g, 2),
            "t_net_cluster": round(t_n, 2),
            "null_mean_gross": nd_mean, "null_sd_gross": nd_sd,
            "null_percentile": round(pct, 1), "p_greater": round(p_greater, 4),
            "verdict": verdict_from(g, t_g, p_greater, st["mean_net"], t_n),
        })
        q, _ = classify_quadrant(st["edge_ratio"], st["profit_factor"])
        st["legacy_quadrant"] = q
        if name == "all":
            for k in ("edge_ratio", "profit_factor"):
                arr = null["all"].get(k)
                if arr is not None and arr.size:
                    st[f"null_median_{k}"] = float(np.median(arr))
                    st[f"{k}_null_percentile"] = round(float(np.mean(arr < st[k]) * 100.0), 1)
        res[name] = {k: (round(v, 5) if isinstance(v, float) else v) for k, v in st.items()}
    return res


def bucket_table(S: SignalSet, h: int, key: np.ndarray, z_crit: float) -> Dict[str, Dict[str, Any]]:
    e = S.exc[h]
    cl = S.clusters(h)
    gross_all = S.sign * e["move"]
    out: Dict[str, Dict[str, Any]] = {}
    for k in sorted({str(x) for x in key}):
        mk = key == k
        n = int(mk.sum())
        t_all, g = cluster_mean_t(gross_all[mk], cl[mk])
        row: Dict[str, Any] = {"n": n, "n_clusters": g, "mean_gross": round(float(gross_all[mk].mean()), 4),
                               "mean_net": round(float((gross_all[mk] - e["fr"][mk]).mean()), 4),
                               "t_gross_cluster": round(t_all, 2)}
        for nm, sub in (("is", mk & ~S.is_oos), ("oos", mk & S.is_oos)):
            if sub.sum() >= 5:
                t_s, g_s = cluster_mean_t(gross_all[sub], cl[sub])
                row[f"{nm}_mean_gross"], row[f"{nm}_t"], row[f"{nm}_clusters"] = round(float(gross_all[sub].mean()), 4), round(t_s, 2), g_s
            else:
                row[f"{nm}_mean_gross"], row[f"{nm}_t"], row[f"{nm}_clusters"] = None, None, 0
        same_sign = (row["is_mean_gross"] is not None and row["oos_mean_gross"] is not None
                     and row["is_mean_gross"] * row["oos_mean_gross"] > 0
                     and row["is_t"] is not None and abs(row["is_t"]) >= 1.0 and abs(row["oos_t"]) >= 1.0)
        if g < 30:
            row["flag"] = "LOW_SAMPLE"
        elif abs(t_all) >= z_crit and same_sign:
            row["flag"] = "SURVIVES_CORRECTION_POSITIVE" if t_all > 0 else "SURVIVES_CORRECTION_NEGATIVE"
        elif abs(t_all) >= 1.96:
            row["flag"] = "NOMINAL_ONLY"
        else:
            row["flag"] = "NO_EVIDENCE"
        out[k] = row
    return out


def bonferroni_z(n_tests: int, alpha: float = 0.05) -> float:
    n_tests = max(1, int(n_tests))
    return NormalDist().inv_cdf(1.0 - alpha / (2.0 * n_tests))


def member_attribution(S: SignalSet, h: int, z_crit: float) -> Dict[str, Dict[str, Any]]:
    """
    Beta-removed attribution: score_m = vote_m * move - friction*|vote_m|; excess = score_m - mean(score of the
    members that voted non-neutrally in that signal). z is cluster-robust. A label requires the Bonferroni
    threshold AND the same sign in IS and OOS.
    """
    e = S.exc[h]
    cl = S.clusters(h)
    V = S.votes
    active = np.isfinite(V) & (np.abs(np.nan_to_num(V)) > 1e-9)
    score = np.where(active, np.nan_to_num(V) * e["move"][:, None] - e["fr"][:, None] * np.abs(np.nan_to_num(V)), 0.0)
    n_act = active.sum(axis=1)
    mean_act = np.divide(score.sum(axis=1), np.maximum(n_act, 1))
    excess = np.where(active, score - mean_act[:, None], 0.0)
    sig = S.sign
    out: Dict[str, Dict[str, Any]] = {}
    for j, m in enumerate(S.members):
        mk = active[:, j]
        cnt = int(mk.sum())
        reported = int(np.isfinite(V[:, j]).sum())
        share = cnt / S.n if S.n else 0.0
        if cnt == 0:
            out[m] = {"n_active": 0, "active_share_pct": 0.0, "status": "DEAD_MEMBER" if reported else "NO_DATA"}
            continue
        t_all, g = cluster_mean_t(excess[mk, j], cl[mk])
        t_raw, _ = cluster_mean_t(score[mk, j], cl[mk])
        t_is, _ = cluster_mean_t(excess[mk & ~S.is_oos, j], cl[mk & ~S.is_oos]) if (mk & ~S.is_oos).sum() > 2 else (0.0, 0)
        t_oos, _ = cluster_mean_t(excess[mk & S.is_oos, j], cl[mk & S.is_oos]) if (mk & S.is_oos).sum() > 2 else (0.0, 0)
        agree = mk & (V[:, j] * sig > 0.5)
        oppose = mk & (V[:, j] * sig < -0.5)
        gross = sig * e["move"] - e["fr"]
        if share < 0.02 or cnt < 100:
            status = "LOW_SAMPLE_OR_RARE_VOTER"
        elif g < 30:
            status = "LOW_SAMPLE"
        elif t_all >= z_crit and t_is >= 1.0 and t_oos >= 1.0:
            status = "ALPHA_CONTRIBUTOR"
        elif t_all <= -z_crit and t_is <= -1.0 and t_oos <= -1.0:
            status = "TOXIC_DRAG"
        elif abs(t_all) >= z_crit:
            status = "IN_SAMPLE_ONLY_UNCONFIRMED"      # passes the corrected threshold overall but OOS does not support it
        elif abs(t_all) >= 1.96:
            status = "SUGGESTIVE_UNCONFIRMED"
        else:
            status = "NO_EVIDENCE"
        out[m] = {
            "n_active": cnt, "active_share_pct": round(share * 100.0, 1), "n_clusters": g,
            "mean_excess_atr": round(float(excess[mk, j].mean()), 5),
            "mean_raw_atr": round(float(score[mk, j].mean()), 5), "z_raw": round(t_raw, 2),
            "z_all": round(t_all, 2), "z_is": round(t_is, 2), "z_oos": round(t_oos, 2),
            "agree_n": int(agree.sum()), "agree_mean_net": round(float(gross[agree].mean()), 4) if agree.any() else None,
            "oppose_n": int(oppose.sum()), "oppose_mean_net": round(float(gross[oppose].mean()), 4) if oppose.any() else None,
            "status": status,
        }
    return out


def summarize_excursions(records: Sequence[Any]) -> Dict[str, Any]:
    """v1-compatible helper (records with mfe_atr/mae_atr/realized_*_atr). Descriptive only."""
    n = len(records)
    if n == 0:
        return {"n": 0}
    mfes = np.array([r.mfe_atr for r in records]); maes = np.array([r.mae_atr for r in records])
    nets = np.array([r.realized_net_atr for r in records]); grs = np.array([r.realized_gross_atr for r in records])
    edge = float(mfes.sum() / maes.sum()) if maes.sum() > 1e-12 else 0.0
    pf = pf_from_net(nets)
    q, v = classify_quadrant(edge, pf)
    effs = [min(1.0, r.realized_net_atr / r.mfe_atr) for r in records if r.realized_net_atr > 0 and r.mfe_atr > 1e-9]
    return {"n": n, "edge_ratio": round(edge, 4), "profit_factor": round(pf, 4), "mean_net_atr": round(float(nets.mean()), 4),
            "mean_gross_atr": round(float(grs.mean()), 4), "mfe_efficiency_pct": round(sum(effs) / len(effs) * 100, 2) if effs else 0.0,
            "sl_p95_mae_atr": round(percentile_sorted(sorted(maes.tolist()), 95), 3),
            "tp_p75_mfe_atr": round(percentile_sorted(sorted(mfes.tolist()), 75), 3),
            "quadrant": q, "verdict": v, "sample_reliable": n >= 30}


# ══════════════════════════════════════════════════════════════════════
# Signal collection: the LIVE pipeline (identical gating to Replay._pipeline)
# ══════════════════════════════════════════════════════════════════════
def _vote_to_float(vote: str) -> float:
    v = str(vote).upper()
    return 1.0 if v == "BUY" else (-1.0 if v == "SELL" else 0.0)


def collect_signals(data: Dict[str, Any], *, horizons: Sequence[int], oos_fraction: float, warmup: int,
                    commission_per_lot: float, default_spread_pips: float, broker_tz: str,
                    progress: bool = True) -> List[Dict[str, Any]]:
    import pandas as pd
    from backtest.replay_backtest import Replay, _pip_size, pip_value_usd
    from config import STRATEGY
    from core.fsm_engine import FSMEngine
    from core.indicators import TechnicalIndicators
    from core.voting_engine import VotingEngine

    ind, voting = TechnicalIndicators(), VotingEngine()
    max_h = max(horizons)
    all_ts = sorted({ts for df in data.values() for ts in df.index})
    split_idx = int(len(all_ts) * (1.0 - oos_fraction))
    oos_start = all_ts[min(max(split_idx, 0), len(all_ts) - 1)] if all_ts else None
    last_prices = {s: float(df["close"].iloc[-1]) for s, df in data.items() if len(df) > 0}
    rows: List[Dict[str, Any]] = []

    for sym, df in sorted(data.items()):
        if len(df) <= warmup + max_h + 2:
            continue
        fsm_eng = FSMEngine()
        h4_info = Replay._build_h4(df)
        pip = _pip_size(sym)
        pv_usd = pip_value_usd(sym, float(df["close"].median()), last_prices)
        comm_price = ((commission_per_lot / pv_usd) if pv_usd > 1e-9 else 0.7) * pip
        spread_limit = STRATEGY.get("symbol_spread_limits", {}).get(sym, STRATEGY.get("max_spread_pips", 4.0))
        spread_col = df["spread_pips"].to_numpy(dtype=float) if "spread_pips" in df.columns else None
        n_bars = len(df)
        for i in range(warmup - 1, n_bars - max_h - 1):
            if progress and (i - warmup) % 1000 == 0:
                print(f"  [{sym}] bar {i}/{n_bars}  signals so far: {len(rows)}", file=sys.stderr, flush=True)
            sp = float(spread_col[i]) if spread_col is not None and math.isfinite(spread_col[i]) else default_spread_pips
            if sp > spread_limit:
                continue
            win = df.iloc[max(0, i - 199): i + 1][["open", "high", "low", "close", "volume"]]
            iv = ind.calculate(win, sp)
            if not iv.is_valid() or iv.atr <= 0.0:
                continue
            fsm = fsm_eng.detect(iv)
            vt = voting.vote(iv, fsm)
            if not (vt.signal_strong and fsm.trade_allowed) or vt.direction not in ("BUY", "SELL"):
                continue
            b = h4_info["bin_of"][i]
            full_h4 = h4_info["h4"].loc[h4_info["h4"].index < b]
            part = df.iloc[h4_info["first_pos"][b]: i + 1]
            cur_h4 = pd.DataFrame([{"open": part["open"].iloc[0], "high": part["high"].max(), "low": part["low"].min(),
                                    "close": part["close"].iloc[-1], "volume": part["volume"].sum()}], index=[b])
            h4_frame = pd.concat([full_h4.tail(59), cur_h4])
            if len(h4_frame) < 55:
                continue
            iv_h4 = ind.calculate(h4_frame, 0)
            if not iv_h4.is_valid():
                continue
            if not ((vt.direction == "BUY" and iv_h4.close > iv_h4.ema) or (vt.direction == "SELL" and iv_h4.close < iv_h4.ema)):
                continue

            entry_idx = i + 1
            entry_price = float(df["open"].iloc[entry_idx])
            ts_broker = df.index[entry_idx].to_pydatetime()
            ts_utc = broker_to_utc(ts_broker, broker_tz)
            atr = float(iv.atr)
            fr = (sp * pip + comm_price) / atr
            exc: Dict[int, Dict[str, float]] = {}
            for h in horizons:
                fwd = df.iloc[entry_idx: entry_idx + h]
                exc[h] = {
                    "up": (float(fwd["high"].max()) - entry_price) / atr,
                    "dn": (entry_price - float(fwd["low"].min())) / atr,
                    "move": (float(fwd["close"].iloc[-1]) - entry_price) / atr,
                    "fr": fr,
                }
            rows.append({
                "symbol": sym, "bar_time_broker": ts_broker.isoformat(), "entry_utc": ts_utc.isoformat(),
                "hours": (ts_utc - EPOCH).total_seconds() / 3600.0,
                "session": classify_utc_session(ts_utc), "regime": fsm.regime.value, "direction": vt.direction,
                "confidence": float(vt.confidence), "atr": atr,
                "is_oos": bool(oos_start is not None and df.index[entry_idx] >= oos_start),
                "votes": {m: _vote_to_float(vt.votes[m].vote) for m in VOTING_MEMBERS if m in vt.votes},
                "exc": exc,
            })
    return rows


# ══════════════════════════════════════════════════════════════════════
# Orchestration + report
# ══════════════════════════════════════════════════════════════════════
def analyze(S: SignalSet, horizons: Sequence[int], permutations: int, seed: int) -> Dict[str, Any]:
    rng = np.random.default_rng(seed)
    sign_mat = shifted_sign_matrix(S, permutations, rng) if S.n else np.zeros((permutations, 0), dtype=np.int8)
    masks = {"all": np.ones(S.n, bool), "in_sample": ~S.is_oos, "out_of_sample": S.is_oos}
    n_members = sum(1 for j in range(len(S.members)) if np.isfinite(S.votes[:, j]).any()) if S.n else 0
    z_members = bonferroni_z(n_members * len(horizons))
    rep: Dict[str, Any] = {"n_signals": S.n, "permutations": permutations, "member_z_crit_bonferroni": round(z_members, 3), "horizons": {}}
    regime_k = sorted({str(x) for x in S.regime}); sess_k = sorted({str(x) for x in S.session}); sym_k = sorted({str(x) for x in S.symbol})
    z_bucket = bonferroni_z((len(regime_k) + len(sess_k) + len(sym_k)) * len(horizons))
    rep["bucket_z_crit_bonferroni"] = round(z_bucket, 3)
    for h in horizons:
        null = null_distribution(S, h, masks, sign_mat) if S.n else {k: {"mean_gross": np.zeros(0)} for k in masks}
        rep["horizons"][str(h)] = {
            **analyze_horizon(S, h, null),
            "by_regime": bucket_table(S, h, S.regime, z_bucket),
            "by_session": bucket_table(S, h, S.session, z_bucket),
            "by_symbol": bucket_table(S, h, S.symbol, z_bucket),
            "members": member_attribution(S, h, z_members),
        }
    return rep


def write_records_csv(rows: Sequence[Mapping[str, Any]], horizons: Sequence[int], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    head = ["symbol", "bar_time_broker", "entry_utc", "session", "regime", "direction", "confidence", "atr", "is_oos"]
    head += [f"vote_{m}" for m in VOTING_MEMBERS]
    for h in horizons:
        head += [f"up_{h}", f"dn_{h}", f"move_{h}", f"fr_{h}"]
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        for r in sorted(rows, key=lambda x: (x["symbol"], x["hours"])):
            line = [r["symbol"], r["bar_time_broker"], r["entry_utc"], r["session"], r["regime"], r["direction"],
                    round(r["confidence"], 3), r["atr"], int(r["is_oos"])]
            line += [r["votes"].get(m, "") for m in VOTING_MEMBERS]
            for h in horizons:
                e = r["exc"][h]
                line += [round(e["up"], 5), round(e["dn"], 5), round(e["move"], 5), round(e["fr"], 5)]
            w.writerow(line)


def _fmt(x: Any, spec: str = "") -> str:
    if x is None:
        return "-"
    return format(x, spec) if spec else str(x)


def render_markdown(rep: Dict[str, Any], meta: Mapping[str, Any]) -> str:
    L: List[str] = ["# Entry Signal Diagnostic v2 — gross edge vs null vs cost", ""]
    L += [f"- Generated (UTC): `{meta.get('generated_at')}`", f"- Signals (overlapping, descriptive N): `{rep['n_signals']}`",
          f"- OOS start (broker time): `{meta.get('oos_start')}`  | broker tz assumption: `{meta.get('broker_tz')}`",
          f"- Null: {rep['permutations']} per-symbol circular shifts of direction labels. Cluster-robust t uses time blocks of max(24h, 2h-horizon).",
          f"- Bonferroni |z| thresholds: members `{rep['member_z_crit_bonferroni']}`, buckets `{rep['bucket_z_crit_bonferroni']}`",
          f"- Week-open broker-hour histogram (expect one dominant hour; if not, check broker tz): `{meta.get('week_open_hist')}`", ""]
    L += ["## 1. Gross edge vs null vs cost (primary result)", "",
          "| H (bars) | Split | N | Clusters | Mean gross (ATR) | t gross | Null pct | p(>null) | Friction | Mean net | t net | Edge | PF | Verdict |",
          "|---:|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---|"]
    for h, hd in rep["horizons"].items():
        for sp in ("all", "in_sample", "out_of_sample"):
            s = hd.get(sp, {})
            if not s.get("n"):
                continue
            L.append(f"| {h} | {sp} | {s['n']} | {s['n_clusters']} | {s['mean_gross']:+.4f} | {s['t_gross_cluster']:+.2f} | {s['null_percentile']:.0f}% | "
                     f"{s['p_greater']:.3f} | {s['mean_friction']:.3f} | {s['mean_net']:+.4f} | {s['t_net_cluster']:+.2f} | "
                     f"{s['edge_ratio']:.3f} | {s['profit_factor']:.3f} | `{s['verdict']}` |")
    L += ["", "Reading guide: `NO_DEMONSTRATED_EDGE` = real directions are indistinguishable from shifted ones (entry shows no edge; "
          "tuning exits cannot create one). `GROSS_EDGE_BELOW_COST` = real edge exists but costs exceed it. `NET_EDGE` = tradable at this horizon. "
          "Legacy 4-quadrant labels are in the JSON only; they are dominated by costs.", ""]
    L += ["## 2. Null context for Edge Ratio / PF (all signals)", "", "| H | Edge | null median | Edge pct | PF | null median | PF pct |", "|---:|---:|---:|---:|---:|---:|---:|"]
    for h, hd in rep["horizons"].items():
        s = hd.get("all", {})
        if s.get("n"):
            L.append(f"| {h} | {s['edge_ratio']:.3f} | {_fmt(s.get('null_median_edge_ratio'), '.3f')} | {_fmt(s.get('edge_ratio_null_percentile'))}% | "
                     f"{s['profit_factor']:.3f} | {_fmt(s.get('null_median_profit_factor'), '.3f')} | {_fmt(s.get('profit_factor_null_percentile'))}% |")
    for title, key in (("3. By FSM regime", "by_regime"), ("4. By UTC session", "by_session"), ("5. By symbol", "by_symbol")):
        L += ["", f"## {title} (exploratory; flags are Bonferroni-corrected)", "",
              "| H | Bucket | N | Clusters | Gross | t | IS gross | OOS gross | Net | Flag |", "|---:|:---|---:|---:|---:|---:|---:|---:|---:|:---|"]
        for h, hd in rep["horizons"].items():
            for k, s in hd.get(key, {}).items():
                L.append(f"| {h} | `{k}` | {s['n']} | {s['n_clusters']} | {s['mean_gross']:+.4f} | {s['t_gross_cluster']:+.2f} | "
                         f"{_fmt(s['is_mean_gross'], '+.4f')} | {_fmt(s['oos_mean_gross'], '+.4f')} | {s['mean_net']:+.4f} | `{s['flag']}` |")
    L += ["", "## 6. Per-member attribution (beta-removed, cluster-robust, Bonferroni + IS/OOS agreement)", "",
          "| H | Member | Active N | Active % | Excess (ATR) | z all | z IS | z OOS | Raw (ATR) | z raw | Agree net | Oppose net | Status |", "|---:|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---|"]
    for h, hd in rep["horizons"].items():
        for m, s in hd.get("members", {}).items():
            if not s.get("n_active"):
                L.append(f"| {h} | `{m}` | 0 | 0 | - | - | - | - | - | - | - | - | `{s['status']}` |")
                continue
            L.append(f"| {h} | `{m}` | {s['n_active']} | {s['active_share_pct']} | {s['mean_excess_atr']:+.5f} | {s['z_all']:+.2f} | {s['z_is']:+.2f} | "
                     f"{s['z_oos']:+.2f} | {s['mean_raw_atr']:+.4f} | {s['z_raw']:+.2f} | {_fmt(s['agree_mean_net'], '+.4f')} | {_fmt(s['oppose_mean_net'], '+.4f')} | `{s['status']}` |")
    L += ["", "> `Excess` is RELATIVE to the ensemble average (zero-sum across members): when one member is truly informative the others "
          "look worse than average even if they are not harmful. `Raw`/`z raw` is the absolute value of following that member alone.", ""]
    L += ["> With 9 members x several horizons, a few |z|>1.5 labels are expected by chance. Only `ALPHA_CONTRIBUTOR` / `TOXIC_DRAG` "
          "(Bonferroni + |z|>=1 with the same sign in both IS and OOS) should be acted on; `SUGGESTIVE_UNCONFIRMED` is a lead to retest, not a finding.", ""]
    return "\n".join(L)


def load_replay_csvs(data_dir: str, symbols: Optional[Sequence[str]] = None, last_bars: int = 0) -> Dict[str, Any]:
    import pandas as pd
    out: Dict[str, Any] = {}
    d = Path(data_dir)
    if not d.exists():
        raise FileNotFoundError(f"Replay data directory not found: {data_dir}")
    want = {s.upper() for s in symbols} if symbols else None
    for csv_path in sorted(d.glob("*_H1.csv")):
        sym = csv_path.name.replace("_H1.csv", "").upper()
        if want and sym not in want:
            continue
        df = pd.read_csv(csv_path, parse_dates=["time"]).set_index("time").sort_index()
        df = df[~df.index.duplicated(keep="first")]
        if last_bars and len(df) > last_bars:
            df = df.iloc[-last_bars:]
        out[sym] = df
    if not out:
        raise FileNotFoundError(f"No matching *_H1.csv files found in {data_dir}")
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Entry signal diagnostic v2 (read-only)")
    ap.add_argument("--data-dir", default="data/replay")
    ap.add_argument("--symbols", default="", help="comma list; default all")
    ap.add_argument("--last-bars", type=int, default=0, help="use only the last N bars per symbol (smoke runs)")
    ap.add_argument("--horizons", default="3,6,12,24")
    ap.add_argument("--oos-fraction", type=float, default=0.30)
    ap.add_argument("--warmup", type=int, default=200)
    ap.add_argument("--commission-per-lot", type=float, default=7.0)
    ap.add_argument("--default-spread-pips", type=float, default=1.0)
    ap.add_argument("--broker-tz", default="us_dst", help="us_dst | eu_dst | fixed:N | none")
    ap.add_argument("--permutations", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=os.path.join(ROOT, "backtest", "out_diag", "entry_diag.md"))
    ap.add_argument("--json-out", default="")
    ap.add_argument("--records-out", default="")
    a = ap.parse_args(argv)

    horizons = tuple(int(x) for x in a.horizons.split(",") if x.strip())
    symbols = [s.strip() for s in a.symbols.split(",") if s.strip()] or None
    data = load_replay_csvs(a.data_dir, symbols, a.last_bars)
    rows = collect_signals(data, horizons=horizons, oos_fraction=a.oos_fraction, warmup=a.warmup,
                           commission_per_lot=a.commission_per_lot, default_spread_pips=a.default_spread_pips, broker_tz=a.broker_tz)
    if not rows:
        print("No signals collected.", file=sys.stderr)
        return 1
    S = build_signal_set(rows, horizons)
    rep = analyze(S, horizons, a.permutations, a.seed)

    all_ts = sorted({ts for df in data.values() for ts in df.index})
    oos_start = all_ts[min(max(int(len(all_ts) * (1 - a.oos_fraction)), 0), len(all_ts) - 1)]
    week_hist: Dict[int, int] = {}
    for df in data.values():
        for hr, c in week_open_hour_histogram(df.index).items():
            week_hist[hr] = week_hist.get(hr, 0) + c
    meta = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "oos_start": str(oos_start), "broker_tz": a.broker_tz,
            "week_open_hist": dict(sorted(week_hist.items()))}

    md = Path(a.out)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(render_markdown(rep, meta), encoding="utf-8")
    js = Path(a.json_out) if a.json_out else md.with_suffix(".json")
    js.write_text(json.dumps({"meta": meta, **rep}, indent=2, ensure_ascii=False, default=float), encoding="utf-8")
    rc = Path(a.records_out) if a.records_out else md.with_name(md.stem + "_records.csv")
    write_records_csv(rows, horizons, rc)
    print(f"[OK] {md}\n[OK] {js}\n[OK] {rc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
