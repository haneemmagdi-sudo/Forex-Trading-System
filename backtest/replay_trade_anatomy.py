#!/usr/bin/env python
"""
backtest/replay_trade_anatomy.py
================================
Where does the replay's money go?  Reads the `trades.csv` written by
`backtest/replay_backtest.py run` (real + control runs) and answers, on the ACTUAL basket/grid exits:

  * gross vs commission vs net, and PF before/after commission
  * P&L by exit reason, by basket lifetime, by number of layers, by regime, by symbol
  * how concentrated the losses are (worst 1/5/10 % of baskets)
  * give-back: how many losing baskets were once in profit (MFE in ATR), and how much of the favourable move winners keep
  * the real signal against its controls (random seeds / invert) under the SAME exit logic: if controls with random
    direction look the same as the real signal, exits/costs dominate and the entry adds nothing measurable.

Basket definition is identical to `replay_backtest.group_baskets` (broker stops stay per position; End_Of_Data and
Partial excluded), and the totals are reconciled against each run's report.json.

Read-only. Usage:
  python backtest/replay_trade_anatomy.py --data-dir data/replay \
      --run real=<dir> --run invert=<dir> --run random_s1=<dir> ... --out <dir>/anatomy.md
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(ROOT, "backend"), ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except Exception:
    pass

LIFETIME_EDGES = [0.0, 3.0, 6.0, 12.0, 24.0, 48.0, 120.0, float("inf")]
LIFETIME_LABELS = ["same_bar", "(0,3]h", "(3,6]h", "(6,12]h", "(12,24]h", "(24,48]h", "(48,120]h", ">120h"]


# ══════════════════════════════════════════════════════════════════════
# Loading and basket construction
# ══════════════════════════════════════════════════════════════════════
def _parse_time(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.astype(str).str.replace("+00:00", "", regex=False), format="ISO8601")


def load_trades(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["open_time"] = _parse_time(df["open_time"])
    df["close_time"] = _parse_time(df["close_time"])
    for c in ("gross", "commission", "net", "volume", "entry", "exit", "atr_pips"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def build_baskets(trades: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Same grouping as replay_backtest.group_baskets. Returns (baskets, info)."""
    real = trades[~trades["reason"].isin(["Partial", "End_Of_Data"])].copy()
    ended = trades[trades["reason"] == "End_Of_Data"]
    single_mask = real["reason"].str.startswith("Broker_SL")
    singles = real[single_mask].copy()
    singles["_key"] = singles.index.astype(str)
    grouped = real[~single_mask].copy()
    grouped["_key"] = grouped["symbol"] + "|" + grouped["close_time"].astype(str) + "|" + grouped["reason"]
    allp = pd.concat([singles, grouped]).sort_values(["open_time", "ticket"])
    rows = []
    for _, g in allp.groupby("_key", sort=False):
        first = g.iloc[0]                       # earliest layer
        rows.append({
            "symbol": first["symbol"], "reason": first["reason"], "direction": first["direction"],
            "open_time": g["open_time"].min(), "close_time": g["close_time"].max(), "n_layers": int(len(g)),
            "volume": float(g["volume"].sum()), "gross": float(g["gross"].sum()), "commission": float(g["commission"].sum()),
            "net": float(g["net"].sum()), "entry": float(first["entry"]), "exit": float(first["exit"]),
            "atr_pips": float(first["atr_pips"]) if pd.notna(first["atr_pips"]) else float("nan"),
            "regime": first["regime"] if ("regime" in g.columns and pd.notna(first["regime"]) and first["regime"]) else "UNKNOWN",
        })
    b = pd.DataFrame(rows)
    if b.empty:
        return b, {"end_of_data_n": int(len(ended)), "end_of_data_net": float(ended["net"].sum())}
    b["lifetime_h"] = (b["close_time"] - b["open_time"]).dt.total_seconds() / 3600.0
    b = b.sort_values("close_time").reset_index(drop=True)
    return b, {"end_of_data_n": int(len(ended)), "end_of_data_net": round(float(ended["net"].sum()), 2)}


