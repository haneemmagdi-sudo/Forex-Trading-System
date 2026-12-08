"""
backend/core/timesfm_bridge.py — TimesFM → QuantumBlackboard bridge (v2, shadow-first)

Why this file exists
--------------------
`ml_models/timesfm_extractor.py` (via `CachedTimesFMService.get_features`) returns exactly:

    {"timesfm_alpha_delta":    (mean(F) - close) / close   # fraction, over a 10-bar horizon
     "forecast_momentum_slope": OLS slope of the 10-step forecast vector (price units / bar)
     "forecast_variance_risk":  variance of the forecast band (price units squared)
     "forecast_vector":         list[float]
     "last_close":              float
     "is_valid":                bool}

When the model is not loaded or the series is too short it returns the same keys zeroed with
`is_valid=False`.  ShadowCouncil deliberately reports `timesfm` as *missing* in that case.

The v1 bridge (p0_p1_integration.BlackboardTimesFMBridge) looked for keys that do not exist
(`expected_move_bps`, `q50`, ...) and never checked `is_valid`, so it turned BOTH a real +14 bps
forecast and a dead model into "active, HOLD, 0 bps".  This module fixes that:

  * real key names, strict schema check (a renamed key becomes MISSING, loudly, not a silent 0);
  * `is_valid` is not True            -> status MISSING, no payload (never a neutral vote);
  * horizon is 10 bars of the analyst timeframe (H1 -> 10 h), NOT 15 minutes;
  * spread is converted to bps once, here; the edge must beat a round-trip cost;
  * slope must agree with alpha, otherwise HOLD (the two features disagree = no conviction);
  * it never posts unless `post_enabled=True` (default False = shadow: compute + return only);
  * even when posting is enabled it NEVER posts a HOLD (`post_hold=False`): ConsensusEngine counts a
    HOLD's weight in the normalisation denominator, so a TimesFM HOLD (weight 0.35) would cap
    |score| at 0.50 < 0.75 and veto every BUY/SELL. A HOLD is therefore an ABSTENTION by absence.
    (CCM still records it as a 0.0 vote via `BridgeResult.ccm_vote()`.)

Confidence is a monotone transform of net edge, NOT a calibrated probability.  Treat it as an
ordering signal until the CCM ledger (contribution_memory.py) has measured whether it has edge.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

AGENT_ID = "timesfm"

STATUS_MISSING = "missing"   # no usable opinion: do NOT post, council must keep reporting "missing"
STATUS_ACTIVE = "active"     # a real opinion (BUY / SELL / HOLD) was produced

REQUIRED_KEYS = (
    "timesfm_alpha_delta",
    "forecast_momentum_slope",
    "forecast_variance_risk",
    "is_valid",
)


@dataclass(frozen=True)
class BridgeConfig:
    horizon_bars: int = 10                    # extractor `_HORIZON_LEN`
    bar_seconds: int = 3600                   # analyst timeframe (H1)
    round_trip_cost_multiple: float = 2.0     # entry + exit spread
    min_net_edge_bps: float = 0.5             # edge left after costs to act at all
    default_spread_bps: float = 1.5           # used only when the caller gives no spread (flagged)
    require_slope_agreement: bool = True
    min_confidence: float = 0.5               # confidence floor for BUY/SELL (HOLD uses this too)
    max_confidence: float = 0.9
    edge_scale_bps: float = 10.0              # net edge at which tanh() is ~76% saturated
    variance_penalty_threshold: float = 5e-5  # same constant market_analyst already uses
    variance_penalty_factor: float = 0.5      # shrink (conf-0.5) by this when above threshold
    max_abs_expected_bps: float = 300.0       # |alpha| above this is treated as a corrupt output

    @property
    def horizon_seconds(self) -> int:
        return int(self.horizon_bars * self.bar_seconds)


@dataclass
class BridgeResult:
    symbol: str
    status: str                               # STATUS_MISSING | STATUS_ACTIVE
    direction: Optional[str]                  # "BUY" | "SELL" | "HOLD" | None (missing)
    confidence: float                         # 0.0 when missing
    reason: str
    expected_move_bps: float = 0.0
    spread_bps: float = 0.0
    spread_assumed: bool = False
    net_edge_bps: float = 0.0
    horizon_seconds: int = 0
    ts: float = 0.0
    payload: Any = field(default=None, repr=False)   # institutional.blackboard.SignalPayload | None

    def as_log_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "status": self.status,
            "direction": self.direction,
            "confidence": round(self.confidence, 4),
            "reason": self.reason,
            "expected_move_bps": round(self.expected_move_bps, 3),
            "spread_bps": round(self.spread_bps, 3),
            "spread_assumed": self.spread_assumed,
            "net_edge_bps": round(self.net_edge_bps, 3),
            "horizon_seconds": self.horizon_seconds,
            "ts": self.ts,
        }

    def ccm_vote(self) -> Optional[float]:
        """Signed vote in [-1, 1] for the CCM ledger.  None when MISSING (absent != abstain)."""
        if self.status != STATUS_ACTIVE or self.direction is None:
            return None
        if self.direction == "BUY":
            return 1.0
        if self.direction == "SELL":
            return -1.0
        return 0.0


def spread_pips_to_bps(spread_pips: float, pip_size: float, price: float) -> float:
    """MT5 `tick["spread"]` is in pips in this codebase; convert it to basis points of price."""
    if not (math.isfinite(spread_pips) and math.isfinite(pip_size) and math.isfinite(price)):
        raise ValueError("non-finite spread conversion input")
    if price <= 0 or pip_size <= 0 or spread_pips < 0:
        raise ValueError("price and pip_size must be > 0 and spread_pips >= 0")
    return float(spread_pips) * float(pip_size) / float(price) * 1e4


def _finite(x: Any) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


class TimesFMBlackboardBridge:
    """Pure function of (features, price, spread) -> BridgeResult.  No I/O, no global state."""

    def __init__(
        self,
        config: Optional[BridgeConfig] = None,
        *,
        post_enabled: bool = False,
        post_hold: bool = False,
    ) -> None:
        self.config = config or BridgeConfig()
        self.post_enabled = bool(post_enabled)
        # Only set True after ConsensusEngine stops counting HOLD weight in active_weight.
        self.post_hold = bool(post_hold)

    # ------------------------------------------------------------------ core
    def evaluate(
        self,
        symbol: str,
        features: Optional[Mapping[str, Any]],
        *,
        price: float,
        spread_bps: Optional[float] = None,
        spread_pips: Optional[float] = None,
        pip_size: Optional[float] = None,
        now: Optional[float] = None,
    ) -> BridgeResult:
        cfg = self.config
        ts = time.time() if now is None else float(now)

        def missing(reason: str) -> BridgeResult:
            return BridgeResult(symbol=symbol, status=STATUS_MISSING, direction=None, confidence=0.0,
                                reason=reason, horizon_seconds=cfg.horizon_seconds, ts=ts)

        if not isinstance(features, Mapping):
            return missing("no_features")

        absent = [k for k in REQUIRED_KEYS if k not in features]
        if absent:
            # A renamed/removed key must be loud: never default it to 0.
            return missing("schema_mismatch:" + ",".join(absent))

        if features.get("is_valid") is not True and features.get("is_valid") != 1:
            return missing("model_invalid")      # model not loaded / series too short

        alpha = _finite(features["timesfm_alpha_delta"])
        slope = _finite(features["forecast_momentum_slope"])
        var = _finite(features["forecast_variance_risk"])
        if alpha is None or slope is None or var is None:
            return missing("non_finite_features")

        px = _finite(price)
        if px is None or px <= 0:
            return missing("bad_price")

        expected_bps = alpha * 1e4
        if abs(expected_bps) > cfg.max_abs_expected_bps:
            return missing("implausible_magnitude")

        # ---- spread (bps) -------------------------------------------------
        spread_assumed = False
        try:
            if spread_bps is not None:
                sbps = float(spread_bps)
            elif spread_pips is not None and pip_size is not None:
                sbps = spread_pips_to_bps(float(spread_pips), float(pip_size), px)
            else:
                sbps, spread_assumed = cfg.default_spread_bps, True
        except ValueError:
            return missing("bad_spread")
        if not math.isfinite(sbps) or sbps < 0:
            return missing("bad_spread")

        cost_bps = cfg.round_trip_cost_multiple * sbps
        net_edge = abs(expected_bps) - cost_bps

        def active(direction: str, conf: float, reason: str) -> BridgeResult:
            res = BridgeResult(
                symbol=symbol, status=STATUS_ACTIVE, direction=direction, confidence=conf,
                reason=reason, expected_move_bps=expected_bps, spread_bps=sbps,
                spread_assumed=spread_assumed, net_edge_bps=net_edge,
                horizon_seconds=cfg.horizon_seconds, ts=ts,
            )
            res.payload = self._build_payload(res)
            return res

        direction = "BUY" if alpha > 0 else "SELL" if alpha < 0 else "HOLD"

        if direction == "HOLD":
            return active("HOLD", cfg.min_confidence, "zero_alpha")
        if cfg.require_slope_agreement and (slope == 0.0 or (slope > 0) != (alpha > 0)):
            return active("HOLD", cfg.min_confidence, "slope_disagrees")
        if net_edge < cfg.min_net_edge_bps:
            return active("HOLD", cfg.min_confidence, "edge_below_cost")

        span = cfg.max_confidence - cfg.min_confidence
        conf = cfg.min_confidence + span * math.tanh(net_edge / max(cfg.edge_scale_bps, 1e-9))
        reason = "edge_ok"
        if var > cfg.variance_penalty_threshold:
            conf = cfg.min_confidence + (conf - cfg.min_confidence) * cfg.variance_penalty_factor
            reason = "edge_ok_high_variance"
        conf = max(cfg.min_confidence, min(cfg.max_confidence, conf))
        return active(direction, conf, reason)

    # --------------------------------------------------------------- posting
    def _build_payload(self, res: BridgeResult) -> Any:
        """Build a SignalPayload lazily so the module imports without the institutional package."""
        try:
            from institutional.blackboard import SignalDirection, SignalPayload  # type: ignore
        except Exception:                                   # pragma: no cover - env without package
            logger.debug("institutional.blackboard unavailable; payload not built")
            return None
        try:
            return SignalPayload(
                agent_id=AGENT_ID,
                signal_direction=SignalDirection(res.direction),
                confidence_score=float(res.confidence),
                timestamp=min(res.ts, time.time()),
            )
        except Exception as exc:                            # pragma: no cover - defensive
            logger.warning("TimesFM payload rejected: %s", exc)
            return None

    def maybe_post(self, blackboard: Any, result: BridgeResult) -> bool:
        """Post to the blackboard only if explicitly enabled AND a real opinion exists."""
        if not self.post_enabled:
            return False
        if result.status != STATUS_ACTIVE or result.payload is None:
            return False                                    # MISSING stays missing
        if result.direction == "HOLD" and not self.post_hold:
            return False                                    # HOLD abstains by absence (see module docstring)
        blackboard.post_signal(result.payload)
        return True
