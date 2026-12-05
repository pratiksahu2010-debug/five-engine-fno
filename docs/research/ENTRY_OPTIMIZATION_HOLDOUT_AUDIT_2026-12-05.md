# Entry optimisation and holdout audit — 2026-12-05

## Scope and safety

This is a research-only follow-up to the 144-stock five-engine baseline. It does not change runtime strategy code, engine enable flags, deployment settings, or order execution. All five live engine flags remain disabled.

The source archive is the legacy repository's GitHub Actions artifact `nse-historical-5m-2026-09-05-to-2026-12-04` (artifact ID `15917065739`). Its downloaded ZIP SHA-256 was verified as:

`a42bb3b129bee03066837092ade2f8eba0d33cf9b771ce7d9cd1495493ca5f06`

It contains 144 stock-underlying CSVs, 4,500 ordinary-session 5-minute bars per symbol over 60 sessions, plus 14 valid Muhurat-session bars per symbol. The Muhurat session was excluded from ordinary-session testing. Training uses 34 scored sessions after an 8-session warm-up; validation is the final 18 sessions (2026-11-09 to 2026-12-04).

## Important replay parity note

A second, independent vectorised replay was used to conduct the entry-timing and filter experiments. It closely reproduced the canonical replay trade counts, but did not achieve exact row parity:

| Engine | Canonical train | Independent train | Canonical validation | Independent validation |
|---|---:|---:|---:|---:|
| A | 10,413 | 10,275 | 5,400 | 5,402 |
| D | 7,946 | 7,946 | 4,000 | 3,991 |
| G | 3,267 | 3,267 | 1,757 | 1,768 |
| Morning V1 | 27 | 27 | 18 | 18 |
| Hybrid | 423 | 423 | 330 | 326 |

The differences are small in percentage terms, but this independent replay is not represented as bit-for-bit identical to `app/replay.py`. The original baseline report remains the canonical five-engine result. The entry-study numbers below are explicitly from the independent replay and should be treated as research evidence, not as an exact replacement for the canonical replay.

## Directional diagnosis

The independent replay's baseline direction results were:

| Engine / side | Train trades | Train win rate | Train expectancy | Train PF | Validation trades | Validation win rate | Validation expectancy | Validation PF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A LONG | 5,567 | 40.20% | -0.0534R | 0.901 | 2,344 | 38.10% | -0.0897R | 0.840 |
| A SHORT | 4,708 | 45.03% | +0.0328R | 1.067 | 3,058 | 51.54% | +0.1702R | 1.395 |
| Hybrid LONG | 36 | 30.56% | -0.1650R | 0.736 | 12 | 50.00% | +0.1736R | 1.347 |
| Hybrid SHORT | 387 | 46.25% | +0.0330R | 1.070 | 314 | 56.37% | +0.2901R | 1.803 |

A is strongly direction-asymmetric: its LONG side is negative in both periods while SHORT improves. Hybrid's positive holdout result is almost entirely explained by SHORT trades. Hybrid CALL evidence is far too small (36 train and 12 validation trades) to support a CALL-side conclusion.

## Training-only filter experiments

Thresholds below were explored using training sessions only. The validation block was inspected only after the candidate rules were selected.

### A LONG candidate — rejected

Training-selected filter:
- ADX >= 22
- RSI 54–66
- absolute close-to-VWAP distance <= 0.25%
- ATR / close <= 0.35%

| Period | Trades | Win rate | Expectancy | PF | Positive sessions |
|---|---:|---:|---:|---:|---:|
| Train | 996 | 44.48% | +0.0508R | 1.099 | 61.8% |
| Validation | 491 | 43.18% | -0.0062R | 0.988 | 38.9% |

The attractive training result did not survive holdout. The filter is rejected; do not add it to Engine A.

### Hybrid SHORT candidate — rejected in favour of the baseline

Training-selected filter:
- ADX >= 30 (the existing gate)
- absolute close-to-VWAP distance <= 0.80%
- time-of-day RVOL >= 0.50

