# CCM v2 + TimesFM Bridge v2 (Shadow-Only) — Evaluation Report

**Date:** 2026-12-03  
**Base Branch:** `fix/phase1e-grid-firewall` (`7ec149c`, user-approved over `ae2cca8` to retain `phase1d` `49c28ad` + `phase1e` `7ec149c`)  
**Feature Branch:** `feat/ccm-v2-shadow`

---

## 1. Branch & `git diff --stat`

Commits created on `feat/ccm-v2-shadow` atop `7ec149c`:
- `225ec7a` — `feat(ccm-v2): add TimesFM bridge v2, ContributionMemory v2, validation sim, and spec`
- `9017a07` — `feat(ccm-v2): calibrate CCM_HORIZON_S=10040 and add shadow feature flags`
- Report commit — adds `reports/ccm_v2_shadow_report.md`

`git diff --stat 7ec149c..9017a07`:

```text
 .env.example                        |   4 +
 backend/config.py                   |   5 +
 backend/core/contribution_memory.py | 453 ++++++++++++++++++++++++++++++++++++
 backend/core/timesfm_bridge.py      | 256 ++++++++++++++++++++
 backtest/ccm_validation_sim.py      | 145 ++++++++++++
 docs/CCM_V2_SPEC.md                 |  70 ++++++
 tests/test_contribution_memory.py   | 220 +++++++++++++++++
 tests/test_timesfm_bridge.py        | 152 ++++++++++++
 8 files changed, 1305 insertions(+)
```

Plus `reports/ccm_v2_shadow_report.md` in the final commit (no existing strategy, voting, execution, council, or ML code was modified).

### V1 Cleanliness Scan

Scanned non-archive repo files (`backend`, `institutional`, `council`, `ml_models`, `backtest`, `tests`, `config`, `core`, `data_layer`, `docs`) for `counterfactual_memory`, `jsd_diversity_guard`, `p0_p1_integration`, and `test_p0_p1_2026_upgrades`:
- **0 v1 files present** and **0 v1 imports anywhere**.
- Only 3 documentation/docstring string mentions exist inside the installed v2 package itself:
  - `backend/core/timesfm_bridge.py:18`
  - `docs/CCM_V2_SPEC.md:3-4`

---

## 2. Test Results

### 2.1 Post-Final-Code-Edit Checks (after `9017a07`)

Executed after the final Python/config edit (`backend/config.py` and `.env.example`, commit `9017a07`):

- **Syntax compilation (`%PY% -m py_compile ...`)**: Passed (`exit code 0`) on `backend/config.py`, `backend/core/timesfm_bridge.py`, `backend/core/contribution_memory.py`, `backtest/ccm_validation_sim.py`, `tests/test_timesfm_bridge.py`, `tests/test_contribution_memory.py`.
- **Dual `config` namespace check**: Confirmed both repo-root `import config` / `import backend.config` and `PYTHONPATH=backend` `import config` expose identical values: `CCM_HORIZON_S=10040`, `CCM_SHADOW_ENABLED=True`, `TIMESFM_BRIDGE_SHADOW=True`, `TIMESFM_BRIDGE_POST=False`.
- **New CCM v2 + Bridge v2 + namespace collision tests** (`PYTHONPATH=. %PY% -m pytest tests/test_timesfm_bridge.py tests/test_contribution_memory.py tests/test_no_package_name_collision.py -q`):
  - **`46 passed in 38.76s`** (20 tests in `test_timesfm_bridge.py` + 20 tests in `test_contribution_memory.py` + 6 tests in `test_no_package_name_collision.py`).
- **`AGENTS.md` regression scripts**:
  - `PYTHONPATH=. %PY% tests/test_system_integrity.py` → `Ran 6 tests in 1.558s` — **`OK`**
  - `PYTHONPATH=. %PY% tests/test_institutional_mas.py` → `Ran 5 tests in 0.002s` — **`OK`**
  - `PYTHONPATH=. %PY% tests/test_code_healing_agent.py` → `Ran 5 tests in 0.244s` — **`OK`**
- **`tests/test_shadow_wiring.py`**: Not created because Step 4 (`market_analyst.py` shadow wiring) was halted by Step 2's stop-gate (see §4 and §6).

