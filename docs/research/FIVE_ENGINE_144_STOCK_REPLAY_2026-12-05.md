# Five-engine 144-stock replay — 5 December 2026

## Executive result

The five engines and the separate Morning V1 native-stop experiment were replayed over the 144-stock NSE F&O underlying universe. The strongest validation result was **Hybrid** (330 validation trades, 56.06% win rate, +0.2850R expectancy, 1.7725 profit factor). However, its training expectancy was only +0.0103R and PF 1.0211. That gap is a regime-stability warning, not a live approval.

**Keep all five live engine flags disabled.** These are underlying-price gross-R results, not option-premium P&L. They do not validate the 6–7% premium target.

## Data and split

- 144 symbols; exact match to the bot's 144 fixed stock F&O underlyings
- 650,016 raw rows: 4,500 regular-session bars per symbol across 60 standard sessions, plus 14 bars per symbol for the special Muhurat session
- Regular sessions: 7 September–4 December 2026
- Training block: first 42 regular sessions (7 September–6 November)
- Warm-up: first 8 sessions within the training block
- Scored training: remaining 34 sessions (18 September–6 November)
- Untouched validation: final 18 sessions (9 November–4 December)
- The 8 November Muhurat session is excluded from the regular-session split because it uses a special 14:20–15:30 IST schedule, not the normal 75-bar session. It is valid exchange data, not corrupt data. See [NSE Circular NSE/CMTR/76941](https://archives.nseindia.com/content/circulars/CMTR76941.pdf).
- Source archive: [legacy repository Actions run](https://github.com/pratiksahu2010-debug/nse_upstox_signal_bot/actions/runs/47481792537)

## Replay assumptions

- Completed 5-minute underlying candles only
- Signal evaluated at candle close; entry at next 5-minute bar open
- Common baseline: 1.2 ATR stop, 1.5R target, maximum 12 bars
- Live scanner time window: 09:20–15:00 IST
- No overnight positions
- Stop-first if SL and TP are both touched in the same bar
- Adverse stop gaps filled at the worse opening price; favorable target gaps filled at target
- G and Morning V1 use one signal per symbol per session
- Morning V1 native variant: 2.5 ATR stop, no fixed target, exit at stop or session close
- All results are gross; no brokerage, exchange charges, slippage, spread, or market impact included

## Training versus validation

| Engine | Train trades | Train win rate | Train expectancy | Train PF | Validation trades | Validation win rate | Validation expectancy | Validation PF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 10,413 | 42.57% | -0.0098R | 0.9810 | 5,400 | 45.80% | +0.0603R | 1.1238 |
| D | 7,946 | 43.42% | +0.0253R | 1.0482 | 4,000 | 43.65% | +0.0299R | 1.0574 |
| G | 3,267 | 45.00% | +0.0591R | 1.1166 | 1,757 | 42.91% | +0.0145R | 1.0271 |
| MORNING_V1 | 27 | 48.15% | +0.1801R | 1.3959 | 18 | 50.00% | +0.0368R | 1.0735 |
| MORNING_V1_NATIVE | 27 | 48.15% | +0.0618R | 1.1357 | 18 | 50.00% | +0.0754R | 1.1763 |
| HYBRID | 423 | 44.68% | +0.0103R | 1.0211 | 330 | 56.06% | +0.2850R | 1.7725 |

## Interpretation

- **Hybrid:** strongest validation result, but only near break-even in training. It is the best candidate for further research, not for live enablement. Validate on a later, untouched period and with real option-premium fills.
- **D:** small positive expectancy in both periods, but PF around 1.05 leaves little room for trading costs.
- **G:** positive in training but almost flat in validation; not robust enough yet.
- **A:** negative training expectancy and positive validation expectancy; performance is inconsistent across periods.
- **Morning V1:** only 18 validation trades across 17 symbols. The apparent positive expectancy is too small-sample to trust. The native 2.5 ATR variant is a separate experiment, not a proven improvement.

The engines overlap. Excluding the Morning native duplicate variant, 11.66% of scored-training symbol/bar events and 11.80% of validation symbol/bar events generated signals from more than one engine. Treat each engine's metrics as independent signal research—not as independent portfolio trades.

## Scope limitations

- This archive contains stock-underlying candles only. No index-underlying candles were included.
- It contains no historical CE/PE option-premium candles. Underlying R cannot be translated reliably into a 6–7% option-premium target because option price also depends on strike, expiry, IV, spread, liquidity, and time decay.
- The replay is not a portfolio simulation: no simultaneous-position cap, lot sizing, margin, correlation control, or execution-cost model is applied.
- The historical period is limited to 60 standard sessions.

## Next gates

1. Obtain historical option-premium candles for the exact liquid strike/expiry selected at each signal and replay executable bid/ask fills with costs.
2. Add index-underlying history and run the same split for the six supported indices.
3. Extend the out-of-sample window before considering any engine enablement.
4. Keep all live flags at `0` until these gates are passed and the user explicitly approves changes.
