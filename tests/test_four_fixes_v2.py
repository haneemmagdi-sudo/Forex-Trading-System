"""
Tests for audit fixes #2 (zeroed TimesFM metrics signature) and #4 (Forex-weekend-aware CCM settlement).
(#1 HOLD dilution is handled in the bridge -> tests/test_timesfm_bridge.py + tests/test_consensus_hold_semantics.py;
 #3 Beta __new__ defaults is fixed inside the test itself -> tests/test_phase0_council.py.)
"""
from __future__ import annotations

import random
from datetime import datetime, timezone

import pytest

from backend.core.contribution_memory import ContributionMemory, _forex_weekend_closed_seconds

UTC = timezone.utc


def _ts(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=UTC).timestamp()


# ------------------------------------------------------------------ fix #2
def test_zeroed_metrics_zero_arg_call_is_backward_compatible():
    from ml_models.utils import build_zeroed_forecast_metrics
    m = build_zeroed_forecast_metrics()
    assert m["is_valid"] is False and m["forecast_vector"] == []
    assert m["expected_return_delta"] == 0.0 and m["last_price"] == 0.0           # predictor keys
    assert m["timesfm_alpha_delta"] == 0.0 and m["forecast_momentum_slope"] == 0.0  # extractor keys
    assert m["forecast_variance_risk"] == 0.0 and m["last_close"] == 0.0
    assert "backend" not in m


def test_zeroed_metrics_accepts_the_extractor_keyword_call():
    from ml_models.utils import build_zeroed_forecast_metrics
    m = build_zeroed_forecast_metrics(backend="disabled", inference_count=3, last_close=1.105)
    assert m["is_valid"] is False and m["backend"] == "disabled" and m["inference_count"] == 3
    assert m["last_close"] == pytest.approx(1.105) and m["last_price"] == pytest.approx(1.105)


def test_disabled_timesfm_service_returns_invalid_features_instead_of_raising():
    ext = pytest.importorskip("ml_models.timesfm_extractor")
    r = ext.CachedTimesFMService(enabled=False).get_features("EURUSD", None)
    assert r["is_valid"] is False and r["backend"] == "disabled"
    # the bridge must read that as MISSING, never as a neutral opinion
    from backend.core.timesfm_bridge import TimesFMBlackboardBridge
    res = TimesFMBlackboardBridge().evaluate("EURUSD", r, price=1.1, spread_bps=1.0)
    assert res.status == "missing" and res.reason == "model_invalid"


# ------------------------------------------------------------------ fix #4
def _reference_closed_seconds(start, end, close_h=22, open_h=22, step=60):
    """Brute force: minutes inside Friday close_h:00 UTC .. Sunday open_h:00 UTC."""
    tot, t = 0.0, start
    while t < end:
        d = datetime.fromtimestamp(t, tz=UTC)
        h = d.hour + d.minute / 60
        closed = (d.weekday() == 4 and h >= close_h) or d.weekday() == 5 or (d.weekday() == 6 and h < open_h)
        n = min(step, end - t)
        tot += n if closed else 0.0
        t += n
    return tot


def test_weekend_overlap_matches_brute_force():
    rnd = random.Random(11)
    base = _ts(2026, 1, 1, 0)
    for _ in range(60):
        s = (base + rnd.uniform(0, 300 * 86400)) // 60 * 60
        e = s + rnd.choice([3600, 10040, 86400, 3 * 86400, 9 * 86400])
        assert abs(_forex_weekend_closed_seconds(s, e) - _reference_closed_seconds(s, e)) < 1.0


def test_weekday_window_has_no_closed_time_and_reversed_window_is_zero():
    assert _forex_weekend_closed_seconds(_ts(2026, 12, 1, 10), _ts(2026, 12, 1, 14)) == 0.0
    assert _forex_weekend_closed_seconds(_ts(2026, 12, 1, 14), _ts(2026, 12, 1, 10)) == 0.0


def _friday_sample(aware):
    cm = ContributionMemory(horizon_s=10040.0, forex_weekend_aware=aware)
    fri = _ts(2026, 12, 4, 20)
    cm.on_cycle(symbol="EURUSD", regime="STRONG_TREND", bar_ts=fri, now=fri, price=1.1000, atr=0.0020,
                votes={"ha": 1.0, "ema": -1.0})
    return cm


def test_friday_sample_settles_at_sunday_reopen_instead_of_being_dropped():
    cm = _friday_sample(aware=True)
    assert cm.settle("EURUSD", 1.1020, _ts(2026, 12, 6, 22, 30)) == 0        # 2h30 of open market: embargo
    assert cm.settle("EURUSD", 1.1030, _ts(2026, 12, 6, 22, 50)) == 1        # 2h50 >= 10040 s -> settles
    assert cm.counters["settled"] == 1 and cm.counters["late_dropped"] == 0 and cm.counters["weekend_shifted"] == 1


def test_without_weekend_awareness_the_same_sample_is_dropped():
    """Documents the original defect the option fixes."""
    cm = _friday_sample(aware=False)
    assert cm.settle("EURUSD", 1.1030, _ts(2026, 12, 6, 22, 50)) == 0
    assert cm.counters["late_dropped"] == 1


def test_a_real_weekday_outage_still_drops_late_samples():
    cm = ContributionMemory(horizon_s=10040.0, forex_weekend_aware=True)
    tue = _ts(2026, 12, 1, 10)
    cm.on_cycle(symbol="EURUSD", regime="R", bar_ts=tue, now=tue, price=1.1, atr=0.002, votes={"a": 1.0, "b": -1.0})
    assert cm.settle("EURUSD", 1.103, tue + 18000.0) == 0 and cm.counters["late_dropped"] == 1


def test_weekday_sample_is_unaffected_by_the_option():
    for aware in (True, False):
        cm = ContributionMemory(horizon_s=10040.0, forex_weekend_aware=aware)
        tue = _ts(2026, 12, 1, 10)
        cm.on_cycle(symbol="EURUSD", regime="R", bar_ts=tue, now=tue, price=1.1, atr=0.002, votes={"a": 1.0, "b": -1.0})
        assert cm.settle("EURUSD", 1.102, tue + 10040.0) == 1 and cm.counters["weekend_shifted"] == 0


def test_validation_sim_runs_with_weekend_awareness_off():
    from backtest.ccm_validation_sim import evaluate
    r = evaluate(range(3000, 3006), days=30, planted="ha", accuracy=0.70)
    assert r["top1_rate"] >= 0.8 and r["mean_planted_mult"] > 1.1
