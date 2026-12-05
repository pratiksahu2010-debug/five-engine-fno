# Five Engine F&O Research Bot

A modular, signal-only NSE F&O research platform with five independent engines: A (EMA crossover), D (Donchian breakout), G (opening-range breakout), Morning V1, and Hybrid.

**Safety:** this project is research and signal generation only. It must not place, modify, or cancel orders.

## Architecture

See [Five-engine architecture blueprint](docs/FIVE_ENGINE_ARCHITECTURE.md) for package boundaries, engine rules, market-data design, validation protocol, and implementation sequence.

## Intended stack

- Python 3.11 and FastAPI
- Upstox market-data WebSocket primary
- Dhan market-data/history failover
- Completed 5-minute candles as the only signal trigger input
- Neon PostgreSQL persistence
- Telegram Bot API polling (not webhooks)
- Render hosting configuration

## Development status

This repository is being initialized incrementally. Engine logic is not considered implemented or validated merely because its rules appear in the blueprint. Each engine must have unit tests and chronological historical replay before it can be evaluated for operational use.

## Safety and deployment policy

- Signal-only; no order execution.
- Never commit API keys, tokens, passwords, or database URLs.
- Do not deploy, restart Render, or change environment settings without explicit approval.
- Work directly on the default branch; do not create branches.
