# Five-Engine F&O Bot — Architecture Blueprint

## 1. Mission and safety boundary

Build a modular NSE F&O research and signal platform with five independent engines:
- A — EMA crossover
- D — Donchian breakout
- G — Opening-range breakout
- Morning V1 — morning trend breakout
- Hybrid — EMA/VWAP/ADX setup

The application is signal-only. It must never submit, modify, or cancel broker orders. Historical replay and paper-outcome tracking are research functions, not execution.

## 2. Infrastructure

- Python 3.11
- FastAPI for health, readiness, and controlled research/status endpoints
- Upstox market-data WebSocket as the primary live feed
- Dhan as a controlled market-data/history failover where configured
- Completed 5-minute candles as the only signal trigger input
- Neon PostgreSQL for durable signal, candle, and outcome records
- Telegram Bot API polling (not webhooks) for operator-facing notifications when explicitly enabled
- Render deployment configuration, but no deployment or environment changes as part of repository implementation

WebSocket ticks maintain feed/quote state and may help construct candles. An engine may evaluate only a finalized candle. REST history/fallback must be rate-limited and must not silently mix incomplete or differently adjusted bars.

## 3. Dependency direction

Domain types and indicators are pure Python and have no broker, database, Telegram, or web-framework dependencies.

Engines consume immutable completed-bar feature snapshots and return candidate signals. Each engine owns its configuration, session state, cooldown, and version. Engines must not import or call one another.

Services coordinate candle finalization, feature calculation, independent engine evaluation, persistence, and optional notification.

Adapters implement Upstox, Dhan, Neon/Postgres, and Telegram interfaces. API exposes health/readiness and research controls. Backtesting replays historical data through the same engine interfaces.

## 4. Proposed package layout

    app/
      main.py
      api/
      core/
      domain/
      indicators/
      engines/
        base.py
        ema_crossover/
        donchian/
        opening_range/
        morning_v1/
        hybrid/
      market_data/
        interfaces.py
        candle_builder.py
        websocket/
        history/
        failover.py
      services/
      persistence/
      notifications/
      backtesting/
    tests/
      unit/
      integration/
      fixtures/
    docs/
    scripts/

This is a target layout, not a claim that files already exist. Add modules incrementally and keep each commit testable.

## 5. Engine contracts and initial research rules

All engines receive the same immutable feature snapshot for a symbol and completed 5-minute bar. Engine-specific state is isolated by engine, symbol, and trading session. A signal identity includes engine ID, strategy version, symbol, side, and bar timestamp.

### A — EMA crossover
- Use completed 5-minute bars only.
- Require a fresh EMA 9/21 cross within the prior 1–3 completed bars of the same session.
- CALL: bullish cross, close above session VWAP, RSI 52–68, ADX >= 20, +DI > -DI.
- PUT: bearish cross, close below session VWAP, RSI 32–48, ADX >= 20, -DI > +DI.

### D — Donchian breakout
- Prior 12 completed bars define the channel; exclude the current bar.
- CALL: fresh close above prior channel high, bullish EMA/VWAP alignment, RSI > 55, ADX > 18, RVOL >= 1.5.
- PUT: inverse conditions, RSI < 45.
- A bar already outside the channel before the current bar is not a fresh breakout.

### G — Opening-range breakout
- First three completed 5-minute bars form the 09:15–09:30 IST opening range.
- Do not evaluate a breakout until the range is complete.
- Require close beyond the relevant range boundary, EMA 9/21 and VWAP alignment, and directional RSI/ADX/DI confirmation.
- Reset range state each trading session.

### Morning V1 — morning trend breakout
- Signal candle close must be between 09:45 and 11:00 IST.
- Require a fresh break of prior 20-bar high/low, excluding the current bar.
- Require EMA 9/21 and VWAP alignment, RVOL > 1.5, ADX > 28, and directional DI.
- Require a fully completed 15-minute close versus EMA20 bias; never use a partially formed 15-minute candle.
- Candle body >= 50% of range; close in outer 30% of range; extension <= 0.75 ATR.
- Maximum one signal per symbol per session.
- Evaluate the native 2.5 ATR stop as a separately reported experiment.

### Hybrid
- Completed 5-minute bars only; fresh directional EMA cross, VWAP alignment, and directional DI.
- ADX >= 30; CALL RSI 55–62; PUT RSI 35–50.
- ATR percentage <= 0.40%; EMA gap <= 0.05%; time window 10:00–14:00 IST.
- CALL additionally requires RVOL >= 1.0 and VWAP distance <= 0.30%.
- PUT tier A when RVOL >= 1.0 OR VWAP distance <= 0.30%; otherwise tier B. Keep tiers separate in results.

These are starting research specifications. Validate them against supplied research data and fixtures before treating them as production rules.

## 6. Shared feature calculation

Calculate a single deterministic feature snapshot per symbol/bar:
- EMA 9/21 and EMA21 slope
- Session VWAP
- RSI(14)
- ADX(14), +DI, -DI
- ATR(14) and ATR percentage
- RVOL
- Prior highs/lows and candle body/range/wick metrics

Donchian, opening-range, and 15-minute context must be causal and session-aware. No look-ahead, incomplete candles, future data, or cross-engine signal gating.

## 7. Research and validation protocol

- Replay historical data chronologically through the same engine interface used live.
- Baseline comparison: next 5-minute bar open entry; 1.2 ATR stop; 1.5R target; maximum 12 bars; no overnight; stop-first when stop and target collide within one bar; exit at session end.
- Report Morning V1's native 2.5 ATR stop separately rather than silently changing the common baseline.
- Use chronological train/validation/final-test partitions. Never tune on the final test partition.
- Report sample size, win rate, expectancy in R, profit factor, max drawdown, average win/loss, MFE/MAE, holding time, symbol/session concentration, and overlapping signals.
- Preserve simultaneous engine signals for research, but do not count correlated overlaps as independent portfolio trades.
- Underlying OHLCV outcomes are not option-premium P&L. Premium profitability requires historical data for the actual option contracts and a realistic fill/cost model.

No win-rate or profit guarantee is valid. An engine is not promoted based on a small sample or in-sample results alone.

## 8. Implementation sequence

1. Bootstrap project, settings, logging, domain types, and tests.
2. Implement completed-candle pipeline and market-data interfaces; test candle finalization and reconnect/failover behavior.
3. Implement shared indicators with deterministic fixture tests.
4. Implement Engine A; unit test and historical replay before moving on.
5. Implement D, then G, Morning V1, and Hybrid, one engine at a time.
6. Add persistence, signal deduplication, outcomes, and research metrics.
7. Add Telegram polling and FastAPI operational endpoints.
8. Add Render configuration only after local tests and configuration review.

## 9. Non-negotiable invariants

- No order-placement code or broker trading scopes.
- No branch creation; changes go directly to the repository default branch.
- No deployment, Render restart, credential rotation, or environment changes without explicit user approval.
- No early/incomplete-candle signal evaluation.
- No engine imports another engine or shares mutable state with another engine.
- Fail closed on stale, malformed, out-of-order, or insufficient candle data.
- Keep secrets out of source control and logs.
