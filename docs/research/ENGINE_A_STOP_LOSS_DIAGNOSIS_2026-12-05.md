# Engine A stop-loss diagnosis — 2026-12-05

## Scope and safety

Research-only diagnosis of Engine A (EMA9/EMA21 crossover). No production code, engine flags, Render, Neon, credentials, environment variables or deployment settings were changed. No orders were placed.

Data: 144-stock 5-minute underlying OHLCV archive, 2026-09-05 through 2026-12-04. Ordinary-session split: training 2026-09-18 to 2026-11-06; validation 2026-11-09 to 2026-12-04. Outcomes are underlying-price R, not CE/PE premium P&L. The replay baseline uses next-bar-open entries, 1.2 ATR stop, 1.5R target, 12-bar maximum holding period, same-session only and stop-first handling when stop and target are both touched in one candle.

## Engine A trigger currently in source

- ADX >= 20
- EMA9/EMA21 directional alignment and close on the same side of VWAP
- LONG RSI 52–68; SHORT RSI 32–48
- Directional DI confirmation
- Fresh EMA9/EMA21 cross within the current or prior two completed bars

The trigger confirms alignment and a recent cross, but it does not require the EMA21 slope to be accelerating, a breakout/retest to hold, or follow-through after the cross. Those are hypotheses to test, not yet proven causes.

## What the stop-loss data says

Canonical A trade counts:

| Split | LONG trades | LONG SL | LONG SL rate | SHORT trades | SHORT SL | SHORT SL rate |
|---|---:|---:|---:|---:|---:|---:|
| Training | 5,625 | 2,887 | 51.3% | 4,788 | 2,224 | 46.4% |
| Validation | 2,351 | 1,247 | 53.0% | 3,049 | 1,252 | 41.0% |

The independent feature snapshot matched 15,404 of 15,813 A trades. On validation, median RSI/ADX/RVOL/body/close-position values for stop-outs were very close to non-stop-outs. Example: LONG SL vs non-SL median RSI 59.0 vs 58.5; ADX 25.1 vs 25.3; RVOL 0.92 vs 0.89. This suggests the existing indicator thresholds are not strongly separating bad LONG entries from good ones. Feature-join counts differ slightly from canonical trade counts, so these feature comparisons are diagnostic rather than exact replay parity.

For A stop-outs, measured from next-bar-open entry through the stop-out candle:
- Median maximum favourable excursion before stop was only about 0.31–0.34R.
- 75th percentile favourable excursion was about 0.60–0.66R.
- Median holding time to SL was 4 bars.

Many stopped trades therefore fail to develop meaningful favourable movement before reversing. This is more consistent with weak follow-through / poor entry timing than with every stop being narrowly placed. OHLC bars cannot reveal the intrabar path or order of touches within a candle.

## Stop-width sensitivity (fixed signal set)

A separate OHLC re-simulation kept the canonical signal entries fixed and varied the stop from 1.2 ATR to wider levels, with the target kept at 1.5R of the newly sized risk. This approximation did not apply symbol tick rounding and is not an exact production replay.

| Side | Stop | Training expectancy (R) | Validation expectancy (R) | Validation SL rate |
|---|---:|---:|---:|---:|
| LONG | 1.2 ATR | -0.054 | -0.081 | 53.0% |
| LONG | 1.4 ATR | -0.035 | -0.060 | 46.5% |
| LONG | 1.6 ATR | -0.031 | -0.042 | 39.6% |
| LONG | 1.8 ATR | -0.028 | -0.048 | 34.3% |
| SHORT | 1.2 ATR | +0.035 | +0.169 | 41.0% |
| SHORT | 1.4 ATR | +0.039 | +0.160 | 35.7% |
| SHORT | 1.6 ATR | +0.044 | +0.155 | 30.7% |
| SHORT | 1.8 ATR | +0.038 | +0.145 | 26.1% |

Widening reduces stop frequency, but it does not fix the LONG side: its validation expectancy remains negative at every tested width. On SHORT, wider stops reduce the SL rate but also reduce validation expectancy. A wider stop alone is therefore not a justified engine-wide change.

## Diagnosis and next experiments

1. **Do not simply widen Engine A's stop.** The LONG side remains negative even when the stop is widened substantially.
2. **Separate LONG and SHORT research.** Existing validation results show a materially weaker LONG side; SHORT has positive validation expectancy and lower SL frequency.
3. **Investigate entry timing first for LONG.** Test a completed-candle pullback/retest entry after the cross, and a failed-cross rejection rule. Enter only after a subsequent completed candle confirms; never use an incomplete candle or look-ahead.
4. **Test trend quality without arbitrary indicator stacking.** Candidate features: EMA21 slope normalised by ATR, EMA9–EMA21 spread expansion, close-to-VWAP distance normalised by ATR, signal candle range/body, and whether the next candle holds the cross level.
5. **Then test stop placement independently.** Compare ATR stop with recent swing-structure stop plus a volatility buffer, and compare fixed 12-bar exit with a time/failure exit. Keep risk sizing and target definition explicit.
6. **Use training-only selection and one untouched validation evaluation.** Require fold consistency, adequate trade count, session/symbol breadth, and block-bootstrap uncertainty. Add realistic option premium fills and costs before any live recommendation.

## Decision

No Engine A production change is recommended from this first stop-loss diagnosis. Prioritise a separate LONG entry-timing study; retain SHORT as a separate candidate pending exact-parity and option-premium validation.

## Limitations

- Underlying candles only; no CE/PE premium candles, bid/ask spread, slippage, brokerage or taxes.
- OHLC bars do not resolve intrabar path ordering.
- Stop-width sensitivity is a fixed-entry-set approximation without tick rounding; use the canonical replay implementation for final candidate confirmation.
- Historical sample covers a limited market regime and does not guarantee future performance.
