# 144-stock five-engine historical replay — 2026-12-05

## Status

Research replay completed for all 144 stock symbols in the historical archive. All 144 symbols completed without replay errors. This is a baseline evaluation of the current engine rules, not a parameter-optimised or live-ready result.

- Repository: `pratiksahu2010-debug/five-engine-fno`
- Branch: `main`
- Replay implementation: `app/replay.py`
- Source data: Upstox V3 historical 5-minute OHLCV
- Full replay rows, including warm-up trades: 38,445
- Scored trades after warm-up: 33,626
- Symbols: 144; regular-session bars per symbol: 4,500; total regular bars: 648,000

## Dataset and split

The archive contains 144 complete stock files. Each file has 4,514 rows: 4,500 bars across 60 ordinary NSE sessions plus 14 bars from the 2026-11-08 Muhurat session.

The 14 Muhurat bars are valid special-session data, but were excluded from the ordinary-session baseline and chronological split because that session has a different schedule and is not a 75-bar regular session.

- Warm-up: first 8 ordinary sessions, 2026-09-07 to 2026-09-17
- Training scored: next 34 sessions, 2026-09-18 to 2026-11-06
- Untouched validation: final 18 sessions, 2026-11-09 to 2026-12-04

The archive contains stock underlyings only. It does not contain index candles or historical CE/PE option-premium candles.

## Replay assumptions

- Signal is evaluated only after a completed 5-minute candle.
- Entry is the next 5-minute candle open.
- Baseline stop: 1.2 × signal ATR.
- Baseline target: 1.5R.
- Maximum holding period: 12 bars.
- No overnight positions; session close is 15:30 IST.
- If stop and target are both touched in one bar, stop is assumed first.
- Adverse stop gaps are filled at the worse opening price.
- G and Morning V1 retain their one-signal-per-symbol-per-session cap.
- Morning V1 native variant uses a 2.5 ATR stop, no fixed target, and holds until stop or session close.
- All engines use the same precomputed completed-bar features. Candidate prefilter parity was checked against full engine evaluation on five symbols; all compared trade rows matched.

All results below are **gross underlying-price R**. They are not option-premium returns or account-level portfolio returns. No brokerage, slippage, bid/ask spread, option premium, lot sizing, capital allocation, or portfolio concurrency limits are included. Trades from different symbols and engines can overlap.

## Training results

| Engine | Trades | Win rate | Expectancy (R/trade) | Profit factor | Net R |
|---|---:|---:|---:|---:|---:|
| A | 10,413 | 42.42% | -0.0133 | 0.9745 | -138.03 |
| D | 7,946 | 43.43% | 0.0250 | 1.0476 | 198.49 |
| G | 3,267 | 44.78% | 0.0543 | 1.1063 | 177.24 |
| Morning V1 | 27 | 48.15% | 0.1784 | 1.3922 | 4.82 |
| Morning V1 native 2.5 ATR | 27 | 48.15% | 0.0616 | 1.1351 | 1.66 |
| Hybrid | 423 | 44.68% | 0.0103 | 1.0212 | 4.38 |

## Untouched validation results

| Engine | Trades | Win rate | Expectancy (R/trade) | Profit factor | Net R |
|---|---:|---:|---:|---:|---:|
| A | 5,400 | 45.74% | 0.0585 | 1.1197 | 315.81 |
| D | 4,000 | 43.62% | 0.0295 | 1.0566 | 118.09 |
| G | 1,757 | 42.97% | 0.0152 | 1.0284 | 26.74 |
| Morning V1 | 18 | 50.00% | 0.0385 | 1.0770 | 0.69 |
| Morning V1 native 2.5 ATR | 18 | 50.00% | 0.0791 | 1.1848 | 1.42 |
| Hybrid | 330 | 56.06% | 0.2862 | 1.7736 | 94.46 |

## Validation expectancy uncertainty

A 10,000-resample, 3-consecutive-session block bootstrap was applied to the 18 validation sessions. It resamples whole session blocks rather than treating every trade as independent. This still does not model cross-symbol portfolio correlation or costs.

| Engine | Expectancy (R/trade) | 95% block-bootstrap interval |
|---|---:|---:|
| A | 0.0585 | -0.0104 to 0.1255 |
| D | 0.0295 | -0.0364 to 0.0901 |
| G | 0.0152 | -0.0786 to 0.1156 |
| Morning V1 | 0.0385 | -0.4434 to 0.4572 |
| Morning V1 native | 0.0791 | -0.4677 to 0.5557 |
| Hybrid | 0.2862 | 0.1016 to 0.4920 |

Only Hybrid's interval stays above zero in this short validation sample. This supports prioritizing Hybrid for a longer independent test, but does not establish a stable edge: the validation window is only 18 sessions and Hybrid is heavily skewed to SHORT signals.

## Validation by direction

| Engine | Side | Trades | Win rate | Expectancy (R/trade) | Profit factor |
|---|---|---:|---:|---:|---:|
| A | LONG | 2,351 | 38.49% | -0.082 | 0.854 |
| A | SHORT | 3,049 | 51.33% | 0.167 | 1.383 |
| D | LONG | 2,308 | 42.29% | 0.008 | 1.016 |
| D | SHORT | 1,692 | 45.45% | 0.058 | 1.117 |
| G | LONG | 950 | 42.00% | 0.013 | 1.023 |
| G | SHORT | 807 | 44.11% | 0.018 | 1.035 |
| Hybrid | LONG | 13 | 46.15% | 0.151 | 1.320 |
| Hybrid | SHORT | 317 | 56.47% | 0.292 | 1.798 |
| Morning V1 | LONG | 12 | 50.00% | 0.029 | 1.057 |
| Morning V1 | SHORT | 6 | 50.00% | 0.058 | 1.116 |
| Morning V1 native | LONG | 12 | 33.33% | -0.339 | 0.392 |
| Morning V1 native | SHORT | 6 | 83.33% | 0.916 | 6.496 |

## Interpretation — do not treat this as a deployment approval

1. **Hybrid is the strongest validation candidate**, with 330 trades, 56.06% wins, 0.2862R expectancy and 1.7736 PF. However, 317 of 330 validation trades were SHORT. The training result was nearly flat (0.0103R, PF 1.0212). The CALL sample is only 13 trades. This is promising evidence, but not yet a robust two-sided engine.
2. **A is directionally asymmetric.** Validation SHORTs were positive (0.167R, PF 1.383), while LONGs were negative (-0.082R, PF 0.854). Training was slightly negative overall. Do not enable A unchanged as a symmetric CALL/PUT engine based on this result.
3. **D and G have only marginal validation edges.** Their PFs are 1.0566 and 1.0284. These small gross edges may not survive option spreads, slippage and fees.
4. **Morning V1 has too few trades** (18 in validation) to support a reliable conclusion. The native 2.5 ATR variant has mixed direction results and a very small sample.
5. The reported trade-sequence drawdown is not portfolio drawdown: signals overlap across symbols and engines. A proper portfolio replay needs explicit concurrency, capital, position sizing and conflict rules.

## Recommended next research step

Keep the rules frozen and test them on a later, genuinely unseen period with historical option-contract candles and conservative bid/ask execution assumptions. For Hybrid, collect enough CALL examples before making any CALL-side decision. For A, investigate the long-side failure using training data only, then reserve a new untouched period for any revised rule. Do not use this validation block for repeated tuning.

No live deployment, Render restart, environment-variable change, or order execution was performed.
