# Engine G opening-range module research — 2026-12-05

## Decision

Engine G shows direction- and time-dependent behaviour. Carry two **provisional** candidates for further validation:

- LONG: signal candle end 09:30–11:30 IST and ADX >= 25.
- SHORT: signal candle end 10:00–14:00 IST and ADX >= 30.

Keep the existing first-three-completed-bars opening range and fresh breakout logic. These gates are not approved for production: validation confidence intervals are wide and session consistency is mixed.

## Method and parity

Canonical replay outcomes were joined to the feature-enriched replay by engine, symbol, side and signal timestamp. G training matched 3,267/3,267 canonical trades; validation matched 1,729/1,757. Filters were screened on four chronological training folds and assessed on the fixed validation block. The study filters existing signals only; it does not test alternative opening-range lengths or breakout triggers.

Results are gross underlying R using the common 1.2 ATR stop, 1.5R target and 12-bar time limit. They are not option-premium returns.

## Baseline

| Side | Split | Trades | Win rate | Expectancy | PF | Net R |
|---|---|---:|---:|---:|---:|---:|
| LONG | Train | 1,722 | 44.43% | +0.0484R | 1.095 | +83.32 |
| LONG | Validation | 934 | 41.86% | +0.0078R | 1.014 | +7.27 |
| SHORT | Train | 1,545 | 45.18% | +0.0608R | 1.119 | +93.92 |
| SHORT | Validation | 795 | 44.53% | +0.0273R | 1.053 | +21.72 |

## LONG provisional gate

Signal candle end 09:30–11:30 IST and ADX >= 25.

| Metric | Train baseline | Train candidate | Validation baseline | Validation candidate |
|---|---:|---:|---:|---:|
| Trades | 1,722 | 941 | 934 | 500 |
| Win rate | 44.43% | 45.38% | 41.86% | 44.00% |
| Expectancy | +0.0484R | +0.0682R | +0.0078R | +0.0592R |
| PF | 1.095 | 1.136 | 1.014 | 1.112 |
| Net R | +83.32 | +64.18 | +7.27 | +29.62 |

All four training folds were positive; worst fold expectancy +0.0507R. Validation covered 140 symbols and all 18 sessions, but only 9/18 sessions were positive. The 3-session block bootstrap 95% interval was -0.0596R to +0.1781R. Treat as provisional.

## SHORT provisional gate

Signal candle end 10:00–14:00 IST and ADX >= 30.

| Metric | Train baseline | Train candidate | Validation baseline | Validation candidate |
|---|---:|---:|---:|---:|
| Trades | 1,545 | 260 | 795 | 160 |
| Win rate | 45.18% | 53.85% | 44.53% | 46.88% |
| Expectancy | +0.0608R | +0.2162R | +0.0273R | +0.1154R |
| PF | 1.119 | 1.519 | 1.053 | 1.251 |
| Net R | +93.92 | +56.20 | +21.72 | +18.47 |

All four training folds were positive; worst fold +0.1713R. Validation covered 94 symbols and all 18 sessions, but only 8/18 sessions were positive. The 3-session block bootstrap 95% interval was -0.2484R to +0.5519R, reflecting the small sample. Do not treat this as a robust edge yet.

## Disposition

1. Preserve G's opening-range definition: first three completed 5-minute bars, 09:15–09:30 IST.
2. Carry the two directional/time gates only into a second research round.
3. Collect a larger independent sample, especially for SHORT; do not promote based on a 160-trade holdout alone.
4. Test opening-range width / ATR regime, breakout close quality and retest acceptance as separate hypotheses.
5. No production code, enable flags, deployment, Render or Neon changes.