def _pip(symbol: str) -> float:
    try:
        from backtest.replay_backtest import _pip_size
        return float(_pip_size(symbol))
    except Exception:
        s = symbol.upper()
        return 0.01 if ("JPY" in s or "XAU" in s) else 0.0001


def add_excursions(b: pd.DataFrame, data: Dict[str, pd.DataFrame]) -> pd.DataFrame:
    """MFE/MAE (ATR units) of the FIRST layer's entry over the basket's life, from H1 highs/lows. Inclusive of the exit bar,
    so both are slight upper bounds."""
    mfe, mae, move = [], [], []
    for r in b.itertuples():
        df = data.get(r.symbol)
        atr = r.atr_pips * _pip(r.symbol) if pd.notna(r.atr_pips) else float("nan")
        if df is None or not (atr > 0):
            mfe.append(np.nan); mae.append(np.nan); move.append(np.nan)
            continue
        seg = df.loc[r.open_time: r.close_time]
        if seg.empty:
            mfe.append(np.nan); mae.append(np.nan); move.append(np.nan)
            continue
        hi, lo = float(seg["high"].max()), float(seg["low"].min())
        if r.direction == "BUY":
            f, a, m = hi - r.entry, r.entry - lo, r.exit - r.entry
        else:
            f, a, m = r.entry - lo, hi - r.entry, r.entry - r.exit
        mfe.append(max(0.0, f, m) / atr); mae.append(max(0.0, a, -m) / atr); move.append(m / atr)
    out = b.copy()
    out["mfe_atr"], out["mae_atr"], out["move_atr"] = mfe, mae, move
    return out


# ══════════════════════════════════════════════════════════════════════
# Metrics
# ══════════════════════════════════════════════════════════════════════
def _pf(pos: float, neg: float) -> Optional[float]:
    return None if neg <= 1e-12 else round(pos / neg, 3)


def basket_stats(b: pd.DataFrame) -> Dict[str, Any]:
    n = len(b)
    if n == 0:
        return {"n": 0}
    net = b["net"].to_numpy(); pre = (b["net"] + b["commission"]).to_numpy()
    wins, losses = net[net > 0], net[net < 0]
    avg_win = float(wins.mean()) if wins.size else 0.0
    avg_loss = float(losses.mean()) if losses.size else 0.0
    payoff = (avg_win / abs(avg_loss)) if avg_loss else None
    return {
        "n": int(n), "win_rate": round(float((net > 0).mean()), 4), "avg_win": round(avg_win, 3), "avg_loss": round(avg_loss, 3),
        "payoff": None if payoff is None else round(payoff, 3),
        "breakeven_win_rate": None if payoff is None else round(1.0 / (1.0 + payoff), 4),
        "gross": round(float(b["gross"].sum()), 2), "commission": round(float(b["commission"].sum()), 2), "net": round(float(net.sum()), 2),
        "expectancy": round(float(net.mean()), 4),
        "pf_net": _pf(float(wins.sum()), float(-losses.sum())),
        "pf_before_commission": _pf(float(pre[pre > 0].sum()), float(-pre[pre < 0].sum())),
        "median_lifetime_h": round(float(b["lifetime_h"].median()), 2),
    }


def by_group(b: pd.DataFrame, key: pd.Series) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    total_net = float(b["net"].sum())
    for k, g in b.groupby(key, observed=True):
        st = basket_stats(g)
        st["share_of_net_pct"] = round(float(g["net"].sum() / total_net * 100.0), 1) if abs(total_net) > 1e-9 else None
        out[str(k)] = st
    return out


def lifetime_bucket(b: pd.DataFrame) -> pd.Series:
    life = b["lifetime_h"].to_numpy()
    idx = np.where(life <= 1e-9, 0, np.searchsorted(LIFETIME_EDGES, life, side="left"))
    idx = np.clip(idx, 0, len(LIFETIME_LABELS) - 1)
    return pd.Categorical([LIFETIME_LABELS[i] for i in idx], categories=LIFETIME_LABELS, ordered=True)


