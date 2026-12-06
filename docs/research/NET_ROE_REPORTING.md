# Premium-based Net ROE for Engine A and Hybrid

## What the report measures

The report calculates option-buy returns from the selected CALL/PUT contract, not from
the underlying stock/index price movement.

- Entry reference: fresh option ask at signal creation (LTP is retained only where
  the existing entry tracker explicitly tagged it as the fallback).
- Exit reference: the first fresh order-book bid sampled within 30 seconds after the
  underlying signal's persisted `closed_at` timestamp.
- OTM candidates remain observation-only and are never treated as the selected trade.
- Exit bid must have a fresh book timestamp (20 seconds or less); stale or missing
  exit books are reported as unavailable rather than replaced with a later high/low.

## Formula

For a long option position:

`Gross P&L per unit = Exit bid - Entry premium`

`Capital deployed = Entry premium × Quantity`

`Net P&L = Gross P&L - brokerage - exchange/statutory fees - slippage`

`Net ROE % = Net P&L ÷ Capital deployed × 100`

Actual reconciled rupee costs and quantity override estimates. A supplied total cost
is authoritative; if the total is absent, the calculator accepts either the complete
legacy aggregate (brokerage, other fees and slippage) or a complete itemized fee
breakdown. Partial or quantity-only cost records are not treated as zero-cost trades;
the published Upstox/NSE estimate is used instead and labelled `UPSTOX_NSE_ESTIMATE`.
When only an actual total is supplied, unprovided component rows remain blank rather
than being displayed as zero.

When quantity is unknown, per-unit net P&L and Net ROE are still reported, but
rupee P&L and capital deployed are left blank.

## Export command

After the option quote observation migrations (10, 11 and 12) are applied to Neon
and new A/Hybrid signals have been paper-tracked, run:

```bash
DATABASE_URL='your-Neon-connection-string' python scripts/export_option_research.py
```

Outputs:
- `a_hybrid_option_research.csv`: selected ATM/ITM and observation-only contract snapshots
- `a_hybrid_option_research_quote_tape.csv`: timestamped quote and order-book observations
- `a_hybrid_net_roe_trades.csv`: one completed-signal Net ROE result per A/Hybrid signal
- `a_hybrid_net_roe_summary.json`: engine totals and separate LONG/CALL and SHORT/PUT summaries

The exporter performs SELECT-only database reads and makes no broker requests.

The fee schedule is sourced from the official
[Upstox brokerage charges page](https://upstox.com/brokerage-charges/). Rates can
change, and exchange/product-specific contract-note amounts should override the
estimate whenever actual costs are available.

## How to read the summary

- `average_net_roe_pct`: simple average of calculated completed trade returns.
- `capital_turnover_weighted_net_roe_pct`: total net rupee P&L divided by the sum
  of each trade's deployed premium capital. This is a trade-turnover metric, not
  account-level portfolio ROE.
- `unavailable_trades`: signals without a valid entry premium, close timestamp,
  or prompt fresh exit bid. These are not silently counted as zero-return trades.
- `cost_basis`: whether actual reconciled costs were available or estimates were used.

## Important limitations

This is forward paper-observation of option quotes, not a historical option-premium
backtest. The existing historical 5-minute dataset contains underlying OHLCV only.
It cannot be used to claim CE/PE Net ROE. A true account-level return additionally
needs actual quantities, position sizing, concurrent capital allocation and all
broker charges. No orders are placed by this reporting code.
