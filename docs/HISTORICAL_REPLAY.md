# Historical replay guide

## Purpose and safety

The `app/replay.py` module replays the same A, D, G, Morning V1 and Hybrid evaluator functions used by the live scanner. It is research-only: it does not call Upstox, Neon, Telegram, or any order API.

The replay uses completed 5-minute underlying candles, evaluates a signal at the candle close, and enters at the next 5-minute candle open. It uses a common comparison baseline:

- Stop: 1.2 × signal-bar ATR
- Target: 1.5R
- Maximum holding period: 12 completed bars
- Live scanner entry window: 09:20–15:00 IST
- No overnight positions
- Stop wins when stop and target are both touched in one candle
- Adverse gaps through the stop are filled at the worse opening price
- A favorable gap through target is filled at the target, not at the better open
- G and Morning V1 mirror the live one-signal-per-symbol-per-session cap
- Morning V1's separate native experiment can be run with a 2.5 ATR stop and no fixed target

The report retains overlapping engine signals. It is not a portfolio simulation and does not account for correlated positions, lot sizing, brokerage, slippage, option spreads, or option premium movement.

**Important:** Results are gross underlying-price R. They are not the user's 6–7% option-premium target or option-premium P&L. That requires historical candles for the exact selected option contracts and realistic option fills/costs.

## Current 144-stock archive

The current research run uses the 144-stock five-minute underlying OHLCV archive retrieved from the legacy bot's GitHub Actions artifact, covering 2026-09-05 through 2026-12-04. The 144 symbols exactly match the new bot's fixed stock F&O universe. The archive contains 650,016 rows: 4,500 regular-session bars per symbol across 60 standard NSE sessions, plus 14 bars per symbol for the separate 2026-11-08 Muhurat session.

The Muhurat bars are valid special-session data, not corrupt rows. NSE Circular [NSE/CMTR/76941](https://archives.nseindia.com/content/circulars/CMTR76941.pdf) sets the special Sunday session from 14:20 to 15:30 IST. The 14-bar session is excluded from the standard-session baseline and 42/18 chronological split because it is not a regular 75-bar session and has a different market schedule. It can be analyzed separately with a special-session-aware replay.

The regular-session split is:
- Training block: 42 sessions, 2026-09-07 to 2026-11-06
- Warm-up within training block: first 8 sessions
- Scored training: remaining 34 sessions, 2026-09-18 to 2026-11-06
- Untouched validation: 18 sessions, 2026-11-09 to 2026-12-04

This archive contains stock underlyings only; it does not include index candles or historical CE/PE option-premium candles. The archive is kept outside this repository rather than committing the raw market data.

## Latest reports

- [Five-engine baseline results](research/144_STOCK_FIVE_ENGINE_BASELINE_2026-12-05.md) — canonical 144-stock baseline, directional performance and uncertainty.
- [Entry optimisation and holdout audit](research/ENTRY_OPTIMIZATION_HOLDOUT_AUDIT_2026-12-05.md) — training-only filter/entry-delay experiments, one-shot holdout results, replay-parity caveat and option-data blocker.

The raw historical archive and replay output bundle are maintained outside GitHub; do not commit raw market data or generated full trade logs to this repository.

## CSV format

Provide one symbol per CSV, with these columns:

| Column | Requirement |
|---|---|
| timestamp | Candle start time; timezone-aware, preferably ISO 8601 with `+05:30` |
| open | Numeric |
| high | Numeric |
| low | Numeric |
| close | Numeric |
| volume | Numeric |

Use only completed 5-minute bars, ascending, with no duplicate timestamps. The replay rejects naive timestamps, malformed OHLC, negative volume, and non-finite values.

Example:

```csv
timestamp,open,high,low,close,volume
2026-12-01T09:15:00+05:30,100,101,99.5,100.5,120000
2026-12-01T09:20:00+05:30,100.5,101.5,100,101,98000
```

## Run locally

Install the repository dependencies and run:

```bash
python scripts/replay_csv.py \
  --csv data/reliance_5m.csv \
  --symbol RELIANCE \
  --instrument-key "NSE_EQ|INE002A01018" \
  --tick 0.05 \
  --engines A,D,G,MORNING_V1,HYBRID \
  --trades-out reliance_trades.csv
```

The command prints per-engine trade count, win rate, expectancy R, profit factor, maximum drawdown R and net R. It also writes individual trade rows to the requested CSV.

To replay one engine, set for example `--engines A`. To replay a group, use `--engines A,D,G`. For Morning V1's separate native-stop experiment, run `--engines MORNING_V1 --morning-native`; this uses a 2.5 ATR stop and exits at the stop or session close, with no fixed profit target. To produce both Morning V1 variants in one pass alongside the other engines, use `--include-morning-native`; the second result is labeled `MORNING_V1_NATIVE`.

## Validation sequence

1. Run the same historical window for all five engines.
2. Split chronologically into development, validation and untouched final-test periods.
3. Tune only on development data; choose settings on validation data; report final-test metrics once.
4. Review sample size, expectancy, profit factor, drawdown, symbol/session concentration and overlapping signals—not win rate alone.
5. Do not enable any live engine until the holdout result and option-premium validation are reviewed and explicitly accepted.

The raw archive is not bundled in this repository. The current 144-stock research run uses the external archive described above.
