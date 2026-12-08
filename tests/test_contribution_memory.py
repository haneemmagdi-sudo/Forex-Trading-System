"""Tests for backend/core/contribution_memory.py (CCM v2, shadow-only)."""
from __future__ import annotations

import ast
import json
import os
import random
import threading
from pathlib import Path

import pytest

from backend.core import contribution_memory as cmod
from backend.core.contribution_memory import ContributionMemory, member_votes_from_voting
from backtest.ccm_validation_sim import BASE_WEIGHTS, MEMBERS, evaluate

H = 4 * 3600.0
T0 = 1_700_000_000.0
V = {"a": 1.0, "b": -1.0, "c": 0.0}


def _cm(**kw):
    kw.setdefault("horizon_s", H)
    kw.setdefault("forex_weekend_aware", False)   # synthetic timelines run 24/7
    return ContributionMemory(**kw)


# ------------------------------------------------------------------ sampling
def test_duplicate_cycles_on_same_bar_count_once():
    cm = _cm()
    for k in range(5):                                    # the 5-second analyst loop
        cm.on_cycle(symbol="EURUSD", regime="TREND", bar_ts=T0, price=1.1, votes=V, atr=0.001, now=T0 + 5 * k)
    assert cm.counters["observed"] == 1 and cm.counters["dup_bar"] == 4


def test_samples_must_not_overlap_the_horizon():
    cm = _cm()
    assert cm.observe(symbol="X", regime="R", bar_ts=T0, price=1.1, votes=V, atr=0.001, now=T0)
    assert not cm.observe(symbol="X", regime="R", bar_ts=T0 + 3600, price=1.1, votes=V, atr=0.001, now=T0 + 3600)
    assert cm.counters["gap_skip"] == 1
    assert cm.observe(symbol="X", regime="R", bar_ts=T0 + H, price=1.1, votes=V, atr=0.001, now=T0 + H)


def test_bad_inputs_rejected():
    cm = _cm()
    assert not cm.observe(symbol="X", regime="R", bar_ts=T0, price=float("nan"), votes=V, atr=0.001)
    assert not cm.observe(symbol="X", regime="R", bar_ts=T0, price=1.1, votes=V, atr=0.0)
    assert not cm.observe(symbol="X", regime="R", bar_ts=T0, price=1.1, votes={"a": 1.0}, atr=0.001)
    assert not cm.observe(symbol="X", regime="R", bar_ts=T0, price=1.1, votes={"a": 1.0, "b": float("nan")}, atr=0.001)
    assert cm.counters["bad_input"] == 4


# ------------------------------------------------------------- embargo/settle
def test_outcome_embargo_and_atr_units():
    cm = _cm()
    cm.observe(symbol="X", regime="R", bar_ts=T0, price=1.1000, votes=V, atr=0.001, now=T0)
    assert cm.settle("X", 1.1020, T0 + H - 1) == 0                   # embargo: not knowable yet
    assert cm.settle("X", 1.1020, T0 + H) == 1
    s = cm._samples[0]
    assert s.r_atr == pytest.approx(2.0) and s.realized_ts == T0 + H


def test_return_is_clipped_in_atr_units():
    cm = _cm(r_clip=3.0)
    cm.observe(symbol="X", regime="R", bar_ts=T0, price=1.1, votes=V, atr=0.001, now=T0)
    cm.settle("X", 1.2, T0 + H)
    assert cm._samples[0].r_atr == 3.0


def test_late_settlement_is_discarded_not_mislabelled():
    cm = _cm(max_settle_lateness_s=900.0)
    cm.observe(symbol="X", regime="R", bar_ts=T0, price=1.1, votes=V, atr=0.001, now=T0)
    assert cm.settle("X", 1.2, T0 + H + 901) == 0
    assert cm.counters["late_dropped"] == 1 and len(cm._samples) == 0


# ----------------------------------------------------------------- statistics
def test_no_data_is_neutral_and_ineligible():
    pr = _cm().propose({"a": 1.0, "b": 2.0})
    assert not pr.eligible and pr.reason == "no_settled_samples"
    assert pr.multipliers == {"a": 1.0, "b": 1.0} and pr.candidate_weights == {"a": 1.0, "b": 2.0}


def test_point_in_time_hides_unrealised_samples():
    cm = _cm(min_samples=1)
    cm.observe(symbol="X", regime="R", bar_ts=T0, price=1.1, votes=V, atr=0.001, now=T0)
    cm.settle("X", 1.102, T0 + H)
    assert cm.propose({"a": 1.0, "b": 1.0}, as_of_ts=T0 + H - 1).bucket_samples == 0
    assert cm.propose({"a": 1.0, "b": 1.0}, as_of_ts=T0 + H).bucket_samples == 1


def test_absent_member_is_not_counted_as_abstaining():
    cm = _cm(min_samples=1)
    rnd = random.Random(1)
    p = 1.1
    for i in range(12):
        votes = {"a": rnd.choice((-1.0, 1.0)), "b": rnd.choice((-1.0, 1.0))}
        if i % 2:
            votes["tfm"] = 1.0                           # only present in half of the samples
        t = T0 + i * H
        cm.on_cycle(symbol="X", regime="R", bar_ts=t, price=p, votes=votes, atr=0.001, now=t)
        p *= 1 + rnd.gauss(0, 0.0007)
    st = cm.propose({"a": 1.0, "b": 1.0, "tfm": 1.0}).stats["tfm"]
    assert st.n_samples == len(cm._samples) // 2