| Period | Trades | Win rate | Expectancy | PF | Positive sessions |
|---|---:|---:|---:|---:|---:|
| Train | 255 | 46.67% | +0.0609R | 1.129 | 46.9% |
| Validation | 189 | 56.08% | +0.2868R | 1.773 | 61.1% |
| Hybrid SHORT baseline validation | 314 | 56.37% | +0.2901R | 1.803 | 72.2% |

The extra filter improves the training point estimate only modestly and reduces validation trade count and net R without improving holdout expectancy. It is rejected. Keep the existing Hybrid SHORT entry gates unchanged for further paper/shadow research; this is not deployment approval.

## Entry timing experiment

For each historical signal, three causal entry cohorts were compared over a six-bar outcome horizon:
- Delay 0: enter at the next 5-minute candle open.
- Delay 1: wait for the first post-signal candle to close, then enter at that close.
- Delay 2: wait for the second post-signal candle to close, then enter at that close.

Each cohort used the same 1.2 ATR risk distance and 1.5R target, with stop-first handling for same-candle ambiguity. These are underlying-price R outcomes, not option returns. The six-bar horizon is deliberately distinct from the canonical 12-bar baseline.

### Hybrid SHORT

| Period | Delay | Trades | Win rate | Expectancy | PF |
|---|---:|---:|---:|---:|---:|
| Train | 0 bars | 387 | 45.74% | -0.0071R | 0.982 |
| Train | 1 bar | 387 | 47.29% | +0.0028R | 1.007 |
| Train | 2 bars | 387 | 50.13% | +0.0473R | 1.133 |
| Validation | 0 bars | 314 | 59.87% | +0.2688R | 1.937 |
| Validation | 1 bar | 314 | 57.64% | +0.2365R | 1.800 |
| Validation | 2 bars | 314 | 56.69% | +0.2109R | 1.691 |

A three-session block bootstrap (10,000 resamples) gave these 95% expectancy intervals:
- Training, delay 0: -0.1382R to +0.1065R
- Training, delay 2: -0.0760R to +0.1691R
- Validation, delay 0: +0.1181R to +0.4595R
- Validation, delay 2: +0.0274R to +0.4616R

Delay 2 looked better in training but was worse than immediate entry on validation. Do not add a two-bar wait. The current next-bar-open entry remains the preferred research baseline.

### A LONG

A two-bar delay improved the training six-bar expectancy from -0.0254R to +0.0017R, but validation remained negative (from -0.0781R at delay 0 to -0.0565R at delay 2). It does not repair the long-side failure. Do not deploy A LONG unchanged or add the delay as a fix.

## Final research disposition

| Item | Disposition |
|---|---|
| Engine A LONG filter | Rejected — fails holdout |
| Engine A LONG delay | Rejected — remains negative on holdout |
| Engine A SHORT | Directionally stronger; still needs option-premium/cost validation |
| Engine D | Small positive underlying edge; costs may erase it |
| Engine G | Small/marginal underlying edge; costs may erase it |
| Morning V1 | Insufficient sample (27 train / 18 validation) |
| Hybrid SHORT | Best candidate for continued shadow/paper validation; keep baseline entry unchanged |
| Hybrid CALL | Insufficient evidence; do not infer CALL profitability |
| Additional Hybrid SHORT filter | Rejected — no holdout improvement |
| Two-bar delayed entry | Rejected — train/validation disagreement |

## Option-premium validation blocker

The archive contains only stock-underlying OHLCV. It contains neither index candles nor historical CE/PE option-contract candles. Therefore a valid option-premium backtest cannot be completed from this archive.

Required data for the next stage:
1. Timestamped 5-minute OHLCV for the exact CE/PE contracts selected by the strategy, including instrument key, expiry, strike, option type, and contract lot size.
2. Preferably historical bid/ask or quote snapshots so fills can use ask-side entry and bid-side exit for long options; otherwise a conservative spread/slippage model must be declared.
3. Brokerage, exchange charges, taxes and other round-trip costs for the intended broker/account.
4. Index underlying candles for NIFTY/BANKNIFTY and other index engines, because this archive contains stocks only.

Until those inputs exist, no 6–7% option-premium return claim, option win rate, or net option expectancy is supportable.

## Operational state

No live strategy rule was changed. No engine was enabled. No order execution was added. No Render deployment/restart, Neon mutation, credential change, or environment-variable change was performed.
