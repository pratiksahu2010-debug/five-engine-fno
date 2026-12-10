# Engine A V2 preliminary research — 2026-12-10

## Dataset

- 144 stock CSVs; 5-minute underlying OHLCV only.
- 60 weekday sessions, 648,000 bars after weekend filtering.
- Chronological split: 36 training sessions, 12 validation sessions, 12 unseen sessions.
- No CE/PE premium candles, historical bid/ask, contract mapping, or actual fills.

## Important qualification

The numbers below are an independent exploratory implementation of the V2 hard-filter setup and next-bar-open execution assumptions against the supplied archive. This was not yet a canonical in-repository replay of `engine_a_v2.py`, and it is not an options-premium backtest. Treat it as a screening result only; do not use it to enable live alerts or claim a validated edge.

A hypothetical cost deduction of 0.10R per completed trade was applied. This is a sensitivity assumption, not measured brokerage, taxes, spread, or slippage. One active position per symbol was enforced in the summarized variants. Drawdown is sequential trade-R drawdown, not a capital-weighted concurrent portfolio drawdown.

## Exploratory candidate comparisons

| Stop / target / exit | Train trades | Train expectancy | Validation trades | Validation expectancy | Validation PF | Unseen trades | Unseen expectancy | Unseen PF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Candidate default / 1R / fixed | 252 | -0.003R | 69 | -0.018R | 0.962 | 63 | +0.116R | 1.282 |
| Candidate default / 1.5R / fixed | 251 | -0.000R | 68 | -0.049R | 0.912 | 62 | +0.207R | 1.429 |
| Swing+buffer / 3R / fixed | 250 | -0.070R | 67 | +0.222R | 1.338 | 58 | +0.415R | 1.679 |
| ATR-adaptive / 2.5R / fixed | 245 | -0.031R | 67 | +0.103R | 1.153 | 60 | +0.419R | 1.714 |

## Directional warning

For candidate-default / 1R / fixed, validation produced only 44 CALL trades and 25 PUT trades:
- CALL: -0.036R expectancy, PF 0.919.
- PUT: +0.014R expectancy, PF 1.030.

For candidate-default / 1.5R / fixed, validation produced 44 CALL and 24 PUT trades:
- CALL: -0.030R expectancy, PF 0.942.
- PUT: -0.085R expectancy, PF 0.867.

The 3R swing-stop candidate had negative training expectancy despite positive validation/unseen results. It is not a stable selection and should be rejected pending further walk-forward evidence.

## Findings

1. No tested configuration met the requested minimum of 150 validation trades per direction.
2. The baseline candidate-default 1R configuration did not produce positive validation expectancy after the illustrative 0.10R cost.
3. The attractive 3R swing-stop result is inconsistent across chronological splits and has a high stop-hit rate; it is not selected.
4. A 60% target-hit rate, sub-30% stop-hit rate, PF above 1.5, and drawdown below 10% were not jointly demonstrated.
5. The underlying replay cannot establish option-premium ROE. Actual 60% premium ROE requires historical CE/PE contract premiums and realistic ask-entry/bid-exit costs.

## Production gate

Engine A V2 remains isolated and is not connected to live dispatch. Do not merge/enable it until:
- the in-repository replay is made authoritative and reproducible;
- all five stop models, five target ratios, and five exit-management methods are replayed with the same execution model;
- CALL and PUT pass independent walk-forward sample and expectancy gates;
- live execution can honor the next-5-minute-open model without sending a delayed, stale entry alert;
- option-premium research validates actual net ROE separately.

HYBRID, existing Engine A production behavior, the 150-symbol scanner, data freshness rules, and order-placement status remain unchanged.
