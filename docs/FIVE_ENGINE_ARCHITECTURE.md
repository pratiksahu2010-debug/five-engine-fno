# Two-Engine F&O Bot — Architecture

The active signal set contains exactly two engines: **A (EMA Cross)** and **Hybrid**. Engine D (Donchian), Engine G (Opening Range), and Morning V1 are removed from runtime code, configuration, scanner dispatch, API controls and tests. Their dated reports under docs/research/ are retained as historical research only.

## Infrastructure preserved

- Python 3.11 + FastAPI on the existing single-worker Gunicorn/Uvicorn setup.
- Upstox REST completed 5-minute candles and instrument master; Upstox V3 WebSocket remains supplementary quote/feed-health data and never triggers signals.
- Neon PostgreSQL signal deduplication, state, notification outbox, feedback and outcomes.
- Telegram Bot API long polling, existing scheduler, rate limiting, warm-up, fixed validated universe, option selection/quote tracking, Render conventions and health/readiness endpoints.

No Dhan failover or Dhan credentials. No broker order placement, modification or cancellation.

## Active engines

### A — EMA Cross
- Completed 5-minute candles only.
- Fresh EMA9/EMA21 cross within the previous three completed bars.
- VWAP alignment and directional RSI/DI confirmation.
- Preserve current Engine A rules, including its existing directional gates; do not retune as part of engine removal.

### Hybrid
- Completed 5-minute candles; entry window 10:00–14:00 IST.
- Fresh EMA9/EMA21 cross, VWAP alignment and directional DI.
- ADX >= 30; CALL RSI 55–62; PUT RSI 35–50.
- ATR percentage <= 0.40%; EMA gap <= 0.05%.
- CALL requires RVOL >= 1.0 and VWAP distance <= 0.30%.
- PUT tier A if RVOL >= 1.0 or VWAP distance <= 0.30%; otherwise tier B.
- Keep the current baseline rules; no additional filter or delayed entry.

## Shared data and execution rules

Reuse EMA9/21, EMA21 slope, session VWAP, RSI(14), Wilder ADX(14), +DI/-DI, ATR(14), ATR percentage, RVOL, cross age/count and candle-shape metrics. REST completed candles are the signal source of truth. Never use incomplete candles, look-ahead or stale signals.

Preserve Neon persistence, notification retry, Telegram delivery, feedback, MFE/MAE, outcome tracking, option contract selection and optional quote/liquidity tracking. Underlying-price replay is not option-premium P&L; actual option candles/quotes and realistic costs are required.

## Validation and operational constraints

For each retained engine, run unit tests and chronological replay with an untouched final test period. Report sample size, expectancy, PF, drawdown, symbol/session concentration and overlapping signals. Baseline replay uses next-bar open, 1.2 ATR stop, 1.5R target, 12-bar maximum, no overnight, stop-first same-bar collision and session-end exit.

Upstox only. No Render deploy/restart or environment/secret changes without explicit approval. Keep credentials out of Git and logs. Only ENABLE_ENGINE_A and ENABLE_HYBRID are valid engine flags.
