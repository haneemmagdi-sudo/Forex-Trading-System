"""Tests for backend/core/timesfm_bridge.py — uses the REAL CachedTimesFMService key names."""
from __future__ import annotations

import math

import pytest

from backend.core.timesfm_bridge import (
    STATUS_ACTIVE,
    STATUS_MISSING,
    BridgeConfig,
    TimesFMBlackboardBridge,
    spread_pips_to_bps,
)

# Exactly the keys ml_models/timesfm_extractor.py returns (see its docstring example).
VALID = {
    "timesfm_alpha_delta": 0.00142,
    "forecast_momentum_slope": 0.000087,
    "forecast_variance_risk": 1.4e-07,
    "forecast_vector": [1.0851, 1.0855],
    "last_close": 1.08401,
    "is_valid": True,
}
# The fallback dict market_analyst uses when the service is absent / model not loaded.
INVALID = {
    "timesfm_alpha_delta": 0.0,
    "forecast_momentum_slope": 0.0,
    "forecast_variance_risk": 0.0,
    "is_valid": False,
}


def _bridge(**kw):
    return TimesFMBlackboardBridge(**kw)


def test_valid_bullish_forecast_becomes_buy_with_bps_units():
    res = _bridge().evaluate("EURUSD", VALID, price=1.084, spread_bps=1.2, now=1_700_000_000.0)
    assert res.status == STATUS_ACTIVE and res.direction == "BUY"
    assert res.expected_move_bps == pytest.approx(14.2)
    assert res.net_edge_bps == pytest.approx(14.2 - 2.4)
    assert 0.5 < res.confidence <= 0.9
    assert res.horizon_seconds == 10 * 3600          # 10 H1 bars, NOT 15 minutes
    assert res.ccm_vote() == 1.0


def test_invalid_model_is_missing_not_neutral():
    """v1 regression: is_valid=False used to become 'active HOLD 0 bps'."""
    res = _bridge().evaluate("EURUSD", INVALID, price=1.084, spread_bps=1.2)
    assert res.status == STATUS_MISSING and res.direction is None
    assert res.payload is None and res.ccm_vote() is None
    assert res.reason == "model_invalid"


def test_v1_style_keys_are_a_loud_schema_mismatch():
    res = _bridge().evaluate("EURUSD", {"expected_move_bps": 14.2, "q50": 1.0}, price=1.084, spread_bps=1.2)
    assert res.status == STATUS_MISSING and res.reason.startswith("schema_mismatch")


@pytest.mark.parametrize("bad", [None, [], "x", 3])
def test_non_mapping_features_missing(bad):
    assert _bridge().evaluate("EURUSD", bad, price=1.0, spread_bps=1.0).status == STATUS_MISSING


@pytest.mark.parametrize("flag", ["False", "", 0, None])
def test_is_valid_must_be_truthy_true(flag):
    f = dict(VALID, is_valid=flag)
    assert _bridge().evaluate("EURUSD", f, price=1.084, spread_bps=1.2).status == STATUS_MISSING


def test_non_finite_feature_is_missing():
    f = dict(VALID, timesfm_alpha_delta=float("nan"))
    assert _bridge().evaluate("EURUSD", f, price=1.084, spread_bps=1.2).reason == "non_finite_features"


def test_bad_price_and_implausible_magnitude_are_missing():
    assert _bridge().evaluate("EURUSD", VALID, price=0.0, spread_bps=1.0).reason == "bad_price"
    big = dict(VALID, timesfm_alpha_delta=0.05)         # 500 bps in 10 hours
    assert _bridge().evaluate("EURUSD", big, price=1.084, spread_bps=1.0).reason == "implausible_magnitude"


def test_bearish_forecast_becomes_sell():
    f = dict(VALID, timesfm_alpha_delta=-0.0012, forecast_momentum_slope=-0.00005)
    res = _bridge().evaluate("EURUSD", f, price=1.084, spread_bps=1.0)
    assert res.direction == "SELL" and res.ccm_vote() == -1.0


def test_slope_disagreement_is_active_hold():
    f = dict(VALID, forecast_momentum_slope=-0.00005)
    res = _bridge().evaluate("EURUSD", f, price=1.084, spread_bps=1.0)
    assert res.status == STATUS_ACTIVE and res.direction == "HOLD" and res.reason == "slope_disagrees"
    assert res.ccm_vote() == 0.0                       # a real abstention, unlike MISSING


