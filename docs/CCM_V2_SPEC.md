# CCM v2 + TimesFM Bridge v2 — Specification (shadow-only)

Replaces the v1 P0/P1 package (`counterfactual_memory.py`, `jsd_diversity_guard.py`,
`p0_p1_integration.py`). v1 is **not** to be wired in. JSD guard is deferred (see §5).

## 1. What was wrong with v1 (measured, not assumed)
| Finding | Evidence |
|---|---|
| Bridge used keys the real service never returns and ignored `is_valid` | real valid +14.2 bps forecast -> `HOLD 0 bps active`; `is_valid=False` -> identical output |
| One record per 5-second cycle | 500-record window = 41.7 min of one symbol (~4 min with 10 symbols) = ~2.8 independent 15-min windows |
| Estimator fits noise | members with **zero** edge moved +-35-50% (0.65-1.52) in 24 h; hour-to-hour rank correlation +0.08 |
| No power | a member that is right 70% of the time was ranked first in 0/10 runs |
| Persistence | 6.4 MB JSON rewrite on every settle, ~317 ms, inside the lock (~63% of a core at 2 settles/s) |
| JSD guard | the council has no critique/revision loop; 4-agent normalised JSD tops out at 0.75 |

## 2. TimesFM bridge (`backend/core/timesfm_bridge.py`)
* Input = exactly what `CachedTimesFMService.get_features` returns: `timesfm_alpha_delta`,
  `forecast_momentum_slope`, `forecast_variance_risk`, `is_valid` (+ `forecast_vector`, `last_close`).
* Any absent key -> `MISSING("schema_mismatch:...")`; `is_valid` not `True` -> `MISSING("model_invalid")`;
  non-finite / bad price / |alpha| > 300 bps -> `MISSING`. MISSING never produces a payload and the
  council keeps reporting `timesfm` as missing (as `agent_council.py` documents).
* Horizon is 10 bars of the analyst timeframe (H1 -> 36 000 s). `expected_move_bps = alpha * 1e4`.
* Spread is converted to bps once (`spread_pips_to_bps`, MT5 `tick["spread"]` is in pips here). A forecast
  must beat `2 x spread` (round trip) by `min_net_edge_bps` or the opinion is an active **HOLD**.
  Slope must agree with alpha or the opinion is an active HOLD.
* Confidence = monotone transform of net edge in [0.5, 0.9]; **not calibrated**.
* `post_enabled=False` by default: compute + log only. `maybe_post` posts only an ACTIVE payload.
* `maybe_post` never posts a HOLD (`post_hold=False`). Measured on `institutional/consensus_engine.py`: a HOLD adds its
  weight to `active_weight` with zero numerator, so a TimesFM HOLD (0.35) would cap |score| at 0.50 < 0.75 and veto all
  BUY/SELL. Abstain-by-absence leaves consensus byte-for-byte unchanged (pinned by `tests/test_consensus_hold_semantics.py`).
  Changing ConsensusEngine's HOLD semantics instead was rejected: it flips `rf BUY 0.9 + sentiment HOLD` from HOLD to BUY
  and feeds `council_would_block` -> reflections/thresholds.
* `ccm_vote()` returns +1 / -1 / 0 for BUY / SELL / HOLD and `None` for MISSING (absent != abstain).

## 3. Contribution Memory (`backend/core/contribution_memory.py`)
1. **Sampling**: one sample per `(symbol, bar_ts)` and at least `min_gap_s` (= horizon) after the previous one
   -> non-overlapping outcomes. `on_cycle()` can be called every 5 s; duplicates are free.
2. **Outcome**: `(price_at_horizon - entry) / ATR`, clipped at +-3. Settled only at `decision + horizon`
   (embargo) and only within `max_settle_lateness_s`; late settlements are discarded.
3. **Beta removal**: `excess = vote * r - mean(vote_j * r over members present in that sample)`.
4. **Statistic**: decayed (half-life 168 h) weighted mean / SE with `n_eff = Kish / dependence_factor (2.0)`.
5. **Multiplier**: `1 + clip(0.15 * softthreshold(z, 1.5), +-0.30)`, then renormalised over all members with
   enough data so `sum(base * m)` is preserved. Members with `n_eff < 30` stay exactly 1.0.
6. **Output is a `Proposal` only.** The module imports nothing from the live adaptation path (tested).
7. **Persistence**: compact JSON, atomic replace, written outside the lock, debounced (60 s), clean when idle.

### Parameter that MUST be measured: `horizon_s`
Default 4 h is a placeholder. Set it to the **median lifetime of closed baskets** from the trade history.
A wrong horizon scores votes against a return nobody trades.

## 4. Validation (`python -m backtest.ccm_validation_sim`) — synthetic, estimator-only
H1 bars, shared factor (50% variance) + idiosyncratic noise, 3 symbols, 30 days, 4-bar horizon, 3 duplicate
cycles per bar. Parameters were chosen on seeds 0-19; numbers below are **held-out seeds 1000-1039**.

| Scenario | Result |
|---|---|
| Zero-edge members | mean |multiplier-1| = 0.003, worst single member 0.11 (v1: 0.35-0.5) |
| Planted 70% accuracy member | ranked #1 in 40/40, mean multiplier 1.22 (v1: 0/10) |
| Planted 60% | ranked #1 in 82%, mean multiplier 1.08 |
| Planted 55% | not detectable in 30 days (by design: dead zone) |
| 10 days, 70% | ranked #1 in 97.5% |

Limits: Gaussian returns (no fat tails / volatility clustering), a guessed `dependence_factor`, votes that
persist half a bar. This certifies the **estimator**. It says nothing about whether your real members have edge.

## 5. Out of scope / deferred
* **JSD diversity guard**: no revision loop exists in `council/`. Revisit only if an LLM debate layer is added;
  if so, compare against raw (pre-debate) votes and calibrate thresholds for the actual agent count.
* **Applying multipliers**: forbidden in this phase. Promotion path (later, separate decision) is solely
  `ChampionChallengerManager.propose_challenger` (step cap, probation, auto-rollback) — never a second path.

## 6. Promotion gate (documentation only — do not implement now)
All of: >= 30 days of shadow logs; >= 300 settled samples; `eligible=True`; week-over-week Spearman of the
z-vectors > 0.3; at least one member with |z| > 2.5; proposal passes through `propose_challenger`. For TimesFM:
if its |z| stays < 1.5 after the same sample size, it stays `missing` in the council.
