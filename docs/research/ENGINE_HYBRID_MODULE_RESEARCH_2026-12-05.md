# Hybrid module research — 2026-12-05

## Decision

**Keep the existing Hybrid SHORT rules unchanged as the leading research candidate. Do not add another filter. CALL remains unproven.**

The current Hybrid SHORT validation result is already strong in the canonical baseline. Training-only screening found no additional filter that improved the holdout result without reducing sample size and weakening validation expectancy. The proposed EMA-gap/RVOL filter is therefore rejected.

## Method and parity

Canonical outcomes were joined to independent feature rows by engine, symbol, side and timestamp. The match includes 423/423 training trades but 313/330 validation trades. Candidate filters were selected using training only, divided into four chronological folds. This is a filter study on existing signals and is not an exact canonical feature re-run.

All returns are gross underlying-price R, not option-premium P&L.

## Directional baseline

Matched results:

| Side | Split | Trades | Win rate | Expectancy | PF | Net R |
|---|---|---:|---:|---:|---:|---:|
| LONG / CALL proxy | Train | 36 | 30.56% | -0.1664R | 0.734 | -5.99 |
| LONG / CALL proxy | Validation | 12 | 50.00% | +0.1749R | 1.350 | +2.10 |
| SHORT / PUT proxy | Train | 387 | 45.99% | +0.0268R | 1.056 | +10.37 |
| SHORT / PUT proxy | Validation | 301 | 57.48% | +0.3245R | 1.915 | +97.67 |

The SHORT result is promising but the training expectancy is modest relative to validation. The CALL sample is far too small for a profitability conclusion.

## Training-selected extra filter — rejected

Candidate: EMA gap <= 0.03% and time-of-day RVOL >= 1.25.

| Metric | Train baseline SHORT | Train candidate | Validation baseline SHORT | Validation candidate |
|---|---:|---:|---:|---:|
| Trades | 387 | 83 | 301 | 49 |
| Win rate | 45.99% | 45.78% | 57.48% | 55.10% |
| Expectancy | +0.0268R | +0.0633R | +0.3245R | +0.2971R |
| PF | 1.056 | 1.132 | 1.915 | 1.873 |
| Net R | +10.37 | +5.25 | +97.67 | +14.56 |

Although the filter improves the training point estimate, validation expectancy and PF are both lower than baseline. The sample collapses to 49 holdout trades. Reject it.

Other time/RVOL combinations that looked better in validation were not stable across training folds; do not select them after seeing holdout results.

## Disposition

1. Keep current Hybrid SHORT entry rules as-is for paper/shadow research; no added gate.
2. Keep CALL disabled as a proven edge claim until substantially more CALL samples are collected.
3. Validate exact canonical parity and then test options-premium execution, costs, symbol concentration and portfolio concurrency.
4. Do not deploy or enable the module from this report.
