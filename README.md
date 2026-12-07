# Two-Engine F&O Signal Bot

A signal-only NSE F&O bot using the existing Upstox, Neon PostgreSQL, Telegram and Render infrastructure. The active strategy set contains only **Engine A (EMA Cross)** and **Hybrid**.

## Runtime architecture

- **Upstox REST** supplies instrument-master data and completed 5-minute OHLCV candles.
- **Upstox Market Data Feed V3 WebSocket** is supplementary for quotes and feed health; it never triggers signals.
- **Neon PostgreSQL** stores signal deduplication, notification outbox, feedback and outcomes.
- **Telegram Bot API getUpdates polling**; no webhook.
- **FastAPI + Gunicorn/Uvicorn** on Render, one application worker because scheduler and polling run in-process.
- Existing rate limiting, warm-up history, fixed validated 150-underlying universe, option contract resolution, MFE/MAE tracking, and status/readiness endpoints are retained.

**No Dhan failover is used or planned.** Do not add Dhan credentials, adapters, or a provider failover layer.

## Active signal engines

| Engine | Setup | Main confirmation |
|---|---|---|
| A | Fresh EMA9/21 cross in the last 3 completed 5m bars | VWAP, RSI 52–68 / 32–48, ADX and directional DI checks |
| Hybrid | Fresh EMA9/21 cross, 10:00–14:00 IST | ADX ≥30, bounded RSI/ATR/EMA gap, VWAP and DI; PUT tier A/B retained |

Each engine has its own enable flag and evaluates the same completed-candle feature snapshot independently. Both flags default to 0; enable only after chronological replay, untouched holdout and option-premium/cost validation are accepted. A rejection from one engine cannot suppress the other. Strategy version and indicator snapshot are stored with each signal.

**Removed from the active bot:** Engine D (Donchian), Engine G (Opening Range), and Morning V1. Their runtime modules, enable flags, scanner dispatch, force-scan options, and engine-specific tests have been removed. Their historical research reports are retained under docs/research/ as an archive only.

The runtime is signal-only: **no order placement, modification, or cancellation code is enabled**.

## Validation status

- Focused tests cover Engine A and Hybrid gates, scanner dispatch, runtime imports and replay mechanics.
- A causal two-engine replay harness is available in app/replay.py; run it with scripts/replay_csv.py. See [Historical replay guide](docs/HISTORICAL_REPLAY.md).
- Historical five-engine reports remain available as archived research; their D/G/Morning results do not imply those engines are still part of the runtime.
- Backtest results are underlying-price gross-R results only; option-premium P&L requires historical option-contract candles and realistic fills/costs.

## Database schema safety

- Startup does not change the Neon schema by default. `AUTO_MIGRATE_DB=0` verifies that migration versions 1–12 are already recorded.
- If a version is missing or the migration ledger is unavailable, startup fails closed and does not fall back to volatile memory.
- Only after a database backup and explicit operator approval should `AUTO_MIGRATE_DB=1` be enabled for a controlled migration run. Return it to `0` afterward.

## Safety and deployment policy

- Never commit API keys, tokens, passwords, or database URLs.
- Do not deploy, restart Render, or change environment settings without explicit approval.
- Work directly on the default branch; do not create branches.
