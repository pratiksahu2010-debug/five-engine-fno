# Historical replay guide

The replay harness supports only the retained Engine A and Hybrid evaluators. It is research-only and does not call Upstox, Neon, Telegram or order APIs.

## Current replay assumptions

- Completed, timezone-aware 5-minute underlying candles; signal evaluation occurs after a candle closes.
- Engine A and Hybrid use the signal's close-based entry, stop, TP1 and TP2 levels. The following candle onward is used to evaluate exits.
- Initial stop and targets are built from the signal candle ATR and rounded to the instrument tick.
- TP1 books half the modeled position; the remaining half moves to breakeven and can exit at TP2 or the session cutoff.
- If stop and target are both touched in the same OHLC candle, the replay resolves conservatively in favor of the stop. Opening gaps through a stop or breakeven are priced at the opening print.
- There is no 12-bar maximum holding period. The legacy `max_bars` configuration field is retained for compatibility only and does not force an exit.
- New signal evaluation is limited to the configured intraday entry window. Open positions are closed at the live tracker cutoff, **15:15 IST**; no overnight positions are carried.

The replay's default CLI cost sensitivity is 0.10R per completed trade. This is an illustrative underlying-R deduction, not a measured option spread, broker fee, tax or slippage estimate. Always report sensitivity separately from gross results.

## P&L interpretation and limitations

All results are **underlying-price R**, not CE/PE option-premium P&L or realized account ROE. The dataset does not contain option bid/ask history, option quantities, actual fills or broker charges. It also does not model capital allocation or capital-weighted portfolio drawdown. Trade-sequence drawdown and simultaneous signal counts are descriptive research measures only.

## Historical dataset and split

The cleaned historical archive contains 144 underlying symbols and 60 ordinary exchange sessions from 2026-09-07 through 2026-12-04. The replay split is chronological by common exchange session. The all-symbol CLI excludes Saturday and Sunday candles **before replay and before session splitting** by default, and records the number of excluded bars in its JSON report. This prevents the 2026-11-08 Sunday anomaly from shifting the split boundaries. Weekend special sessions can be included only with the explicit `--include-weekend-sessions` flag and should be studied separately.

- Training: first 36 ordinary weekday sessions.
- Validation: next 12 ordinary weekday sessions.
- Unseen: final 12 ordinary weekday sessions.

The 2026-11-08 Sunday anomaly is excluded from the default cleaned dataset. The archive contains underlying OHLCV only, not index candles or historical CE/PE option candles. The strategy parameters were previously explored during development, so the later splits are chronological out-of-sample checks, not a pristine preregistered experiment.

## CSV input

One symbol per CSV with timestamp, open, high, low, close and volume. Timestamps must be timezone-aware (preferably IST), ascending and unique. Bars must be completed 5-minute candles with valid OHLC and non-negative volume.

## Run

~~~bash
python scripts/replay_universe.py \
  --input data/nse-history.zip \
  --out-dir research/engine_a_replay \
  --cost-r 0.10
~~~

For cost sensitivity, repeat with `--cost-r 0.05`. Valid engine IDs in the general replay harness are A and HYBRID. Validate on chronological development, validation and unseen periods, and verify actual option-premium outcomes/costs before enabling live alerts.
