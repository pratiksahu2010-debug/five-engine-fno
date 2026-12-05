# Five-Engine F&O Bot — Architecture Blueprint

## 1. Objective

Port the working application architecture from `pratiksahu2010-debug/nse_upstox_signal_bot` into this repository. Preserve its existing operational design and infrastructure. The new work is primarily the design, implementation, and validation of five independent signal engines:

1. A — EMA crossover
2. D — Donchian breakout
3. G — Opening-range breakout
4. Morning V1 — morning trend breakout
5. Hybrid — EMA/VWAP/ADX setup

Do not redesign the broker, WebSocket, scheduler, database, Telegram, option-resolution, or deployment architecture unless a concrete compatibility issue requires a small change. This is a signal-engine replacement/extension, not a new infrastructure stack.

The bot is signal-only. Never place, modify, or cancel broker orders.

## 2. Existing architecture to preserve

The source application has been inspected. Its actual data and runtime design is:

- **Python 3.11 + FastAPI**, started through the existing Gunicorn/Uvicorn single-worker pattern.
- **Upstox REST is the source of completed 5-minute OHLCV candles and instrument-master data.**
- **Upstox Market Data Feed V3 WebSocket is supplementary**: live quote cache and feed-health observations, including selected option quotes. It does not trigger signals and does not replace REST candle retrieval.
- **Neon PostgreSQL** is the persistent store, with schema migrations, unique signal deduplication, persisted per-symbol lifecycle state, notification outbox, and outcomes.
- **Telegram Bot API getUpdates long polling**; no webhook.
- **Render** runs the existing one-web-service design. One Gunicorn worker is required because scheduler and Telegram polling are in-process.
- The existing Upstox client contains request pacing/rate limiting, retry/circuit handling, instrument master resolution, historical/intraday candle methods, option contracts/chains, and optional quote methods.
- The existing scanner uses a fixed validated 150-underlying universe, scheduled 5-minute boundaries, fetch delay, stale-bar suppression, bounded parallel REST fetches, warm-up history, diagnostics, and persisted signal lifecycle.
- Existing option selection, Telegram formatting/delivery, outcome tracking, training/feedback controls, health/readiness endpoints, tests, and GitHub Actions are reusable infrastructure.

**There is no Dhan failover in the inspected source architecture. Do not add Dhan, Dhan credentials, Dhan adapters, a provider failover layer, or Dhan environment variables.** Upstox remains the provider used by this bot.

The source code's current production signal path is Normal-only. Reuse its infrastructure and orchestration patterns, not its old Normal strategy rules as a hidden gate.

## 3. Reuse map — source application to this repository

| Source module | Reuse in this project |
|---|---|
| `app/web.py` | FastAPI startup/shutdown, health/readiness, admin and status endpoints |
| `app/config.py` | IST, environment parsing, Upstox/Neon/Telegram settings, scheduler and request limits; replace Normal-only strategy settings with five engine configs |
| `app/scheduler.py` | Five-minute boundary scheduler, fetch delay, late-wake/stale-signal policy, auth diagnostics |
| `app/engine.py` | Scanner orchestration, bounded symbol fetches, indicator preparation, per-engine evaluation, dedupe, persistence, dispatch, tracking and diagnostics; replace Normal-only registry with five engines |
| `app/upstox.py` | The single Upstox REST client, rate limiter, instrument master, completed candles, option contract/chain and optional quote access |
| `app/market_stream.py` | Upstox V3 WebSocket quote cache, reconnect/resubscription and feed-health diagnostics; never a signal trigger |
| `app/indicators.py` | Existing validated EMA/RSI/ADX/DI/ATR/VWAP feature calculations; extend only for features the five engines actually need |
| `app/common.py` | Shared symbol, signal, feature/context and risk-level types; preserve compatible interfaces where practical |
| `app/db.py` | Neon/Postgres schema migration, signal dedupe, state, outbox, feedback and outcome persistence |
| `app/universe.py`, `app/symbols.py` | Validated static universe and Upstox option-contract resolution |
| `app/options.py` | Option quote normalization, optional liquidity checks and premium tracking |
| `app/telegram.py`, `app/telegram_polling.py` | Existing message formatting, batched delivery, long polling, feedback and research commands |
| `app/tracker.py` | Existing signal outcome, MFE/MAE and time-to-target tracking |
| `app/training.py`, `app/entry_training.py` | Existing bounded offline research and entry-quality analysis, retained separately from signal generation |
| `render.yaml`, `requirements.txt`, `.env.example`, `.github/workflows/` | Reuse the existing runtime/dependency/deployment/test conventions; review names and required settings for this repository |

The shared runtime modules listed above have now been copied into this repository. The new `app/engine.py` is a five-engine scanner orchestrator rather than a copy of the old Normal-only evaluation loop. The five strategy modules live in `app/signal_engines/`. Copying code does not establish production readiness: integration tests, historical replay, and out-of-sample validation remain mandatory.

