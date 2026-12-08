"""
Characterisation tests for ConsensusEngine's HOLD semantics (they pin CURRENT behaviour on purpose).

A HOLD is a counted vote for 'no edge': its weight is part of the normalisation denominator. Changing that
(e.g. `exclude_hold_from_normalization=True` by default) flips real decisions, so any such change must be a
deliberate, reviewed decision and must update these tests. The TimesFM bridge therefore abstains by absence.
"""
from __future__ import annotations

import logging

import pytest

pytest.importorskip("institutional.blackboard")
from institutional.consensus_engine import ConsensusAction, ConsensusEngine  # noqa: E402
from institutional.blackboard import QuantumBlackboard, SignalDirection, SignalPayload  # noqa: E402

from backend.core.timesfm_bridge import TimesFMBlackboardBridge  # noqa: E402


@pytest.fixture(autouse=True)
def _quiet_consensus_logs():
    # ConsensusEngine logs at WARNING/INFO on every call; silence it per-test and ALWAYS restore,
    # because a module-level logging.disable() would leak into the whole session (breaks caplog tests).
    logging.disable(logging.CRITICAL)
    yield
    logging.disable(logging.NOTSET)


def _eval(posts):
    bb = QuantumBlackboard()
    for agent, direction, conf in posts:
        bb.post_signal(SignalPayload(agent_id=agent, signal_direction=SignalDirection(direction), confidence_score=conf))
    return ConsensusEngine().evaluate(bb), bb


def test_directional_agent_does_not_override_an_explicit_hold():
    res, _ = _eval([("random_forest", "BUY", 0.9), ("sentiment", "HOLD", 0.9)])
    assert res.action == ConsensusAction.HOLD                      # dissent is respected
    assert res.aggregated_score == pytest.approx(0.514, abs=1e-3)


def test_unanimous_hold_has_full_agreement():
    res, _ = _eval([("random_forest", "HOLD", 0.7), ("sentiment", "HOLD", 0.7)])
    assert res.action == ConsensusAction.HOLD and res.agreement_ratio == pytest.approx(1.0)


def test_a_posted_timesfm_hold_would_veto_unanimous_buys():
    """Why the bridge must not post HOLD: this is the failure it prevents."""
    res, _ = _eval([("random_forest", "BUY", 0.9), ("sentiment", "BUY", 0.8), ("timesfm", "HOLD", 0.5)])
    assert res.action == ConsensusAction.HOLD


def test_bridge_hold_leaves_consensus_unchanged():
    base = [("random_forest", "BUY", 0.9), ("sentiment", "BUY", 0.8)]
    without, _ = _eval(base)
    bb = QuantumBlackboard()
    for agent, direction, conf in base:
        bb.post_signal(SignalPayload(agent_id=agent, signal_direction=SignalDirection(direction), confidence_score=conf))
    bridge = TimesFMBlackboardBridge(post_enabled=True)
    hold = bridge.evaluate(
        "EURUSD",
        {"timesfm_alpha_delta": 0.0014, "forecast_momentum_slope": -0.00005,       # slope disagrees -> HOLD
         "forecast_variance_risk": 1e-7, "is_valid": True},
        price=1.084, spread_bps=1.0,
    )
    assert hold.direction == "HOLD" and bridge.maybe_post(bb, hold) is False
    with_bridge = ConsensusEngine().evaluate(bb)
    assert with_bridge.action == without.action == ConsensusAction.BUY
    assert with_bridge.aggregated_score == without.aggregated_score
    assert with_bridge.active_agent_count == without.active_agent_count