### 2.2 Full Test Suite Run (Step 1, commit `225ec7a`)

- Command: `PYTHONPATH=. %PY% -m pytest tests -v --tb=short --durations=10`
- Result: **`432 passed, 2 failed, 1 warning, 50 subtests passed in 629.22s (0:10:29)`**
  - *(Note: this full-suite run was executed on `225ec7a` before adding the 4 unused constants in `backend/config.py` in `9017a07`; targeted tests and `AGENTS.md` regression checks ran after `9017a07`.)*
- **Observed failures (2)**:
  1. **`tests/test_phase0_council.py::test_beta_stop_distance_uses_symbol_point_value`** *(expected unrelated failure on base branch, untouched per §1)*:
     - `AttributeError: 'BetaOrderFlowAgent' object has no attribute '_fvg_min_atr_ratio'`.
  2. **`tests/test_learning_champion_rollback.py::TestLearningAgentAndMarketAnalystIntegration::test_market_analyst_enforces_regime_confidence_boost`** *(unrelated live-DB coupling, documented without modifying the test per user decision)*:
     - Root cause verified in `backend/trading.db` table `agent_reflections`: 4 consecutive `EURUSD` / `STRONG_TREND` losses logged between `2026-11-19` and `2026-11-30` (within the 14-day reflection window) generate `LOW_WR(0%/4) | STREAK(-4) | COUNCIL_WOULD_BLOCK(3)`, raising the effective confidence threshold to `84.0%` and filtering the test's `76.0%` signal because the test does not mock `ma.reflection_reader`.

---

## 3. Estimator Acceptance Simulation Output (`ccm_validation_sim.py`)

Command (`225ec7a`): `PYTHONPATH=. %PY% -m backtest.ccm_validation_sim --seeds 20`

```text
days=30.0 symbols=3 seeds=20 (H1 bars, 4-bar horizon)

ZERO EDGE   : {'runs': 20, 'eligible_rate': 1.0, 'false_move_rate': 0.3, 'mean_other_dev': 0.002, 'worst_other_dev': 0.112}
PLANTED 0.55: {'runs': 20, 'eligible_rate': 1.0, 'false_move_rate': 0.3, 'mean_other_dev': 0.009, 'worst_other_dev': 0.104, 'top1_rate': 0.3, 'mean_rank': 3.775, 'mean_planted_mult': 1.023, 'mean_planted_z': 1.289}
PLANTED 0.60: {'runs': 20, 'eligible_rate': 1.0, 'false_move_rate': 0.55, 'mean_other_dev': 0.029, 'worst_other_dev': 0.168, 'top1_rate': 0.85, 'mean_rank': 1.6, 'mean_planted_mult': 1.091, 'mean_planted_z': 2.313}
PLANTED 0.70: {'runs': 20, 'eligible_rate': 1.0, 'false_move_rate': 0.9, 'mean_other_dev': 0.069, 'worst_other_dev': 0.207, 'top1_rate': 1.0, 'mean_rank': 1.0, 'mean_planted_mult': 1.219, 'mean_planted_z': 4.693}
```

Matches prompt expectations (`ZERO EDGE worst_other_dev = 0.112` vs `~0.11`; `PLANTED 0.70 top1_rate = 1.0` = 100%).

---

## 4. Replay Baseline (`real` vs `invert` vs `random` Seeds 1..20) & Verdict

### 4.1 Test Configuration

- Script: `backtest/replay_backtest.py run --oos-fraction 0.3 --commission-per-lot 7 --default-spread-pips 1.0`
- Dataset: Existing offline CSVs in `data/replay/` (`10/10` warmup=200 caches present in `backtest/out_cache/`):
  - Period: `2025-11-25 07:00:00` to `2026-11-25 06:00:00` (`6216` H1 bars; `12105` signals passing pipeline)
  - Symbols: `AUDUSD, EURGBP, EURJPY, EURUSD, GBPJPY, GBPUSD, NZDUSD, USDCAD, USDCHF, USDJPY`
  - IS / OOS split: `in_sample` ends and `out_of_sample` starts at `2026-08-07 14:00:00` (last 30%)
  - Costs: `data/replay/*.csv` carries per-bar `spread_pips` (median 0.0–0.3 raw ICMarkets pips; `--default-spread-pips 1.0` fills missing/NaN entries only) plus `--commission-per-lot 7` (`$7/lot` round-turn commission).
  - Caveat printed by `replay_backtest.py`: `NOTE: grid + hedge firewall mode is NOT simulated; this replay runs the previous basket rules.`