## 4. Target changes: signal engines only

Use a shared engine contract such as:

- Input: symbol metadata, ascending validated completed 5-minute OHLCV history, one immutable feature snapshot, IST session date, and engine-owned state.
- Output: zero or one candidate signal for that engine/symbol/bar, plus a stable rejection reason for diagnostics.
- State: independent per engine, symbol, and session; persisted through the existing database state mechanism.
- Identity: engine ID, symbol, side, and completed-bar timestamp. Keep the strategy version in the signal snapshot/details so results can be compared without breaking existing deduplication.
- Risk: return underlying reference entry/SL/targets using the established signal and tick-rounding conventions. Do not execute orders.
- Independence: no engine imports another engine, reads another engine's mutable state, or uses another engine's signal as a gate.

The scanner calculates shared indicators once per symbol/bar, then calls each enabled engine independently. One engine's rejection must not suppress another engine's candidate. Preserve all overlapping engine signals for research; handle portfolio overlap separately in analysis.

Suggested signal modules:
- `app/engines/ema_crossover.py`
- `app/engines/donchian.py`
- `app/engines/opening_range.py`
- `app/engines/morning_v1.py`
- `app/engines/hybrid.py`

Keep shared feature/risk helpers outside those modules. Do not retain the old Normal score gate as a global filter.

## 5. Initial engine research specifications

These are the initial rules to implement and test. Keep parameters in engine-specific configuration; do not let one engine's threshold silently alter another.

### A — EMA crossover
- Completed 5-minute candles only.
- Fresh EMA 9/21 cross within the prior 1–3 completed bars of the same session.
- CALL: bullish cross, close above session VWAP, RSI 52–68, ADX >= 20, +DI > -DI.
- PUT: bearish cross, close below session VWAP, RSI 32–48, ADX >= 20, -DI > +DI.
- Engine-specific cooldown and one-signal-per-bar dedupe.

### D — Donchian breakout
- Prior 12 completed bars define the channel; exclude the current bar.
- CALL: fresh close above prior channel high, bullish EMA/VWAP alignment, RSI > 55, ADX > 18, RVOL >= 1.5.
- PUT: fresh close below prior channel low, bearish EMA/VWAP alignment, RSI < 45, ADX > 18, RVOL >= 1.5.
- Reject a breakout if the preceding completed bar was already outside the same channel. No repeated alerts for an already-established breakout.

### G — Opening-range breakout
- First three completed 5-minute bars define the 09:15–09:30 IST opening range.
- No breakout evaluation until all three bars are complete and valid.
- CALL: close breaks above OR high with EMA9 > EMA21, close > VWAP, and directional RSI/ADX/DI confirmation.
- PUT: inverse conditions below OR low.
- Reset range state on each new trading session. Never build the range from incomplete bars.

### Morning V1 — morning trend breakout
- Signal candle close from 09:45 through 11:00 IST.
- Fresh break of prior 20-bar high/low, excluding the current candle.
- EMA9/21 and VWAP alignment, RVOL > 1.5, ADX > 28, and directional DI.
- Latest fully completed 15-minute close versus EMA20 must agree with direction. Construct/use only completed 15-minute bars; no look-ahead.
- Candle body >= 50% of range; close in outer 30% of range; breakout extension <= 0.75 ATR.
- One signal per symbol per session.
- Report the native 2.5 ATR stop as a separate Morning V1 experiment; do not silently mix it with the common baseline.

### Hybrid
- Completed 5-minute bars; fresh directional EMA cross, VWAP alignment, and directional DI.
- ADX >= 30; CALL RSI 55–62; PUT RSI 35–50.
- ATR percentage <= 0.40%; EMA gap <= 0.05%; time window 10:00–14:00 IST.
- CALL additionally requires RVOL >= 1.0 and VWAP distance <= 0.30%.
- PUT tier A when RVOL >= 1.0 OR VWAP distance <= 0.30%; otherwise tier B. Preserve A/B tier identity in metrics.

Treat these as research starting specifications. Confirm them against the user's historical research artifacts and deterministic fixtures before any live alert integration.

## 6. Shared indicators and candle integrity

Reuse the existing indicator implementation as the baseline:
- EMA 9/21 and EMA21 slope
- Session-reset VWAP
- RSI(14)
- Wilder ADX(14), +DI and -DI
- ATR(14), ATR percentage
- RVOL/time-of-day volume ratio
- EMA cross age/count and candle body/close-position/range metrics

Add prior-N high/low, Donchian, opening-range and completed 15-minute context in a causal manner. Preserve the existing data validation rules: ascending timestamps, no duplicates, finite OHLCV, valid OHLC ranges, non-negative volume, sufficient warm-up history, IST session boundaries, and stale-bar suppression.

**Signal source of truth:** Upstox REST completed 5-minute candles. WebSocket ticks are supplementary quote/feed-health data only. Never create a signal from a live tick or a partially formed candle.