def loss_concentration(b: pd.DataFrame) -> Dict[str, Any]:
    net = np.sort(b["net"].to_numpy())
    n = net.size
    total_loss = float(-net[net < 0].sum())
    total_net = float(net.sum())
    out: Dict[str, Any] = {"total_loss": round(total_loss, 2), "total_net": round(total_net, 2)}
    for pct in (1, 5, 10):
        k = max(1, int(math.ceil(n * pct / 100.0)))
        worst = float(-net[:k][net[:k] < 0].sum())
        out[f"worst_{pct}pct"] = {"count": k, "loss": round(worst, 2),
                                  "share_of_total_loss_pct": round(worst / total_loss * 100.0, 1) if total_loss > 0 else None,
                                  "net_without_them": round(total_net + worst, 2)}
    return out


def give_back(b: pd.DataFrame) -> Dict[str, Any]:
    d = b.dropna(subset=["mfe_atr"])
    out: Dict[str, Any] = {"with_excursions": int(len(d))}
    if d.empty:
        return out
    los, win = d[d["net"] < 0], d[d["net"] > 0]
    out["losers_n"] = int(len(los))
    for thr in (0.5, 1.0, 2.0):
        out[f"losers_with_mfe_ge_{thr}atr_pct"] = round(float((los["mfe_atr"] >= thr).mean() * 100.0), 1) if len(los) else None
    out["losers_median_mfe_atr"] = round(float(los["mfe_atr"].median()), 3) if len(los) else None
    out["losers_median_mae_atr"] = round(float(los["mae_atr"].median()), 3) if len(los) else None
    out["winners_n"] = int(len(win))
    out["winners_median_mfe_atr"] = round(float(win["mfe_atr"].median()), 3) if len(win) else None
    if len(win):
        cap = (win["move_atr"] / win["mfe_atr"].replace(0, np.nan)).clip(0, 1)
        out["winners_median_capture_ratio"] = round(float(cap.median()), 3)
    return out


def reconcile(b: pd.DataFrame, report_path: Path) -> Dict[str, Any]:
    if not report_path.exists():
        return {"status": "NO_REPORT_JSON"}
    try:
        rep = json.loads(report_path.read_text(encoding="utf-8"))["all"]["baskets"]
    except Exception as exc:                                              # pragma: no cover
        return {"status": f"UNREADABLE_REPORT_JSON: {exc}"}
    ok = rep.get("n") == len(b) and abs(float(rep.get("net", 0.0)) - round(float(b["net"].sum()), 2)) < 0.05
    return {"status": "RECONCILED" if ok else "MISMATCH", "replay_n": rep.get("n"), "mine_n": int(len(b)),
            "replay_net": rep.get("net"), "mine_net": round(float(b["net"].sum()), 2)}


def split_oos(b: pd.DataFrame, cut: Optional[pd.Timestamp]) -> Tuple[pd.DataFrame, pd.DataFrame]:
    if cut is None:
        return b, b.iloc[0:0]
    return b[b["open_time"] < cut], b[b["open_time"] >= cut]


