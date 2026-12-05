# Morning V1 module research — 2026-12-05

## Decision

**Do not optimise thresholds from this sample. The evidence is insufficient.** Keep Morning V1 in research-only status and collect more independent observations.

## Sample and results

The canonical and feature-enriched replay matched all 27 training and 18 validation trades.

| Direction | Split | Trades | Win rate | Expectancy | PF | Net R |
|---|---|---:|---:|---:|---:|---:|
| LONG | Train | 11 | 18.18% | -0.4586R | 0.324 | -5.04 |
| LONG | Validation | 12 | 50.00% | +0.0287R | 1.057 | +0.34 |
| SHORT | Train | 16 | 68.75% | +0.6163R | 3.046 | +9.86 |
| SHORT | Validation | 6 | 50.00% | +0.0580R | 1.116 | +0.35 |

The apparent SHORT training edge is based on 16 trades and did not reproduce convincingly in the six validation trades. LONG was poor in training and almost flat in validation. A filter sweep on 27 training trades would be selection noise, not meaningful optimisation.

## What to test when more data exists

Keep hypotheses separate and pre-register them before the next test:
1. Opening impulse quality: breakout distance normalised by ATR and opening-range width.
2. Pullback/retest acceptance versus immediate breakout chasing.
3. Completed 15-minute context and its incremental value versus 5-minute-only rules.
4. Native 2.5 ATR stop versus common 1.2 ATR / 1.5R baseline.
5. Separate CALL and PUT results with adequate minimum trade counts.

## Disposition

No threshold, time-window or stop change is recommended from this archive. Keep Morning V1 disabled for live use until a larger out-of-sample sample and option-premium cost model exist. No production or deployment changes were made.
