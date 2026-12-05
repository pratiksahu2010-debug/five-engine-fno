# Engine A module research — 2026-12-05

## Decision

**Research candidate: A SHORT only, with a volatility and time-of-day gate. Do not enable A LONG unchanged. Do not alter live configuration.**

The candidate filter was selected from the training period and evaluated on the fixed validation period:

- Existing Engine A SHORT rules remain intact: fresh EMA9/21 bearish cross, close below session VWAP, RSI 32–48, -DI > +DI, ADX >= 20.
- Additional candidate gate: ATR / close <= 0.25%.
- Additional candidate gate: signal candle end time from 10:00 to 14:00 IST.
- Entry remains next 5-minute candle open; no delayed entry.

This is a research candidate, not an approved production change.

## Method and parity qualification

The canonical replay output was joined to the independent feature-enriched replay on engine, symbol, direction and signal timestamp. Canonical replay outcomes were used for the P&L calculations; indicator features came from the independent replay.

For Engine A, matched records were 10,241 of 10,413 canonical training trades and 5,163 of 5,400 canonical validation trades. Thus, the feature join is highly overlapping but not exact. The unmatched rows were excluded from the filter experiment. Do not represent this filter study as a full canonical re-run.

Training was divided chronologically into four blocks (9, 9, 8 and 8 sessions). Candidate filters were selected using training only; validation was used only for the final assessment. The underlying baseline uses 1.2 ATR stop, 1.5R target and maximum 12 bars, with stop-first ambiguity handling. All results are gross underlying-price R, not option premium P&L.

## Baseline diagnosis

Matched sample metrics:

| Direction | Split | Trades | Win rate | Expectancy | PF | Net R |
|---|---|---:|---:|---:|---:|---:|
| LONG | Train | 5,546 | 40.03% | -0.0579R | 0.894 | -320.97 |
| LONG | Validation | 2,227 | 37.94% | -0.0953R | 0.831 | -212.25 |
| SHORT | Train | 4,695 | 44.92% | +0.0307R | 1.062 | +144.11 |
| SHORT | Validation | 2,936 | 52.15% | +0.1867R | 1.438 | +548.07 |

A LONG is negative in both periods. The training-selected filter `close_pos >= 0.80 AND ADX >= 30` produced 392 training trades at +0.0021R, but two of the four chronological folds were negative. Its validation result was +0.0426R on only 147 trades. This is not sufficiently stable to rescue the LONG side; reject it.

## A SHORT candidate result

| Metric | Train baseline SHORT | Train candidate | Validation baseline SHORT | Validation candidate |
|---|---:|---:|---:|---:|
| Trades | 4,695 | 1,451 | 2,936 | 970 |
| Win rate | 44.92% | 48.24% | 52.15% | 55.67% |
| Expectancy | +0.0307R | +0.1296R | +0.1867R | +0.2654R |
| Profit factor | 1.062 | 1.279 | 1.438 | 1.647 |
| Net R | +144.11 | +188.01 | +548.07 | +257.48 |
| Positive sessions | 52.9% | 61.8% | 72.2% | 77.8% |

Training candidate expectancy was positive in all four chronological folds:
- Fold 1: +0.0924R (616 trades)
- Fold 2: +0.1184R (329 trades)
- Fold 3: +0.2103R (206 trades)
- Fold 4: +0.1626R (300 trades)

Validation candidate result covered 123 symbols and all 18 validation sessions; 14 of 18 sessions were positive. A 10,000-resample circular 3-session block bootstrap produced a 95% expectancy interval of +0.0629R to +0.4989R (median +0.2587R). The corresponding baseline SHORT interval was +0.0745R to +0.2994R. This is a gross-R statistical interval, not a guarantee and not a cost-adjusted option result.

The candidate's top five symbols contributed about 24.7% of its validation net R. This is not dominated by a single name, though symbol and sector correlation still require a portfolio-level study.

## Entry timing

The separate delay experiment did not justify waiting. For Hybrid SHORT (the module examined in that earlier experiment), two-bar delay was better in training but worse in validation. Engine A keeps the causal next-bar-open entry. No delayed entry is proposed for A.

## Disposition

1. Keep A LONG disabled in research configuration until a different trigger design is tested; the current crossover rules have a persistent negative result.
2. Carry the A SHORT candidate forward to the cross-engine comparison and a cost-aware option-contract study.
3. Do not change production source, enable flags, Render, Neon, credentials, or deployment settings from this report.
4. Before any live approval, re-run the candidate using the canonical replay path with exact feature parity, add portfolio concurrency and realistic execution costs, and validate on historical CE/PE premiums.

