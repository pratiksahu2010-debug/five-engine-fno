# Engine D module research — 2026-12-05

## Decision

**Carry forward a D SHORT research candidate. Do not change D LONG yet.**

Candidate gate for D SHORT:
- Preserve existing fresh 12-bar Donchian breakdown, EMA/VWAP alignment, -DI > +DI, ADX and volume logic.
- Tighten ADX to >= 30.
- Tighten RSI to 25–42 (existing SHORT gate is RSI < 45).
- Keep next 5-minute candle-open entry.

The D LONG filter experiment did not produce a sufficiently stable training result.

## Method and parity

Canonical replay outcomes were joined to the feature-enriched replay on engine, symbol, direction and signal timestamp. D training matched 7,946/7,946 canonical trades; validation matched 3,961/4,000. Candidate filters were evaluated only on matched trades. Training was divided into four chronological folds; validation was not used for candidate selection.

This is a filter study on existing signals. It does not test new breakout triggers or exact bit-for-bit canonical feature parity. Results are gross underlying-price R under the common 1.2 ATR stop, 1.5R target and 12-bar maximum holding assumptions, not option-premium P&L.

## Baseline

| Side | Split | Trades | Win rate | Expectancy | PF | Net R |
|---|---|---:|---:|---:|---:|---:|
| LONG | Train | 4,344 | 40.86% | -0.0314R | 0.943 | -136.51 |
| LONG | Validation | 2,283 | 42.36% | +0.0097R | 1.018 | +22.21 |
| SHORT | Train | 3,602 | 46.53% | +0.0930R | 1.187 | +335.00 |
| SHORT | Validation | 1,678 | 45.53% | +0.0606R | 1.122 | +101.74 |

## D SHORT candidate

| Metric | Train baseline | Train candidate | Validation baseline | Validation candidate |
|---|---:|---:|---:|---:|
| Trades | 3,602 | 987 | 1,678 | 503 |
| Win rate | 46.53% | 47.92% | 45.53% | 49.90% |
| Expectancy | +0.0930R | +0.1068R | +0.0606R | +0.1402R |
| Profit factor | 1.187 | 1.221 | 1.122 | 1.311 |
| Net R | +335.00 | +105.44 | +101.74 | +70.53 |
| Positive sessions | 18/34 | 20/34 | 11/18 | 11/18 |

The candidate's training expectancy was positive in all four chronological folds; the worst fold was +0.0697R. The validation sample covered 135 symbols and all 18 sessions. A 10,000-resample circular 3-session block bootstrap gave a 95% expectancy interval of +0.0274R to +0.2485R (median +0.1415R).

The candidate reduced trade count and total net R, but improved per-trade expectancy and PF. This is a quality-versus-frequency trade-off, not an increase in total historical profit.

## D LONG

The baseline LONG side was negative in training and only marginally positive in validation. A training-screened ADX >= 28 and ATR% <= 0.50% filter improved validation to +0.0501R on 1,251 trades, but training remained negative (-0.0134R) and all four training folds did not demonstrate a stable positive edge. The validation bootstrap interval crossed zero (-0.0302R to +0.1282R). Reject this filter as a fix.

## Disposition

1. Carry D SHORT (ADX >= 30, RSI 25–42) to exact canonical re-run and option-cost validation.
2. Keep D LONG unchanged only as a research diagnostic; do not count it as a proven profitable side.
3. Do not modify production source or enable D from this report.
4. Next research should test breakout retest / failed-breakout rejection and execution timing, not keep stacking indicator thresholds.
