# Historical replay guide

The app/replay.py harness supports only the retained Engine A and Hybrid evaluators. It is research-only and does not call Upstox, Neon, Telegram or order APIs.

## Baseline assumptions

- Completed 5-minute underlying candles; evaluate at close and enter at next bar open.
- Stop 1.2 × signal-bar ATR; target 1.5R.
- Maximum holding period 12 bars; entry window 09:20–15:00 IST.
- No overnight positions.
- Stop wins if stop and target are both touched in one bar.
- Adverse gaps through stops fill at the worse opening price.

These are gross underlying-price R results, not option-premium P&L. No portfolio concurrency, lot sizing, brokerage, slippage, option spreads or premium movement are modelled.

## Historical archive

The archived 144-stock data covers 2026-09-05 through 2026-12-04. Five-engine reports under docs/research/ preserve the historical comparison of A, D, G, Morning V1 and Hybrid. D, G and Morning V1 have since been removed from the active bot; their reports are retained for audit only. Current runtime and replay CLI accept only A and HYBRID.

The archive contains stock-underlying OHLCV only, not index candles or historical CE/PE option candles. The ordinary-session research split used 8 warm-up sessions, 34 scored training sessions and 18 untouched validation sessions. The 2026-11-08 Muhurat session was excluded from the ordinary-session baseline.

## CSV input

One symbol per CSV with timestamp, open, high, low, close and volume. Timestamps must be timezone-aware (preferably IST), ascending and unique. Bars must be completed 5-minute candles with valid OHLC and non-negative volume.

## Run

~~~bash
python scripts/replay_csv.py \
  --csv data/reliance_5m.csv \
  --symbol RELIANCE \
  --instrument-key "NSE_EQ|INE002A01018" \
  --tick 0.05 \
  --engines A,HYBRID \
  --trades-out reliance_trades.csv
~~~

Valid engine IDs are A and HYBRID. Validate on chronological development, validation and untouched final-test periods. Tune only on development data and validate actual option-premium outcomes/costs before live alerts.