def _planted_stream(cm, n=300, seed=3, good="good"):
    rnd = random.Random(seed)
    px = [1.1]
    for _ in range(n + 2):
        px.append(px[-1] * (1 + rnd.gauss(0, 0.0007) * 1.5))
    for i in range(n):
        t = T0 + i * H
        votes = {m: rnd.choice((-1.0, 0.0, 1.0)) for m in ("m1", "m2", "m3", "m4")}
        votes[good] = 1.0 if px[i + 1] > px[i] else -1.0          # look-ahead on purpose: a perfect member
        cm.on_cycle(symbol="X", regime="R", bar_ts=t, price=px[i], votes=votes, atr=0.0009, now=t)
    return T0 + (n + 1) * H


def test_informative_member_is_boosted_others_not_and_mass_preserved():
    cm = _cm()
    end = _planted_stream(cm)
    base = {m: 1.0 for m in ("good", "m1", "m2", "m3", "m4")}
    pr = cm.propose(base, as_of_ts=end)
    assert pr.eligible and pr.multipliers["good"] > 1.15
    assert all(0.7 - 1e-9 <= m <= 1.3 + 1e-9 for m in pr.multipliers.values())
    assert sum(base[m] * pr.multipliers[m] for m in base) == pytest.approx(sum(base.values()), rel=0.02)
    assert max(pr.multipliers, key=pr.multipliers.get) == "good"


def test_members_without_enough_data_stay_exactly_neutral():
    cm = _cm(min_samples=1000)
    end = _planted_stream(cm, n=60)
    pr = cm.propose({"good": 1.0, "m1": 1.0}, as_of_ts=end)
    assert not pr.eligible and pr.reason == "insufficient_effective_samples"
    assert pr.multipliers == {"good": 1.0, "m1": 1.0}


# --------------------------------------------------- estimator acceptance gate
def test_zero_edge_members_barely_move():
    r = evaluate(range(2000, 2012), days=30)
    assert r["mean_other_dev"] <= 0.02 and r["worst_other_dev"] <= 0.25      # v1 moved +-35-50%


def test_planted_70pct_member_is_found():
    r = evaluate(range(2000, 2012), days=30, planted="ha", accuracy=0.70)
    assert r["top1_rate"] >= 0.9 and r["mean_planted_mult"] > 1.1


# ------------------------------------------------------------------ persistence
def test_flush_roundtrip_preserves_samples_pending_and_dedup(tmp_path):
    path = tmp_path / "ccm.json"
    a = _cm(persistence_path=str(path), flush_interval_s=0.0)
    _planted_stream(a, n=40)
    assert a.flush(force=True) and path.exists() and not list(tmp_path.glob("*.tmp"))
    json.loads(path.read_text())
    b = _cm(persistence_path=str(path))
    assert len(b._samples) == len(a._samples)
    assert sum(len(v) for v in b._pending.values()) == sum(len(v) for v in a._pending.values())
    last = max(b._last_bar_ts.values())
    assert not b.observe(symbol="X", regime="R", bar_ts=last, price=1.1, votes=V, atr=0.001, now=last)  # dup survives restart


def test_flush_is_debounced_and_idle_when_clean(tmp_path):
    cm = _cm(persistence_path=str(tmp_path / "c.json"), flush_interval_s=3600.0)
    assert cm.flush() is False                                      # nothing dirty
    cm.observe(symbol="X", regime="R", bar_ts=T0, price=1.1, votes=V, atr=0.001, now=T0)
    assert cm.flush() is True
    cm.observe(symbol="Y", regime="R", bar_ts=T0, price=1.1, votes=V, atr=0.001, now=T0)
    assert cm.flush() is False                                      # inside the debounce window
    assert cm.flush(force=True) is True


def test_changed_horizon_starts_clean(tmp_path):
    path = tmp_path / "c.json"
    a = _cm(persistence_path=str(path))
    _planted_stream(a, n=10)
    a.flush(force=True)
    assert len(_cm(horizon_s=2 * H, persistence_path=str(path))._samples) == 0


def test_concurrent_cycles_are_safe():
    cm = _cm()
    errs = []

    def work(sym):
        try:
            for i in range(200):
                t = T0 + i * H
                cm.on_cycle(symbol=sym, regime="R", bar_ts=t, price=1.1 + 1e-5 * i, votes=V, atr=0.001, now=t)
                cm.propose({"a": 1.0, "b": 1.0, "c": 1.0}, as_of_ts=t)
        except Exception as e:                                    # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=work, args=(f"S{k}",)) for k in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and cm.counters["observed"] == 800


# --------------------------------------------------------------- isolation/API
def test_module_never_imports_the_live_adaptation_path():
    tree = ast.parse(Path(cmod.__file__).read_text(encoding="utf-8"))
    names = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            names.append(n.module or "")
    banned = ("voting_engine", "learning_agent", "champion_challenger", "market_analyst")
    assert not [n for n in names if any(b in n for b in banned)]


def test_member_votes_from_voting_maps_buy_sell_neutral_and_drops_unknown():
    class MV:
        def __init__(self, v):
            self.vote = v

    out = member_votes_from_voting({"ema": MV("BUY"), "rsi": MV("SELL"), "adx": MV("NEUTRAL"),
                                    "x": MV("???"), "y": 0.25, "z": float("nan")})
    assert out == {"ema": 1.0, "rsi": -1.0, "adx": 0.0, "y": 0.25}
