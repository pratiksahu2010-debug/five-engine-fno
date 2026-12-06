# Engine A CALL/PUT contract research design

## Status

Research instrumentation only. The change does not alter Engine A's underlying LONG/SHORT signal rules, underlying stop/targets, Hybrid, runtime enable flags, or order execution. It does not claim that any option contract is profitable.

## Contract mapping

The scanner uses the nearest eligible expiry (subject to `OPTION_MIN_DAYS`) and identifies three contracts for the signal direction:

| Underlying signal | Primary ATM | Primary one-ITM | OTM observation |
|---|---|---|---|
| LONG / CALL BUY | Nearest strike to spot | Nearest strike below spot | Nearest strike above spot |
| SHORT / PUT BUY | Nearest strike to spot | Nearest strike above spot | Nearest strike below spot |

Only ATM and one-ITM are eligible for primary selection. When quote liquidity checks are enabled, a primary candidate must pass the existing spread, volume, OI, depth and freshness checks. If both pass, the existing ranking prefers tighter spread and stronger liquidity, then distance from spot. If neither passes and strict liquidity checks are disabled, the scanner retains the ATM fallback and labels it unverified. If strict checks are enabled, it rejects the option mapping when neither primary candidate passes.

OTM is observation-only. It is never used as the alert's selected contract, does not affect the underlying signal, and does not determine the selected contract's entry or risk levels.

## Premium observation

The selected primary contract and the OTM observation are tracked separately while the underlying signal remains open:
- Initial long-option entry reference uses the ask when the quote is fresh; LTP is a tagged fallback.
- Subsequent marks prefer the bid, representing a more conservative liquidation-side reference.
- Quote age and exchange timestamp ordering are checked.
- MFE/MAE and configured estimated costs are recorded independently for ATM, ITM and OTM candidates.
- OTM data is labelled `OBSERVATION_ONLY`; it is not an executed trade or a simulated fill.

## Exporting captured observations

After the all-candidate tracking change is merged and deployed, the stored observations can be exported read-only from Neon:

```bash
DATABASE_URL='your-Neon-connection-string' python scripts/export_option_research.py --out engine_a_option_research.csv
```

The CSV contains one row per signal and candidate (ATM, ITM or OTM), including quote freshness, entry reference, bid-side MFE/MAE, quote sample count and the candidate's selected/observation-only status. The exporter performs SELECT only; it does not alter the database or contact Upstox.

## What is not yet validated

This is not a premium-based historical backtest. The quote tracker records live observations only while a signal is open; current underlying OHLCV replay cannot prove option profitability. Before choosing ATM versus ITM, or deciding whether OTM deserves promotion, obtain historical option candles and preferably quote/depth snapshots with:
- instrument key, underlying, CE/PE, strike and expiry;
- timestamped bid, ask, LTP, volume and open interest;
- implied volatility and delta where available;
- actual brokerage, exchange charges, taxes and realistic slippage.

Evaluate CALL and PUT separately. Compare premium-based net expectancy, profit factor, drawdown, losing streaks and sample size across chronological train/validation/untouched holdout periods. Do not optimise on the same holdout used for final reporting.

## Operational boundary

The work is delivered on a draft pull request for CI review. It has not been merged, deployed to Render, or applied to Neon. No orders are placed.
