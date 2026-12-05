# Five Engine F&O Signal Bot

A signal-only NSE F&O bot that reuses the working application infrastructure from [nse_upstox_signal_bot](https://github.com/pratiksahu2010-debug/nse_upstox_signal_bot) and replaces its Normal-only signal path with five independent engines.

## Runtime architecture

- **Upstox REST** supplies instrument-master data and completed 5-minute OHLCV candles.
- **Upstox Market Data Feed V3 WebSocket** is supplementary for quotes and feed health; it never triggers signals.
- **Neon PostgreSQL** stores signal deduplication, notification outbox, feedback, and outcomes.
- **Telegram Bot API getUpdates polling**; no webhook.
- **FastAPI + Gunicorn/Uvicorn** on Render, one application worker because scheduler and polling run in-process.
- Existing rate limiting, warm-up history, fixed validated 150-underlying universe, option contract resolution, MFE/MAE tracking, and status/readiness endpoints are retained.

**No Dhan failover is used or planned.** Do not add Dhan credentials, adapters, or a provider failover layer.

## Five independent signal engines

| Engine | Setup | Main confirmation |
|---|---|---|
| A | Fresh EMA9/21 cross in the last 3 completed 5m bars | VWAP, RSI 52–68 / 32–48, ADX ≥20, directional DI |
| D | Fresh 12-bar Donchian breakout | EMA/VWAP alignment, RSI >55 / <45, ADX >18, RVOL ≥1.5 |
| G | Break of the first three completed 5m bars (09:15–09:30 IST) | EMA/VWAP alignment, directional RSI, ADX ≥20, directional DI |
| Morning V1 | Fresh prior 20-bar breakout, signal close 09:45–11:00 | RVOL20 >1.5, ADX >28, completed 15m EMA20 bias, conviction candle, extension ≤0.75 ATR |
| Hybrid | Fresh EMA9/21 cross, 10:00–14:00 IST | ADX ≥30, bounded RSI/ATR/EMA gap, VWAP and DI; PUT tier A/B retained |

Each engine has its own enable flag and evaluates the same completed-candle feature snapshot independently. All five flags default to `0`; enable an engine explicitly only after its chronological replay and holdout review are accepted. A rejection from one engine cannot suppress another engine. Strategy version and indicator snapshot are stored with each signal. The runtime is signal-only: **no order placement, modification, or cancellation code is enabled**.

Implementation lives in `app/signal_engines/`; focused engine tests live in `tests/`. The scanner/orchestration path is in `app/engine.py`. Shared infrastructure is copied from the legacy source rather than redesigned.

## Validation status

- The focused tests cover fresh-cross timing, Donchian freshness, opening-range completion, Morning V1 breakout conditions, and Hybrid tier behavior.
- A GitHub Actions workflow compiles the app and runs pytest on push/PR.
- A causal five-engine replay harness is available in `app/replay.py`; run it with `scripts/replay_csv.py`. See [Historical replay guide](docs/HISTORICAL_REPLAY.md) for CSV format and the baseline assumptions.
- A 144-stock, 60-session baseline replay has been completed. See [the 5 December 2026 results](docs/research/FIVE_ENGINE_144_STOCK_REPLAY_2026-12-05.md). These are underlying-price gross-R results only; option-premium and index validation remain outstanding.
- All five engine flags remain disabled by default; do not enable them until further out-of-sample and option-premium validation is accepted.
- Underlying OHLCV results are not option-premium P&L; that requires historical option-contract candles and realistic fills/costs.

## Safety and deployment policy

- Never commit API keys, tokens, passwords, or database URLs.
- Do not deploy, restart Render, or change environment settings without explicit approval.
- Work directly on the default branch; do not create branches.