### 4.2 Full 22-Run Table (All Baskets & OOS Slice)

*(Metrics below are at **basket** granularity from `report.json['all']['baskets']` and `report.json['out_of_sample']['baskets']`, plus `max_equity_drawdown_pct`.)*

| Run | All `n` | All Net (`$`) | All PF | All Exp (`$/basket`) | All WR | Max DD (`%`) | OOS `n` | OOS Net (`$`) | OOS PF | OOS Exp (`$/basket`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`real`** | **2088** | **-208.53** | **0.915** | **-0.0999** | **62.50%** | **30.28%** | **631** | **-1.28** | **0.998** | **-0.0020** |
| **`invert`** | 2133 | -110.21 | 0.954 | -0.0517 | 63.06% | 19.71% | 654 | -162.77 | 0.788 | -0.2489 |
| `random_s1` | 1766 | -95.40 | 0.953 | -0.0540 | 65.97% | 12.26% | 521 | -98.20 | 0.846 | -0.1885 |
| `random_s2` | 1840 | -157.54 | 0.928 | -0.0856 | 64.67% | 17.37% | 537 | -31.41 | 0.949 | -0.0585 |
| `random_s3` | 1838 | +13.35 | 1.006 | +0.0073 | 65.67% | 14.16% | 536 | -16.25 | 0.974 | -0.0303 |
| `random_s4` | 1840 | -347.09 | 0.852 | -0.1886 | 62.99% | 36.27% | 547 | -59.02 | 0.910 | -0.1079 |
| `random_s5` | 1844 | -164.00 | 0.925 | -0.0889 | 65.24% | 20.51% | 532 | -42.68 | 0.933 | -0.0802 |
| `random_s6` | 1861 | -63.18 | 0.971 | -0.0340 | 65.56% | 12.57% | 542 | -60.68 | 0.908 | -0.1120 |
| `random_s7` | 1813 | -120.95 | 0.943 | -0.0667 | 65.09% | 23.53% | 531 | +56.59 | 1.099 | +0.1066 |
| `random_s8` | 1820 | -94.66 | 0.956 | -0.0520 | 64.95% | 19.09% | 542 | -28.81 | 0.954 | -0.0532 |
| `random_s9` | 1769 | -164.65 | 0.920 | -0.0931 | 64.84% | 18.89% | 496 | -115.82 | 0.804 | -0.2335 |
| `random_s10` | 1790 | -25.22 | 0.988 | -0.0141 | 65.81% | 12.45% | 538 | +10.75 | 1.018 | +0.0200 |
| `random_s11` | 1807 | -295.01 | 0.870 | -0.1633 | 62.26% | 30.68% | 500 | -68.90 | 0.882 | -0.1378 |
| `random_s12` | 1882 | -294.80 | 0.871 | -0.1566 | 64.19% | 30.21% | 539 | -148.54 | 0.786 | -0.2756 |
| `random_s13` | 1807 | -199.01 | 0.908 | -0.1101 | 65.19% | 24.18% | 533 | +0.24 | 1.000 | +0.0005 |
| `random_s14` | 1810 | -263.51 | 0.882 | -0.1456 | 64.59% | 29.87% | 543 | +3.84 | 1.006 | +0.0071 |
| `random_s15` | 1856 | -360.71 | 0.842 | -0.1944 | 63.04% | 37.39% | 520 | -112.16 | 0.822 | -0.2157 |
| `random_s16` | 1873 | -200.49 | 0.911 | -0.1070 | 63.80% | 22.47% | 545 | -36.04 | 0.942 | -0.0661 |
| `random_s17` | 1846 | -168.09 | 0.924 | -0.0911 | 63.87% | 18.27% | 538 | -51.60 | 0.919 | -0.0959 |
| `random_s18` | 1818 | -56.75 | 0.973 | -0.0312 | 64.80% | 9.38% | 537 | -36.82 | 0.942 | -0.0686 |
| `random_s19` | 1852 | -273.92 | 0.878 | -0.1479 | 64.09% | 28.98% | 518 | -68.54 | 0.888 | -0.1323 |
| `random_s20` | 1813 | -248.97 | 0.888 | -0.1373 | 63.87% | 26.08% | 539 | -87.70 | 0.864 | -0.1627 |

### 4.3 `real` Position Inside the 20-Seed `random` Distribution

| Metric | Random Min | Random Median | Random Mean (SD) | Random Max | `real` | `real` Percentile (<=) | `real` z-score | `invert` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Full Net (`$`) | -360.71 | -166.37 | -179.03 (107.00) | +13.35 | **-208.53** | **35.0%** (rank 7–8 / 20) | **-0.28** | -110.21 |
| Full Profit Factor | 0.842 | 0.922 | 0.919 (0.046) | 1.006 | **0.915** | **45.0%** (rank 9–10 / 20) | **-0.10** | 0.954 |
| Full Expectancy (`$`) | -0.1944 | -0.0921 | -0.0977 (0.0579) | +0.0073 | **-0.0999** | **45.0%** (rank 9–10 / 20) | **-0.04** | -0.0517 |
| Max Drawdown (`%`) | 9.38% | 21.49% | 22.23% (8.17%) | 37.39% | **30.28%** | **85.0%** (worse than 16/20) | **+0.99** | 19.71% |
| In-Sample Net (`$`) | -288.07 | -136.20 | -129.44 (95.59) | +29.60 | **-207.25** | **20.0%** (rank 4–5 / 20) | **-0.81** | +52.57 |
| OOS Net (`$`) | -148.54 | -47.14 | -49.59 (48.87) | +56.59 | **-1.28** | **80.0%** (rank 16–17 / 20) | **+0.99** | -162.77 |
| OOS Profit Factor | 0.786 | 0.926 | 0.922 (0.077) | 1.099 | **0.998** | **80.0%** (rank 16–17 / 20) | **+0.98** | 0.788 |

### 4.4 Verdict

**`real` is NOT distinguishable from `random`.**
- Over the full 1-year replay (`n=2088` baskets), `real` (`-208.53$`, `PF=0.915`) underperforms both the random median (`-166.37$`, `PF=0.922`) and `invert` (`-110.21$`, `PF=0.954`), falling at the **35th percentile** of random net P&L (`z = -0.28`) with drawdown (`30.28%`) worse than 16/20 random seeds.
- Even in the 30% OOS slice (`2026-08-07` onward), `real` (`-1.28$`, `PF=0.998`, **80th percentile**, `z = +0.99`) remains well inside the random band — beaten by 4 random seeds (`random_s7` `+56.59$`, `random_s10` `+10.75$`, `random_s14` `+3.84$`, `random_s13` `+0.24$`), while IS (`-207.25$`, **20th percentile**) is symmetric on the downside (`invert` shows the mirror `+52.57$` IS / `-162.77$` OOS).
- Per **Prompt §2** (*"Do not proceed to step 4 if `real` is inside the random band; finish steps 3, 5 and report."*), **Step 4 (`market_analyst.py` shadow wiring) was halted and not executed**.

---

## 5. Closed-Trade Lifetime Distribution & Chosen `CCM_HORIZON_S`

Queried `backend/trading.db` (`2026-12-03T22:55:27Z`) matching `learning_agent._analyze_history` (`status='CLOSED'`, `closed_at >= now - 60 days`, `profit_usd IS NOT NULL`; 60d cutoff `2026-10-04 22:55:27`).
Because `trades` (24 columns) has no `basket_id` column, same-symbol overlapping intervals `[opened_at, closed_at]` were merged into single symbol baskets.

### 5.1 Observed Distributions (seconds)

| Cohort | Metric | `n` | p10 (s) | Median (s) | p90 (s) | Mean (s) | Min / Max (s) |
|---|---|---:|---:|---:|---:|---:|---:|
| **60d (`_analyze_history`) — Baskets** (`16` multi-trade) | `closed - opened` | **283** | 729.5 | **10039.7** *(2.79h)* | 92900.4 | 48832.7 | 9.9 / 1022580.0 |
| 60d (`_analyze_history`) — Per-Trade | `closed - opened` | 299 | 712.0 | 9547.8 *(2.65h)* | 80993.7 | 46516.1 | 9.9 / 1022580.0 |
| 60d Baskets — `USD_MAJORS` | `closed - opened` | 152 | 834.4 | 10661.2 | 102453.6 | 53842.4 | 9.9 / 1020757.9 |
| 60d Baskets — `JPY_PAIRS` | `closed - opened` | 90 | 722.8 | 7566.3 | 71194.8 | 39575.8 | 90.5 / 1022580.0 |
| 60d Baskets — `NON_USD_CROSSES` | `closed - opened` | 41 | 711.6 | 8393.1 | 74901.5 | 50579.9 | 111.7 / 954767.6 |
| All-Time (`with profit_usd`) — Baskets (`24` multi-trade) | `closed - opened` | 619 | 41.6 | 6954.0 *(1.93h)* | 114934.5 | 92898.1 | 1.5 / 2375684.2 |
| All-Time (`with profit_usd`) — Per-Trade | `closed - opened` | 650 | 45.3 | 7139.1 *(1.98h)* | 132254.2 | 91272.7 | 1.5 / 2375684.2 |

Data note: `trading.db` contains `1069` total `CLOSED` rows (`2026-06-17` to `2026-12-03`), of which `419` overall (`344` in the 60d window) have `profit_usd IS NULL` (`missing_times=0`, `missing_pnl_lt_1s=1`) and are excluded by `_analyze_history`'s `profit_usd IS NOT NULL` query.

### 5.2 Chosen Setting

- **`CCM_HORIZON_S = 10040`** (`round(10039.7)` clipped to `[3600, 86400]`), set in `backend/config.py` alongside `CCM_SHADOW_ENABLED`, `TIMESFM_BRIDGE_SHADOW`, and `TIMESFM_BRIDGE_POST`.

---

## 6. Latency Numbers (Step 4 Status)

- **Step 4 (`backend/agents/market_analyst.py` shadow wiring + `>= 200`-cycle latency benchmark + `tests/test_shadow_wiring.py`) was NOT executed**, because Step 2 triggered its stop-gate (`real` inside the `random` band). No files were added under `data/shadow/` and `market_analyst.py` was left unmodified.
- Pre-gate Step 4b read-only timestamp check performed against live `MT5_LIVE` (`52763636@ICMarketsSC-Demo`) verified:
  - Broker server clock offset vs UTC (`1796291910.76`): `tick["time"] = 1796299108` (`+7197.2s`, **UTC+2 = `+7200s`** winter offset).
  - `get_ohlcv("EURUSD", bars=200)` returns a naive `DatetimeIndex` (`tz=None`) in broker server time (`['2026-12-03 09:00:00', '2026-12-03 10:00:00', '2026-12-03 11:00:00']`) **including the forming H1 bar** (whereas `yfinance` returns a UTC-aware index).

---

## 7. Static Findings Required by §5 (No Code Modified)

### 7.1 `institutional/consensus_engine.py` & `institutional/blackboard.py`: `HOLD` Handling & Quorum

1. **`HOLD` dilutes the active weight denominator (`institutional/consensus_engine.py:431-447, 475-476`):**
   - Each active Blackboard entry computes `contribution = numerical_dir * payload.confidence_score * weight`, adds `contribution` to `aggregated_score`, and **unconditionally adds `weight` to `active_weight`** — even when `signal_direction == HOLD` (`numerical_dir == 0.0`). It then normalizes via `aggregated_score / active_weight`.
   - **Consequence:** Posting a `timesfm` `HOLD` (`weight = 0.35`) leaves the numerator unchanged while inflating `active_weight` from `0.35` (`random_forest 0.20 + sentiment 0.15`, with `dqn` missing) to `0.70`. Even with unanimous maximum-confidence `random_forest` + `sentiment` `BUY`, `|aggregated_score|` is capped at `0.35 / 0.70 = 0.50 < _BUY_THRESHOLD (0.75)` (`_SELL_THRESHOLD = -0.75`). **Posting `timesfm` `HOLD` signals mathematically vetoes all `BUY`/`SELL` consensus decisions.**
2. **Two conflicting quorum definitions:**
   - `ConsensusEngine.evaluate()` (`institutional/consensus_engine.py:90, 400-405`) enforces `_MINIMUM_QUORUM = 2` (`active_count < 2` -> `HOLD`).
   - `Blackboard.is_quorum_reached()` (`institutional/blackboard.py:282-287, 655-679`) checks `self.REGISTERED_AGENTS.issubset(active_agents)` where `REGISTERED_AGENTS = frozenset({"timesfm", "dqn", "random_forest", "sentiment"})`, requiring **all 4** registered agents (so it still returns `False` while `dqn` is missing).
3. **Verdict on future posting:** Setting `TIMESFM_BRIDGE_POST=True` later is **unsafe** until `ConsensusEngine.evaluate()` stops counting `HOLD` weights in `active_weight` (or maps `NEUTRAL` out of consensus weighting).

### 7.2 `_analyze_symbol` Coverage & `ContributionMemory.max_settle_lateness_s`

- `MarketAnalystAgent.run_cycle` (`backend/agents/market_analyst.py:92-99`) iterates all `SYMBOLS` every `analyst_interval_sec` (5 s), so active symbols normally reach `settle()` every cycle.
- **Stoppages & silent drops (`backend/core/contribution_memory.py:174-177`):**
  - `max_settle_lateness_s = max(900.0, 0.25 * horizon_s)` evaluates to **`2510.0s` (~41.8 minutes)** at `CCM_HORIZON_S=10040` (or `3600.0s` = 1h at `14400s`).
  - Any symbol removed from `SYMBOLS`, returning early (`len(df) < 60` or `not iv.is_valid()` at `market_analyst.py:184-193`), or hitting a **weekend market close (~48h) / broker outage > 42 min** cannot settle on time: stopped symbols remain in `_pending` (capped only at `max_pending_per_symbol = 16`), and resuming samples past `due_ts + 2510s` are **silently discarded (`late_dropped += 1`, no warning emitted)**.

### 7.3 Alternative `timesfm` Consumers & Key Shapes

- **0 v1 consumers** exist in production/test code.
- **Mismatched key shapes across existing `ml_models/` modules:**
  - `ml_models/timesfm_extractor.py`, `backend/agents/learning_agent.py:622-644`, `backend/agents/market_analyst.py:202-206`, `ml_models/feature_fusion.py:657-668`, `backend/core/timesfm_bridge.py`: `timesfm_alpha_delta`, `forecast_momentum_slope`, `forecast_variance_risk`, `is_valid`.
  - `ml_models/timesfm_predictor.py:420-426`, `ml_models/feature_pipeline_v2.py:699-704`, `ml_models/utils.py:909-929`: `expected_return_delta`, `forecast_trend_direction`, `forecast_vector`, `last_price`, `is_valid`.
  - `ml_models/dqn_prm_env.py:221`: `timesfm_price_delta`.
  - `backend/core/agent_council.py:454-465`: hardcodes `producers_missing = ["timesfm", "dqn"]`.
- **Newly discovered live bug in `ml_models/timesfm_extractor.py`:**
  - `CachedTimesFMService.get_features()` (`lines 111, 960, 970, 976`) imports and calls `ml_models.utils.build_zeroed_forecast_metrics(backend=..., inference_count=0, last_close=0.0)`, whereas `ml_models/utils.py:909-929` defines `build_zeroed_forecast_metrics()` taking **0 arguments**.
  - Verified live: `CachedTimesFMService(enabled=False).get_features("EURUSD", None)` raises **`TypeError: build_zeroed_forecast_metrics() got an unexpected keyword argument 'backend'`** (latent in normal runs while `timesfm_enabled=True` and `len(df) >= 64`, but fails if disabled or `60 <= len(df) < 64`). *(Untouched in this task to respect scope.)*

---

## 8. Open Risks

1. **No baseline directional edge (`real` vs `random`):** Weighting members or adding TimesFM in CCM cannot turn zero/negative entry expectancy (`PF=0.915`, `net=-208.53$`, `35th pct`) into positive expectancy; Step 4 must wait until base signal edge is demonstrated outside the random band.
2. **`ConsensusEngine` `HOLD` dilution bug:** Must be fixed before ever enabling `TIMESFM_BRIDGE_POST=True`.
3. **Weekend / outage sample loss (`max_settle_lateness_s = 2510s`):** At `CCM_HORIZON_S=10040`, weekend closes (~48h) will silently drop pending samples opened in the last ~2.8h of Friday unless market-hours/weekend handling or larger lateness tolerance is configured when CCM is later wired.
4. **`CachedTimesFMService` zeroed-fallback `TypeError`:** Calling `get_features()` with `enabled=False` or short frames raises `TypeError` unless `build_zeroed_forecast_metrics` signature/keys are aligned in a separate bugfix.
5. **DB & replay fidelity gaps:** `419` closed trades (`344` in 60d) lack `profit_usd`; `test_learning_champion_rollback.py` depends on live `backend/trading.db` `agent_reflections`; `replay_backtest.py` warns that Phase 1e `grid_firewall_enabled=True` is not yet simulated.

---

## 9. Exact Commands to Enable / Disable Shadow Flags

In `backend/config.py` and `.env.example`, the three flags default safely to:
- `CCM_SHADOW_ENABLED=true`
- `TIMESFM_BRIDGE_SHADOW=true`
- `TIMESFM_BRIDGE_POST=false`

> **Important:** Because Step 4 (`market_analyst.py`) was **not wired** per Step 2's stop-gate, toggling these environment flags currently has **no runtime side effects** (`Production imports of v2 modules: []`). They prepare the configuration surface for any future Step 4 PR.

### Disable shadow flags in `.env`
```ini
CCM_SHADOW_ENABLED=false
TIMESFM_BRIDGE_SHADOW=false
TIMESFM_BRIDGE_POST=false
```

### Enable shadow logging flags only in `.env` (never enable Blackboard posting)
```ini
CCM_SHADOW_ENABLED=true
TIMESFM_BRIDGE_SHADOW=true
TIMESFM_BRIDGE_POST=false
```

### PowerShell one-liner override for a single backend launch
```powershell
# Disable all shadow flags for current shell session
$env:CCM_SHADOW_ENABLED = "false"
$env:TIMESFM_BRIDGE_SHADOW = "false"
$env:TIMESFM_BRIDGE_POST = "false"

# Verify effective config values from repo root
$PY = "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe"
$env:PYTHONPATH = "."
& $PY -c "import backend.config as c; print(c.CCM_HORIZON_S, c.CCM_SHADOW_ENABLED, c.TIMESFM_BRIDGE_SHADOW, c.TIMESFM_BRIDGE_POST)"
```

---

## 10. Behavior Change Verification

**No trading behavior was changed.**

Verified evidence on `feat/ccm-v2-shadow` (`9017a07` + this report):
1. **Untouched decision/risk/execution code:** `git diff --name-only 7ec149c..HEAD` confirms zero modifications to `backend/core/voting_engine.py`, `council/omega_risk_governor.py`, `backend/core/champion_challenger.py`, `backend/agents/learning_agent.py`, `backend/agents/execution_agent.py`, `backend/agents/monitor_agent.py`, `backend/core/safe_execution_gateway.py`, `backend/agents/market_analyst.py`, or any `institutional/*` file.
2. **Zero production wiring:** Code scan across `backend/`, `institutional/`, `council/`, `ml_models/`, and `config/` returned `Production imports of v2 modules: []`.
3. **Blackboard & Council unchanged:** Runtime check confirms `ShadowCouncil().status()` still reports `'mode': 'shadow'`, `'execution_impact': 'none'`, `'producers_missing': ['timesfm', 'dqn']`, and `TIMESFM_BRIDGE_POST` defaults to `False`.
4. **Tests after final code edit (`9017a07`):** `py_compile` passed, `config` import parity passed (`10040 True True False`), `pytest` passed **`46/46`** on `tests/test_timesfm_bridge.py`, `tests/test_contribution_memory.py`, and `tests/test_no_package_name_collision.py`, and all **`16/16`** `AGENTS.md` integrity/MAS/healing regression tests passed (`test_system_integrity.py` 6/6, `test_institutional_mas.py` 5/5, `test_code_healing_agent.py` 5/5).