def test_edge_below_round_trip_cost_is_hold():
    f = dict(VALID, timesfm_alpha_delta=0.00020)         # 2 bps forecast, 2.4 bps round-trip cost
    res = _bridge().evaluate("EURUSD", f, price=1.084, spread_bps=1.2)
    assert res.direction == "HOLD" and res.reason == "edge_below_cost" and res.net_edge_bps < 0


def test_high_variance_lowers_confidence_but_keeps_direction():
    lo = _bridge().evaluate("EURUSD", VALID, price=1.084, spread_bps=1.0)
    hi = _bridge().evaluate("EURUSD", dict(VALID, forecast_variance_risk=1e-3), price=1.084, spread_bps=1.0)
    assert hi.direction == lo.direction == "BUY"
    assert 0.5 <= hi.confidence < lo.confidence


def test_spread_conversion_and_assumed_flag():
    assert spread_pips_to_bps(1.0, 0.0001, 1.10) == pytest.approx(0.909, abs=1e-3)
    with pytest.raises(ValueError):
        spread_pips_to_bps(-1.0, 0.0001, 1.10)
    a = _bridge().evaluate("EURUSD", VALID, price=1.10, spread_pips=1.0, pip_size=0.0001)
    assert not a.spread_assumed and a.spread_bps == pytest.approx(0.909, abs=1e-3)
    b = _bridge().evaluate("EURUSD", VALID, price=1.10)
    assert b.spread_assumed and b.spread_bps == BridgeConfig().default_spread_bps


def test_pure_function_same_input_same_output():
    a = _bridge().evaluate("EURUSD", VALID, price=1.084, spread_bps=1.2, now=5.0).as_log_dict()
    b = _bridge().evaluate("EURUSD", VALID, price=1.084, spread_bps=1.2, now=5.0).as_log_dict()
    assert a == b


class _Board:
    def __init__(self):
        self.posted = []

    def post_signal(self, payload):
        self.posted.append(payload)


def test_default_is_shadow_and_missing_never_posts():
    board = _Board()
    shadow = _bridge()                                   # post_enabled defaults to False
    res = shadow.evaluate("EURUSD", VALID, price=1.084, spread_bps=1.2)
    assert shadow.maybe_post(board, res) is False and board.posted == []
    live = _bridge(post_enabled=True)
    miss = live.evaluate("EURUSD", INVALID, price=1.084, spread_bps=1.2)
    assert live.maybe_post(board, miss) is False and board.posted == []


def test_enabled_bridge_posts_a_valid_signalpayload():
    pytest.importorskip("institutional.blackboard")
    board = _Board()
    live = _bridge(post_enabled=True)
    res = live.evaluate("EURUSD", VALID, price=1.084, spread_bps=1.2)
    assert res.payload is not None
    assert live.maybe_post(board, res) is True
    p = board.posted[0]
    assert p.agent_id == "timesfm" and p.signal_direction.value == "BUY"
    assert 0.0 <= p.confidence_score <= 1.0 and math.isfinite(p.timestamp)


# ---------------------------------------------------------------- HOLD never posted
def test_hold_is_never_posted_even_when_posting_is_enabled():
    """ConsensusEngine counts HOLD weight in its denominator -> a posted HOLD vetoes every BUY/SELL."""
    board = _Board()
    live = _bridge(post_enabled=True)
    hold = live.evaluate("EURUSD", dict(VALID, forecast_momentum_slope=-0.00005), price=1.084, spread_bps=1.0)
    assert hold.status == STATUS_ACTIVE and hold.direction == "HOLD"
    assert live.maybe_post(board, hold) is False and board.posted == []
    assert hold.ccm_vote() == 0.0                        # CCM still records the abstention as 0.0


def test_post_hold_flag_is_an_explicit_opt_in():
    pytest.importorskip("institutional.blackboard")
    board = _Board()
    opt_in = _bridge(post_enabled=True, post_hold=True)
    hold = opt_in.evaluate("EURUSD", dict(VALID, forecast_momentum_slope=-0.00005), price=1.084, spread_bps=1.0)
    assert opt_in.maybe_post(board, hold) is True and len(board.posted) == 1