def compare_with_controls(primary: Dict[str, Any], controls: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    rnd = {k: v for k, v in controls.items() if k.lower().startswith("random")}
    out: Dict[str, Any] = {"n_random_controls": len(rnd)}
    if rnd:
        nets = np.array([v["net"] for v in rnd.values()], dtype=float)
        pfs = np.array([v["pf_net"] for v in rnd.values() if v.get("pf_net") is not None], dtype=float)
        out.update({"random_net_median": round(float(np.median(nets)), 2), "random_net_sd": round(float(nets.std(ddof=1)), 2) if nets.size > 1 else None,
                    "real_net_percentile_among_random": round(float(np.mean(nets < primary["net"]) * 100.0), 1),
                    "random_pf_median": round(float(np.median(pfs)), 3) if pfs.size else None})
        if nets.size > 1 and nets.std(ddof=1) > 1e-9:
            out["real_net_z_vs_random"] = round(float((primary["net"] - nets.mean()) / nets.std(ddof=1)), 2)
        out["random_commission_median"] = round(float(np.median([v["commission"] for v in rnd.values()])), 2)
    return out


# ══════════════════════════════════════════════════════════════════════
# Orchestration
# ══════════════════════════════════════════════════════════════════════
def analyze_run(name: str, run_dir: str, data: Optional[Dict[str, pd.DataFrame]], oos_cut: Optional[pd.Timestamp], detailed: bool) -> Dict[str, Any]:
    d = Path(run_dir)
    trades = load_trades(str(d / "trades.csv"))
    b, info = build_baskets(trades)
    res: Dict[str, Any] = {"name": name, "dir": run_dir, "end_of_data": info, "reconcile": reconcile(b, d / "report.json")}
    res["headline"] = basket_stats(b)
    if b.empty:
        return res
    cut = oos_cut
    if cut is None and (d / "report.json").exists():
        try:
            c = json.loads((d / "report.json").read_text(encoding="utf-8")).get("oos_cut")
            cut = pd.Timestamp(c) if c else None
        except Exception:
            cut = None
    is_b, oos_b = split_oos(b, cut)
    res["in_sample"], res["out_of_sample"] = basket_stats(is_b), basket_stats(oos_b)
    res["oos_cut"] = str(cut) if cut is not None else None
    res["by_exit_reason"] = by_group(b, b["reason"])
    if not detailed:
        return res
    if data:
        b = add_excursions(b, data)
    res["by_lifetime"] = by_group(b, pd.Series(lifetime_bucket(b), index=b.index))
    res["by_layers"] = by_group(b, b["n_layers"].clip(upper=4).map(lambda x: f"{x}" if x < 4 else "4+"))
    res["by_regime"] = by_group(b, b["regime"])
    res["by_symbol"] = by_group(b, b["symbol"])
    res["loss_concentration"] = loss_concentration(b)
    if "mfe_atr" in b.columns:
        res["give_back"] = give_back(b)
    return res


def render_markdown(runs: List[Dict[str, Any]], comparison: Dict[str, Any]) -> str:
    L: List[str] = ["# Replay Trade Anatomy — exits, costs and controls", ""]
    L += ["## 0. Reconciliation with each run's report.json", "", "| Run | Status | baskets (mine / replay) | net (mine / replay) |", "|:---|:---|---:|---:|"]
    for r in runs:
        rc = r["reconcile"]
        L.append(f"| {r['name']} | `{rc['status']}` | {rc.get('mine_n', '-')} / {rc.get('replay_n', '-')} | {rc.get('mine_net', '-')} / {rc.get('replay_net', '-')} |")
    L += ["", "## 1. Headline per run (baskets; `gross` already contains spread, `commission` is separate)", "",
          "| Run | N | Win % | Avg win $ | Avg loss $ | Payoff | Break-even win % | Gross $ | Commission $ | Net $ | PF net | PF before comm. |",
          "|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in runs:
        h = r["headline"]
        if not h.get("n"):
            continue
        L.append(f"| {r['name']} | {h['n']} | {h['win_rate']*100:.1f} | {h['avg_win']} | {h['avg_loss']} | {h['payoff']} | "
                 f"{'-' if h['breakeven_win_rate'] is None else round(h['breakeven_win_rate']*100, 1)} | {h['gross']} | {h['commission']} | {h['net']} | {h['pf_net']} | {h['pf_before_commission']} |")
    c = comparison
    if c.get("n_random_controls"):
        L += ["", f"Real vs {c['n_random_controls']} random-direction controls (same entries timing, same exit logic): real net percentile = "
                  f"**{c['real_net_percentile_among_random']}%**, z = {c.get('real_net_z_vs_random', '-')}, random net median = {c['random_net_median']}$ "
                  f"(sd {c['random_net_sd']}), random PF median = {c['random_pf_median']}, random commission median = {c['random_commission_median']}$."]
    p = runs[0]
    L += ["", f"## 2. In-sample vs out-of-sample ({p['name']}, cut {p.get('oos_cut')})", "", "| Split | N | Win % | Net $ | PF net | PF before comm. | Expectancy $ |", "|:---|---:|---:|---:|---:|---:|---:|"]
    for k in ("in_sample", "out_of_sample"):
        h = p.get(k, {})
        if h.get("n"):
            L.append(f"| {k} | {h['n']} | {h['win_rate']*100:.1f} | {h['net']} | {h['pf_net']} | {h['pf_before_commission']} | {h['expectancy']} |")
    for title, key in (("3. By exit reason", "by_exit_reason"), ("4. By basket lifetime", "by_lifetime"), ("5. By number of layers", "by_layers"),
                       ("6. By regime", "by_regime"), ("7. By symbol", "by_symbol")):
        if key not in p:
            continue
        L += ["", f"## {title} ({p['name']})", "", "| Bucket | N | Win % | Avg win $ | Avg loss $ | Net $ | Commission $ | PF net | Share of net % | Median life h |", "|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for k, h in p[key].items():
            L.append(f"| `{k}` | {h['n']} | {h['win_rate']*100:.1f} | {h['avg_win']} | {h['avg_loss']} | {h['net']} | {h['commission']} | {h['pf_net']} | {h['share_of_net_pct']} | {h['median_lifetime_h']} |")
    if "loss_concentration" in p:
        lc = p["loss_concentration"]
        L += ["", f"## 8. Loss concentration ({p['name']}; total loss {lc['total_loss']}$, net {lc['total_net']}$)", "", "| Worst | Count | Loss $ | Share of total loss % | Net without them $ |", "|:---|---:|---:|---:|---:|"]
        for pct in (1, 5, 10):
            w = lc[f"worst_{pct}pct"]
            L.append(f"| {pct}% | {w['count']} | {w['loss']} | {w['share_of_total_loss_pct']} | {w['net_without_them']} |")
    if "give_back" in p:
        g = p["give_back"]
        L += ["", f"## 9. Give-back ({p['name']}; MFE/MAE in entry-ATR, upper bounds)", "", "```", json.dumps(g, indent=2), "```"]
    L += ["", "> Reading guide: if random-direction controls show a similar PF/net and exit mix, the PF<1 comes from exit structure + costs, not from the entry. "
          "If winners are many but small and a few baskets carry most of the loss (sections 4 and 8), the exit/basket rules are the lever. "
          "Nothing here proves an entry edge; that is the job of entry_mae_mfe_diagnostic.py.", ""]
    return "\n".join(L)


def load_h1(data_dir: str) -> Dict[str, pd.DataFrame]:
    out: Dict[str, pd.DataFrame] = {}
    for p in sorted(Path(data_dir).glob("*_H1.csv")):
        df = pd.read_csv(p, parse_dates=["time"]).set_index("time").sort_index()
        out[p.name.replace("_H1.csv", "").upper()] = df[~df.index.duplicated(keep="first")]
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Replay trade anatomy (read-only)")
    ap.add_argument("--run", action="append", required=True, help="NAME=DIR containing trades.csv (+report.json); first is primary")
    ap.add_argument("--data-dir", default="data/replay")
    ap.add_argument("--oos-cut", default="", help="override OOS cut timestamp (default: report.json oos_cut)")
    ap.add_argument("--out", default=os.path.join(ROOT, "backtest", "out_diag", "anatomy.md"))
    ap.add_argument("--json-out", default="")
    a = ap.parse_args(argv)

    specs: List[Tuple[str, str]] = []
    for item in a.run:
        name, _, d = item.partition("=")
        if not d:
            print(f"--run expects NAME=DIR, got {item!r}", file=sys.stderr)
            return 2
        specs.append((name.strip(), d.strip()))
    data = load_h1(a.data_dir) if Path(a.data_dir).exists() else None
    cut = pd.Timestamp(a.oos_cut) if a.oos_cut else None
    runs = [analyze_run(n, d, data, cut, detailed=(i == 0)) for i, (n, d) in enumerate(specs)]
    controls = {r["name"]: r["headline"] for r in runs[1:] if r["headline"].get("n")}
    comparison = compare_with_controls(runs[0]["headline"], controls) if runs[0]["headline"].get("n") else {}
    md = Path(a.out)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(render_markdown(runs, comparison), encoding="utf-8")
    js = Path(a.json_out) if a.json_out else md.with_suffix(".json")
    js.write_text(json.dumps({"runs": runs, "comparison": comparison}, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"[OK] {md}\n[OK] {js}")
    bad = [r["name"] for r in runs if r["reconcile"]["status"] == "MISMATCH"]
    if bad:
        print(f"[WARN] reconciliation mismatch for: {', '.join(bad)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
