# Five Engine F&O Signal Bot

A signal-only NSE F&O bot using the existing application architecture from [nse_upstox_signal_bot](https://github.com/pratiksahu2010-debug/nse_upstox_signal_bot), with five newly designed independent signal engines: A, D, G, Morning V1, and Hybrid.

**This is not a new broker/infrastructure design.** Reuse the existing Upstox, WebSocket, scheduler, Neon, Telegram polling, option-resolution, tracking, FastAPI, Render, and test architecture. Replace the old Normal-only strategy path with the five independent engines.

## Actual data path

- Upstox REST supplies instrument-master data and completed 5-minute OHLCV candles.
- Upstox Market Data Feed V3 WebSocket supplies supplementary quote and feed-health data. It does not trigger signals.
- Neon PostgreSQL stores signals, engine state, notification state, and outcomes.
- Telegram Bot API uses getUpdates long polling; no webhook.
- FastAPI + Gunicorn/Uvicorn runs on Render using one application worker.

**No Dhan failover is used or planned.** Do not add Dhan credentials, adapters, or failover logic.

## Engines

- A — EMA crossover
- D — Donchian breakout
- G — Opening-range breakout
- Morning V1 — morning trend breakout
- Hybrid — EMA/VWAP/ADX research setup

See [the architecture and reuse map](docs/FIVE_ENGINE_ARCHITECTURE.md) for the detailed source-to-target module mapping, rules, validation, and implementation order.

## Safety and deployment policy

- Signal-only; no order execution.
- Never commit API keys, tokens, passwords, or database URLs.
- Do not deploy, restart Render, or change environment settings without explicit approval.
- Work directly on the default branch; do not create branches.
