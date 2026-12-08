"""
backend/core/contribution_memory.py — Contribution Memory (CCM v2, SHADOW-ONLY)

Measures, per voting member, whether its directional votes carried information about the
realised return over the *basket horizon*, after removing what every member shares (market beta).

Design decisions (each one fixes a measured flaw of CCM v1):

1. ONE SAMPLE PER DECISION EPOCH, NOT PER 5-SECOND CYCLE.
   v1 recorded every analyst cycle; 500 records = 41.7 min of one symbol = ~2.8 independent
   15-minute windows, so the estimator was fitting noise (a planted 70%-accurate member was never
   ranked first).  Here a sample is accepted at most once per (symbol, bar_ts) AND at least
   `min_gap_s` (default = horizon) after the previous accepted sample of that symbol, so samples
   do not overlap.  Callers may invoke `on_cycle` every cycle; duplicates are dropped for free.

2. HORIZON = BASKET HORIZON.
   The outcome is the price move over `horizon_s` (set it to the measured median basket
   lifetime), expressed in ATR units and clipped.  Settlement only happens once
   decision_ts + horizon_s has passed (the outcome embargo) and not later than
   `max_settle_lateness_s` after that (a settlement after downtime is NOT the horizon return
   and is discarded).

3. BETA IS REMOVED.
   score(member) = vote * r_atr; excess = score - mean(score of members present in that sample).
   Only information *relative to the ensemble* is credited.

4. HONEST UNCERTAINTY.
   z = weighted mean(excess) / SE, with n_eff = Kish effective size / `dependence_factor`
   (symbols share a common USD factor, so pooled samples are not independent).
   A dead zone (`z_deadband`) means ordinary noise does NOT move a weight.

5. BOUNDED, RENORMALISED, NEVER APPLIED HERE.
   multiplier = 1 + clip(gain * soft_threshold(z), -max_delta, +max_delta); then rescaled so
   sum(base * m) is preserved over the adjusted members.  The module only *proposes*; it never
   imports or mutates VotingEngine.  Promotion (later, separate decision) must go through
   ChampionChallengerManager.propose_challenger, the single existing adaptation path.

6. ABSENT != ABSTAIN.
   A member missing from a sample (e.g. TimesFM `missing`) is excluded from that sample's
   statistics; a NEUTRAL vote (0.0) is a real abstention and scores 0.

7. CHEAP, DEBOUNCED PERSISTENCE.
   `flush()` writes a compact JSON snapshot atomically, OUTSIDE the lock, only if dirty and at
   most once per `flush_interval_s`.  Call it from a worker thread (asyncio.to_thread).

Point-in-time: `propose(as_of_ts=...)` only sees samples with realized_ts <= as_of_ts.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import math
import os
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Deque, Dict, List, Mapping, Optional, Tuple

SCHEMA_VERSION = 2
ALL_BUCKET = "ALL"

_VOTE_WORDS = {"BUY": 1.0, "SELL": -1.0, "NEUTRAL": 0.0, "HOLD": 0.0}


def member_votes_from_voting(votes: Mapping[str, Any]) -> Dict[str, float]:
    """
    Convert `VotingResult.votes` (Dict[str, MemberVote], vote in BUY|SELL|NEUTRAL) or a plain
    {name: "BUY"/"SELL"/"NEUTRAL"/float} mapping to {name: vote in [-1, 1]}.
    Unknown / unparsable entries are dropped (treated as absent), never as 0.
    """
    out: Dict[str, float] = {}
    for name, v in votes.items():
        raw = getattr(v, "vote", v)
        if isinstance(raw, str):
            if raw.upper() in _VOTE_WORDS:
                out[str(name)] = _VOTE_WORDS[raw.upper()]
            continue
        try:
            f = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(f):
            out[str(name)] = max(-1.0, min(1.0, f))
    return out


@dataclass
class _Pending:
    symbol: str
    regime: str
    bar_ts: float
    decision_ts: float
    entry_price: float
    atr: float
    votes: Dict[str, float]


@dataclass
class _Sample:
    symbol: str
    regime: str
    decision_ts: float
    realized_ts: float
    r_atr: float
    votes: Dict[str, float]


@dataclass
class MemberStat:
    member: str
    n_samples: int
    n_eff: float
    mean_excess: float
    z: float
    multiplier: float
    adjusted: bool          # False -> neutral 1.0 (insufficient data or inside the dead zone)
    note: str = ""


@dataclass
class Proposal:
    as_of_ts: float
    bucket: str                              # regime name or "ALL"
    bucket_samples: int
    eligible: bool                           # at least 2 members have enough data
    reason: str
    multipliers: Dict[str, float]
    candidate_weights: Dict[str, float]      # base * multiplier (renormalised)
    stats: Dict[str, MemberStat] = field(default_factory=dict)

    def as_log_dict(self) -> Dict[str, Any]:
        return {
            "as_of_ts": self.as_of_ts, "bucket": self.bucket, "bucket_samples": self.bucket_samples,
            "eligible": self.eligible, "reason": self.reason,
            "multipliers": {k: round(v, 4) for k, v in self.multipliers.items()},
            "z": {k: round(s.z, 3) for k, s in self.stats.items()},
            "n_eff": {k: round(s.n_eff, 1) for k, s in self.stats.items()},
        }



logger = logging.getLogger(__name__)


def _forex_weekend_closed_seconds(
    start_ts: float,
    end_ts: float,
    close_utc_hour: int = 22,
    open_utc_hour: int = 22,
) -> float:
    """
    Compute total seconds in [start_ts, end_ts] that fall inside the standard
    Forex weekend closure (Friday `close_utc_hour`:00 UTC -> Sunday `open_utc_hour`:00 UTC).
    Returns 0.0 during continuous Monday-Friday trading hours.
    """
    if end_ts <= start_ts:
        return 0.0
    start_dt = datetime.fromtimestamp(start_ts, tz=timezone.utc)
    end_dt = datetime.fromtimestamp(end_ts, tz=timezone.utc)

    days_to_fri = 4 - start_dt.weekday()
    if start_dt.weekday() > 4:
        days_to_fri = -(start_dt.weekday() - 4)
    fri_base = (start_dt + timedelta(days=days_to_fri)).replace(
        hour=close_utc_hour, minute=0, second=0, microsecond=0
    )

    closed_total = 0.0
    cur_close = fri_base
    while cur_close < end_dt:
        cur_open = (cur_close + timedelta(days=2)).replace(
            hour=open_utc_hour, minute=0, second=0, microsecond=0
        )
        overlap_start = max(start_dt, cur_close)
        overlap_end = min(end_dt, cur_open)
        if overlap_end > overlap_start:
            closed_total += (overlap_end - overlap_start).total_seconds()
        cur_close += timedelta(days=7)
    return closed_total

class ContributionMemory:
    """Thread-safe ledger of (votes, realised horizon return) samples and weight *proposals*."""

    def __init__(
        self,
        *,
        horizon_s: float = 4 * 3600.0,
        min_gap_s: Optional[float] = None,
        max_settle_lateness_s: Optional[float] = None,
        half_life_hours: float = 168.0,
        min_samples: float = 30.0,
        min_regime_samples: int = 60,
        dependence_factor: float = 2.0,
        z_deadband: float = 1.5,
        gain_per_z: float = 0.15,
        max_delta: float = 0.30,
        r_clip: float = 3.0,
        max_samples: int = 2000,
        max_pending_per_symbol: int = 16,
        persistence_path: Optional[str] = None,
        flush_interval_s: float = 60.0,
        forex_weekend_aware: bool = True,
        weekend_close_utc_hour: int = 22,
        weekend_open_utc_hour: int = 22,
    ) -> None:
        if horizon_s <= 0 or half_life_hours <= 0:
            raise ValueError("horizon_s and half_life_hours must be > 0")
        if dependence_factor < 1.0:
            raise ValueError("dependence_factor must be >= 1")
        if not (0.0 < max_delta < 1.0) or gain_per_z <= 0 or z_deadband < 0:
            raise ValueError("invalid multiplier shaping parameters")
        self.horizon_s = float(horizon_s)
        self.min_gap_s = float(min_gap_s) if min_gap_s is not None else self.horizon_s
        self.max_settle_lateness_s = (
            float(max_settle_lateness_s) if max_settle_lateness_s is not None
            else max(900.0, 0.25 * self.horizon_s)
        )
        self.decay_lambda = math.log(2.0) / (half_life_hours * 3600.0)
        self.min_samples = float(min_samples)
        self.min_regime_samples = int(min_regime_samples)
        self.dependence_factor = float(dependence_factor)
        self.z_deadband = float(z_deadband)
        self.gain_per_z = float(gain_per_z)
        self.max_delta = float(max_delta)
        self.r_clip = float(r_clip)
        self.max_pending_per_symbol = int(max_pending_per_symbol)
        self.persistence_path = Path(persistence_path) if persistence_path else None
        self.flush_interval_s = float(flush_interval_s)

        self._lock = threading.RLock()
        self._samples: Deque[_Sample] = deque(maxlen=max(100, int(max_samples)))
        self._pending: Dict[str, List[_Pending]] = {}
        self._last_bar_ts: Dict[str, float] = {}           # last accepted bar per symbol
        self._dirty = False
        self._last_flush_mono = float("-inf")   # first flush is never debounced
        self.forex_weekend_aware = bool(forex_weekend_aware)
        self.weekend_close_utc_hour = int(weekend_close_utc_hour)
        self.weekend_open_utc_hour = int(weekend_open_utc_hour)
        self.counters: Dict[str, int] = {
            "observed": 0, "settled": 0, "dup_bar": 0, "gap_skip": 0, "bad_input": 0,
            "late_dropped": 0, "pending_overflow": 0, "weekend_shifted": 0,
        }
        if self.persistence_path and self.persistence_path.exists():
            self.load()

    # ------------------------------------------------------------------ input
    def on_cycle(
        self,
        *,
        symbol: str,
        regime: str,
        bar_ts: float,
        price: float,
        votes: Mapping[str, float],
        atr: float,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Hot-path entry: settle matured samples for `symbol`, then maybe register a new one."""
        now_ts = time.time() if now is None else float(now)
        n_settled = self.settle(symbol, price, now_ts)
        observed = self.observe(symbol=symbol, regime=regime, bar_ts=bar_ts, price=price,
                                votes=votes, atr=atr, now=now_ts)
        return {"settled": n_settled, "observed": observed}

    def observe(
        self, *, symbol: str, regime: str, bar_ts: float, price: float,
        votes: Mapping[str, float], atr: float, now: Optional[float] = None,
    ) -> bool:
        now_ts = time.time() if now is None else float(now)
        if not (_ok(price) and price > 0 and _ok(atr) and atr > 0 and _ok(bar_ts)):
            self._count("bad_input")
            return False
        clean = {str(k): max(-1.0, min(1.0, float(v))) for k, v in votes.items() if _ok(v)}
        if len(clean) < 2:                       # need >= 2 members for a cross-sectional baseline
            self._count("bad_input")
            return False
        with self._lock:
            last = self._last_bar_ts.get(symbol)
            if last is not None:
                if bar_ts <= last:
                    self.counters["dup_bar"] += 1
                    return False
                if bar_ts - last < self.min_gap_s - 1e-6:
                    self.counters["gap_skip"] += 1
                    return False
            plist = self._pending.setdefault(symbol, [])
            if len(plist) >= self.max_pending_per_symbol:
                self.counters["pending_overflow"] += 1
                return False
            plist.append(_Pending(symbol, str(regime or "UNKNOWN"), float(bar_ts), now_ts,
                                  float(price), float(atr), clean))
            self._last_bar_ts[symbol] = float(bar_ts)
            self.counters["observed"] += 1
            self._dirty = True
            return True

    def settle(self, symbol: str, price: float, now: Optional[float] = None) -> int:
        """Settle every pending sample of `symbol` whose horizon has matured. Returns count."""
        if not (_ok(price) and price > 0):
            return 0
        now_ts = time.time() if now is None else float(now)
        n = 0
        with self._lock:
            plist = self._pending.get(symbol)
            if not plist:
                return 0
            keep: List[_Pending] = []
            for p in plist:
                closed_s = (
                    _forex_weekend_closed_seconds(
                        p.decision_ts,
                        now_ts,
                        close_utc_hour=self.weekend_close_utc_hour,
                        open_utc_hour=self.weekend_open_utc_hour,
                    )
                    if self.forex_weekend_aware
                    else 0.0
                )
                due = p.decision_ts + self.horizon_s + closed_s
                if now_ts < due:                                  # embargo: outcome not yet knowable
                    keep.append(p)
                    continue
                lateness_s = now_ts - due
                if lateness_s > self.max_settle_lateness_s:       # price is not the horizon price
                    self.counters["late_dropped"] += 1
                    if self.counters["late_dropped"] in (1, 5, 25) or self.counters["late_dropped"] % 100 == 0:
                        logger.warning(
                            "[ContributionMemory] late_dropped=%d symbol=%s lateness=%.1fs (max=%.1fs, weekend_closed=%.1fs)",
                            self.counters["late_dropped"],
                            symbol,
                            lateness_s,
                            self.max_settle_lateness_s,
                            closed_s,
                        )
                    self._dirty = True
                    continue
                if closed_s > 0.0:
                    self.counters["weekend_shifted"] += 1
                r = (float(price) - p.entry_price) / p.atr
                r = max(-self.r_clip, min(self.r_clip, r))
                self._samples.append(_Sample(p.symbol, p.regime, p.decision_ts, now_ts, r, p.votes))
                self.counters["settled"] += 1
                n += 1
                self._dirty = True
            self._pending[symbol] = keep
        return n

    # ---------------------------------------------------------------- proposal
    def propose(
        self,
        base_weights: Mapping[str, float],
        regime: Optional[str] = None,
        as_of_ts: Optional[float] = None,
    ) -> Proposal:
        as_of = time.time() if as_of_ts is None else float(as_of_ts)
        with self._lock:
            visible = [s for s in self._samples if s.realized_ts <= as_of]       # point-in-time
        reg_samples = [s for s in visible if regime and s.regime == regime]
        if regime and len(reg_samples) >= self.min_regime_samples:
            bucket, samples = str(regime), reg_samples
        else:
            bucket, samples = ALL_BUCKET, visible

        members = [m for m in base_weights if base_weights[m] > 0]
        stats: Dict[str, MemberStat] = {}
        for m in members:
            stats[m] = self._member_stat(m, samples, as_of)

        adjustable = [m for m in members if stats[m].adjusted]
        enough = [m for m in members if stats[m].n_eff >= self.min_samples]
        mult: Dict[str, float] = {m: 1.0 for m in base_weights}
        for m in adjustable:
            mult[m] = stats[m].multiplier

        # Renormalise over EVERY member that has enough data (dead-zone members stay at 1.0 and
        # take part), so boosting one member lowers the others and total vote mass is preserved.
        # (Normalising only over the adjusted set would cancel a lone adjustment exactly.)
        if adjustable:
            tot_base = sum(base_weights[m] for m in enough)
            tot_new = sum(base_weights[m] * mult[m] for m in enough)
            if tot_new > 0:
                scale = tot_base / tot_new
                lo, hi = 1.0 - self.max_delta, 1.0 + self.max_delta
                for m in enough:
                    mult[m] = max(lo, min(hi, mult[m] * scale))
                    stats[m].multiplier = mult[m]

        eligible = len(enough) >= 2
        if not samples:
            reason = "no_settled_samples"
        elif not eligible:
            reason = "insufficient_effective_samples"
        elif not adjustable:
            reason = "all_inside_deadzone"
        else:
            reason = "ok"
        cand = {m: float(base_weights[m]) * mult.get(m, 1.0) for m in base_weights}
        return Proposal(as_of_ts=as_of, bucket=bucket, bucket_samples=len(samples), eligible=eligible,
                        reason=reason, multipliers=mult, candidate_weights=cand, stats=stats)

    def _member_stat(self, member: str, samples: List[_Sample], as_of: float) -> MemberStat:
        ws: List[float] = []
        xs: List[float] = []
        for s in samples:
            v = s.votes.get(member)
            if v is None:
                continue                                           # absent != abstain
            scores = [vv * s.r_atr for vv in s.votes.values()]
            baseline = sum(scores) / len(scores)      # mean of members present in THIS sample
            xs.append(v * s.r_atr - baseline)
            ws.append(math.exp(-self.decay_lambda * max(0.0, as_of - s.realized_ts)))
        n = len(xs)
        if n == 0:
            return MemberStat(member, 0, 0.0, 0.0, 0.0, 1.0, False, "no_data")
        sw = sum(ws)
        sw2 = sum(w * w for w in ws)
        n_eff = (sw * sw / sw2) / self.dependence_factor if sw2 > 0 else 0.0
        mean = sum(w * x for w, x in zip(ws, xs)) / sw
        var = sum(w * (x - mean) ** 2 for w, x in zip(ws, xs)) / sw
        if n_eff < self.min_samples:
            return MemberStat(member, n, n_eff, mean, 0.0, 1.0, False, "insufficient_n_eff")
        se = math.sqrt(max(var, 0.0) / n_eff)
        z = mean / se if se > 1e-12 else 0.0
        z_eff = math.copysign(max(0.0, abs(z) - self.z_deadband), z)
        if z_eff == 0.0:
            return MemberStat(member, n, n_eff, mean, z, 1.0, False, "deadzone")
        delta = max(-self.max_delta, min(self.max_delta, self.gain_per_z * z_eff))
        return MemberStat(member, n, n_eff, mean, z, 1.0 + delta, True, "")

    # ------------------------------------------------------------- persistence
    def flush(self, force: bool = False) -> bool:
        """Atomic, debounced snapshot write. Safe to call every cycle from a worker thread."""
        if self.persistence_path is None:
            return False
        with self._lock:
            if not self._dirty:
                return False
            mono = time.monotonic()
            if not force and (mono - self._last_flush_mono) < self.flush_interval_s:
                return False
            state = self._snapshot_locked()
            self._dirty = False
            self._last_flush_mono = mono
        # serialise + write OUTSIDE the lock so on_cycle() is never blocked by disk I/O
        path = self.persistence_path
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(state, fh, separators=(",", ":"))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except Exception:
            with self._lock:
                self._dirty = True
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return True

    def _snapshot_locked(self) -> Dict[str, Any]:
        return {
            "schema": SCHEMA_VERSION,
            "horizon_s": self.horizon_s,
            "samples": [[s.symbol, s.regime, s.decision_ts, s.realized_ts, s.r_atr, dict(s.votes)]
                        for s in self._samples],
            "pending": [[p.symbol, p.regime, p.bar_ts, p.decision_ts, p.entry_price, p.atr, dict(p.votes)]
                        for lst in self._pending.values() for p in lst],
            "last_bar_ts": dict(self._last_bar_ts),
            "counters": dict(self.counters),
        }

    def load(self) -> None:
        assert self.persistence_path is not None
        try:
            with open(self.persistence_path, "r", encoding="utf-8") as fh:
                st = json.load(fh)
        except (OSError, ValueError):
            return
        if st.get("schema") != SCHEMA_VERSION or float(st.get("horizon_s", -1)) != self.horizon_s:
            return                                  # different horizon => different experiment; start clean
        with self._lock:
            for sym, reg, dts, rts, r, votes in st.get("samples", []):
                self._samples.append(_Sample(sym, reg, float(dts), float(rts), float(r),
                                             {k: float(v) for k, v in votes.items()}))
            for sym, reg, bts, dts, ep, atr, votes in st.get("pending", []):
                self._pending.setdefault(sym, []).append(
                    _Pending(sym, reg, float(bts), float(dts), float(ep), float(atr),
                             {k: float(v) for k, v in votes.items()}))
            self._last_bar_ts.update({k: float(v) for k, v in st.get("last_bar_ts", {}).items()})
            for k, v in st.get("counters", {}).items():
                if k in self.counters:
                    self.counters[k] = int(v)

    # ------------------------------------------------------------ observability
    def summary(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "samples": len(self._samples),
                "pending": sum(len(v) for v in self._pending.values()),
                "counters": dict(self.counters),
                "horizon_s": self.horizon_s,
                "min_gap_s": self.min_gap_s,
            }

    def _count(self, key: str) -> None:
        with self._lock:
            self.counters[key] += 1


def _ok(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False