## 7. Persistence, notifications and research

Reuse the existing Neon schema/migration and persistence patterns where possible:
- Keep the existing signal uniqueness/deduplication model, using distinct engine/module IDs.
- Persist each engine's lifecycle state independently; do not share the Normal state key.
- Preserve notification outbox/retry and Telegram batching.
- Preserve feedback labels, feature snapshots, MFE/MAE, bars held, and outcome tracking.
- Keep training/proposal workflows offline or shadow-only; they must not automatically modify live engine parameters.
- Keep option selection and quote tracking as existing supporting infrastructure. Underlying OHLCV backtests are not option-premium P&L; option-premium claims require historical candles/quotes for the actual contracts and realistic costs.

## 8. Validation

For each engine, separately run:
1. Unit tests for every gate, edge case, session reset and freshness rule.
2. Historical replay on the same validated completed 5-minute dataset.
3. Chronological train/validation/final-test split; never tune on final test.
4. Metrics: sample size, win rate, expectancy in R, profit factor, max drawdown, average win/loss, MFE/MAE, holding time, symbol/session concentration, and overlapping signals.

Common comparison baseline: next 5-minute bar open entry, 1.2 ATR stop, 1.5R target, maximum 12 bars, no overnight, stop-first same-bar collision, session-end exit. Morning V1's 2.5 ATR native stop is reported separately. Do not claim positive expectancy or a target win rate until reproduced on held-out data with adequate sample size.

## 9. Implementation order

1. Port the existing working application architecture and tests into this repository, preserving the Upstox-only feed, REST candle path, Neon, Telegram polling, option utilities, scheduler, FastAPI and Render conventions.
2. Remove/omit the old Normal signal module from the new runtime path. Keep only shared indicator, signal contract, risk, state and infrastructure utilities that are still needed.
3. Add engine A and its unit/replay tests.
4. Add D and its tests.
5. Add G and its tests.
6. Add Morning V1 and its tests.
7. Add Hybrid and its tests.
8. Wire all five engines into the existing scanner independently; validate persistence, dedupe, diagnostics and alert routing.
9. Run the full existing and new test suite. Do not deploy until separately authorized.

## 10. Non-negotiable constraints

- Upstox only; no Dhan failover or Dhan-specific configuration.
- REST completed 5-minute candles trigger signals; Upstox V3 WebSocket remains supplementary.
- No order placement, modification, or cancellation.
- No branch creation; commit directly to the default branch.
- No Render deployment/restart or environment/secret changes without explicit approval.
- No incomplete-candle evaluation, look-ahead, or stale signal dispatch.
- No shared mutable state or cross-engine gating.
- Keep secrets out of Git and logs.


## 9. Implementation status (2026-12-05)

### Ported from the legacy repository

The following source modules now exist in this repository: `app/config.py`, `app/common.py`, `app/indicators.py`, `app/upstox.py`, `app/market_stream.py`, `app/MarketDataFeedV3_pb2.py`, `app/db.py`, `app/universe.py`, `app/symbols.py`, `app/options.py`, `app/scanner_lease.py`, `app/telegram.py`, `app/telegram_polling.py`, `app/tracker.py`, `app/training.py`, `app/entry_training.py`, `app/scheduler.py`, and `app/web.py`. The original Morning V1 research implementation and specification are retained as a research reference.

### New five-engine runtime

- `app/engine.py` fetches one completed 5m dataset per underlying, computes the shared indicator snapshot once, then evaluates each enabled engine independently.
- Each engine uses its own stable ID, version, rejection reasons, and per-engine DB deduplication.
- G and Morning V1 enforce one signal per symbol per session. The common runtime enforces the 09:20–15:00 IST entry window and completed-candle freshness.
- Option resolution checks nearby contracts and quote liquidity when quotes are available. If no quote-verified candidate exists, the nearest-ATM contract is explicitly labelled `ATM_FALLBACK_UNVERIFIED`; when strict liquidity checks are enabled, unverified fallback is suppressed.
- Five independent environment switches are provided: `ENABLE_ENGINE_A`, `ENABLE_ENGINE_D`, `ENABLE_ENGINE_G`, `ENABLE_MORNING_V1`, and `ENABLE_HYBRID`. All default to `0`; explicitly enable only after that engine passes chronological replay and untouched holdout review.
- The old `mod_normal.py` signal module is deliberately not copied or imported by the new scanner. Legacy Normal settings remain only as compatibility definitions in the copied config module and do not gate the new engines.

### Test status and next gates

Focused unit tests exist for A, D, G, Morning V1, and Hybrid. GitHub Actions compiles the application and runs pytest. Resolve any CI failures before considering the runtime integrated. After unit/contract tests pass, run chronological replay with the recorded 3-month 5m dataset, preserve a final untouched holdout, compare each engine separately and in combination, and inspect option-premium data separately from underlying-price R results.

No Render deployment, restart, credential change, or Neon/Render environment mutation is authorized by these code changes.
