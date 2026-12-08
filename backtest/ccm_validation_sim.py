"""
backtest/ccm_validation_sim.py — acceptance harness for ContributionMemory (synthetic, no network).

Purpose: a gate that must pass BEFORE any CCM proposal is trusted in shadow logs.
Two questions, both answerable on a random walk where the truth is known:

  1. FALSE POSITIVES  - members with NO edge (random votes): how often does CCM move any weight,
                        and by how much?  (v1: weights moved +-35-50% on pure noise.)
  2. POWER            - one member with a planted directional edge: does CCM find it?
                        (v1: a 70%-accurate member was never ranked first.)

The market is H1 bars, a shared "USD" factor plus idiosyncratic noise per symbol, votes are
decided at bar close and persist (indicator-like), and `on_cycle` is called 3x per bar (like the
5-second analyst loop) to prove duplicates do not inflate the sample.

Run:  python -m backtest.ccm_validation_sim            (default report, ~1 min)
      python -m backtest.ccm_validation_sim --days 45 --seeds 40
This is NOT evidence that your real members have edge; it only certifies the estimator.
"""

from __future__ import annotations

import argparse
import math
import random
from typing import Any, Dict, List, Optional, Sequence

from backend.core.contribution_memory import ContributionMemory, Proposal

MEMBERS: Sequence[str] = ("ema", "ha", "macd", "rsi", "adx", "ichi", "smc", "momentum", "st")
BASE_WEIGHTS: Dict[str, float] = {
    "ema": 1.0, "ha": 2.0, "macd": 0.6, "rsi": 0.8, "adx": 0.7,
    "ichi": 0.8, "smc": 1.0, "momentum": 0.5, "st": 1.0,
}
BAR_S = 3600.0
SIGMA_BAR = 0.0007          # ~7 bps per H1 bar
ATR_PRICE = 0.0009          # ~1.3 sigma, like an H1 ATR(14)


def run_scenario(
    seed: int,
    *,
    days: float = 30.0,
    n_symbols: int = 3,
    planted: Optional[str] = None,
    accuracy: float = 0.60,
    horizon_bars: int = 4,
    common_share: float = 0.5,
    vote_persistence: float = 0.5,
    cycles_per_bar: int = 3,
    cm_kwargs: Optional[Dict[str, Any]] = None,
) -> Proposal:
    rnd = random.Random(seed)
    n_bars = int(days * 24)
    total = n_bars + horizon_bars + 2

    common = [rnd.gauss(0, 1) for _ in range(total)]
    px: List[List[float]] = []
    for _ in range(n_symbols):
        p = [1.10]
        for t in range(total):
            r = SIGMA_BAR * (math.sqrt(common_share) * common[t] + math.sqrt(1 - common_share) * rnd.gauss(0, 1))
            p.append(p[-1] * math.exp(r))
        px.append(p)

    # the synthetic market trades 24/7 (no weekends), so weekend awareness must be off here
    kw = dict(horizon_s=horizon_bars * BAR_S, forex_weekend_aware=False)
    kw.update(cm_kwargs or {})
    cm = ContributionMemory(**kw)
    votes = [{m: rnd.choice((-1.0, 0.0, 1.0)) for m in MEMBERS} for _ in range(n_symbols)]
    t0 = 1_700_000_000.0

    for i in range(n_bars):
        bar_ts = t0 + i * BAR_S
        for s in range(n_symbols):
            for m in MEMBERS:
                if rnd.random() > vote_persistence:
                    votes[s][m] = rnd.choice((-1.0, 0.0, 1.0))
            if planted:
                fwd = px[s][i + horizon_bars] / px[s][i] - 1.0
                up = rnd.random() < accuracy
                votes[s][planted] = (1.0 if fwd > 0 else -1.0) if up else (-1.0 if fwd > 0 else 1.0)
            for c in range(cycles_per_bar):
                cm.on_cycle(symbol=f"SYM{s}", regime="TREND", bar_ts=bar_ts, price=px[s][i],
                            votes=votes[s], atr=ATR_PRICE, now=bar_ts + 60.0 + c * 1200.0)
    end = t0 + n_bars * BAR_S + 3600.0
    return cm.propose(BASE_WEIGHTS, regime="TREND", as_of_ts=end)


def evaluate(seeds: Sequence[int], **kw: Any) -> Dict[str, Any]:
    """Aggregate over seeds. `planted` in kw -> power metrics; otherwise false-positive metrics."""
    planted = kw.get("planted")
    rows = []
    for sd in seeds:
        pr = run_scenario(sd, **kw)
        others = [m for m in MEMBERS if m != planted]
        dev = [abs(pr.multipliers[m] - 1.0) for m in others]
        row = {
            "eligible": pr.eligible,
            "max_other_dev": max(dev),
            "mean_other_dev": sum(dev) / len(dev),
            "any_other_moved": any(pr.stats[m].adjusted for m in others),
        }
        if planted:
            pm = pr.multipliers[planted]
            greater = sum(1 for m in others if pr.multipliers[m] > pm + 1e-9)
            ties = sum(1 for m in others if abs(pr.multipliers[m] - pm) <= 1e-9)
            row["rank"] = 1 + greater + 0.5 * ties                 # tie-aware: all-neutral != success
            row["top1"] = greater == 0 and ties == 0
            row["planted_mult"] = pr.multipliers[planted]
            row["planted_z"] = pr.stats[planted].z
        rows.append(row)
    n = len(rows)
    out: Dict[str, Any] = {
        "runs": n,
        "eligible_rate": sum(r["eligible"] for r in rows) / n,
        "false_move_rate": sum(r["any_other_moved"] for r in rows) / n,
        "mean_other_dev": sum(r["mean_other_dev"] for r in rows) / n,
        "worst_other_dev": max(r["max_other_dev"] for r in rows),
    }
    if planted:
        out["top1_rate"] = sum(r["top1"] for r in rows) / n
        out["mean_rank"] = sum(r["rank"] for r in rows) / n
        out["mean_planted_mult"] = sum(r["planted_mult"] for r in rows) / n
        out["mean_planted_z"] = sum(r["planted_z"] for r in rows) / n
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=30.0)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--seed0", type=int, default=1000)
    ap.add_argument("--symbols", type=int, default=3)
    a = ap.parse_args()
    seeds = range(a.seed0, a.seed0 + a.seeds)
    print(f"days={a.days} symbols={a.symbols} seeds={a.seeds} (H1 bars, 4-bar horizon)\n")
    z = evaluate(seeds, days=a.days, n_symbols=a.symbols)
    print("ZERO EDGE   :", {k: round(v, 3) for k, v in z.items()})
    for acc in (0.55, 0.60, 0.70):
        r = evaluate(seeds, days=a.days, n_symbols=a.symbols, planted="ha", accuracy=acc)
        print(f"PLANTED {acc:.2f}:", {k: round(v, 3) for k, v in r.items()})


if __name__ == "__main__":
    main()
