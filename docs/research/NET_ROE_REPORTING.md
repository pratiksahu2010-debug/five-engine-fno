# Premium-based Net ROE for Engine A and Hybrid

## What the report measures

The report calculates option-buy returns from the selected CALL/PUT contract. It is
**quote-based research, not realised broker-fill P&L**.

- Entry reference: the fresh option **ASK** saved when the signal is created. A
  positive displayed ask quantity must cover the full quantity used in the calculation.
  LTP is never substituted for the entry.
- Exit reference: the first fresh order-book **BID** received at or after the signal's
  persisted `closed_at` confirmation timestamp, within 30 seconds. The displayed bid
  quantity must cover the full calculated quantity.
- The order-book receipt timestamp must be fresh (20 seconds or less at sampling).
  A later LTP update does not make an old order book fresh.
- The quote must belong to the same database signal ID and the exact selected option
  contract's `instrument_key`. Observation-only OTM contracts are never treated as
  the selected trade.
- Missing entry depth, close time, or qualifying post-close bid leaves ROE unavailable;
  the exporter does not replace it with a later high, low, LTP, or another contract.

The entry ASK and exit BID are executable-side quote references, but they are not
actual order fills. Therefore even a trade with manually reconciled charges is labelled
`QUOTE_BASED_WITH_RECONCILED_COSTS`, not realised ROE.

## Formula

For a long option position:

`Gross P&L = (Exit bid - Entry ask) × Quantity`

`Capital deployed = Entry ask × Quantity`

`Net P&L = Gross P&L - round-trip costs`

`Net ROE % = Net P&L ÷ Capital deployed × 100`

The calculation uses the recorded actual quantity when available; otherwise it assumes
one lot using the selected contract's lot size. That one-lot case is explicitly labelled
`ONE_LOT_ASSUMED`.

## Costs

- If the signal has a positive actual quantity and an explicit
  `total_cost_rupees`, that total is used as `BROKER_COSTS_RECONCILED`. Any
  missing, negative or malformed component is left blank; the supplied total remains
  authoritative and is labelled `TOTAL_ONLY` unless a complete breakdown is present.
- If the total is absent, a complete statutory itemized breakdown is summed. The
  complete legacy aggregate (brokerage, other fees and slippage) is also accepted.
  Partial or malformed component sets fall back to the indicative Upstox/NSE estimate.
- The manual `/actualcost` command accepts brokerage, all non-brokerage charges, and
  slippage. The non-brokerage amount must aggregate exchange charges, STT, stamp duty,
  SEBI, IPFT and GST from the broker contract note. This is an aggregate reconciliation,
  not an itemised fee breakdown.
- If a complete actual total is unavailable, the exporter uses the transparent
  indicative Upstox estimate and labels it `UPSTOX_NSE_ESTIMATE`.
- The published Upstox charges page has conflicting IPFT figures in its current and
  legacy sections. Estimated IPFT is therefore flagged for contract-note confirmation;
  do not treat the estimate as an exact broker charge.

## Export command

After the option quote observation migrations (10, 11 and 12) are applied to Neon and
new A/Hybrid signals have been paper-tracked, run:

```bash
DATABASE_URL='your-Neon-connection-string' python scripts/export_option_research.py
```

Outputs:
- `a_hybrid_option_research.csv`: selected and observation-only contract snapshots
- `a_hybrid_option_research_quote_tape.csv`: signal- and contract-keyed quote records
- `a_hybrid_net_roe_trades.csv`: one completed-signal quote-based Net ROE result per
  A/Hybrid signal, including price-basis and cost-quality labels
- `a_hybrid_net_roe_summary.json`: engine totals and separate LONG/CALL and SHORT/PUT
  summaries

The exporter performs SELECT-only database reads and makes no broker requests.

## How to read the summary

- `average_net_roe_pct`: simple average of calculated completed-trade returns.
- `capital_turnover_weighted_net_roe_pct`: total net rupee P&L divided by the sum of
  each trade's deployed premium capital. This is a trade-turnover metric, not
  account-level portfolio ROE.
- `unavailable_trades`: signals without a valid entry quote, close timestamp, or
  qualifying post-close bid. These are not silently counted as zero-return trades.
- `cost_basis`: whether broker costs were reconciled or estimated.
- `price_basis`: always identifies this as quote-based, not actual fill P&L.

## Important limitations

This is forward paper-observation of option quotes, not a historical option-premium
backtest. The historical 5-minute dataset contains underlying OHLCV only and cannot
establish CE/PE premium returns. A true realised account-level return additionally
requires actual entry/exit fill prices, actual quantities, position sizing, concurrent
capital allocation and all broker charges. No orders are placed by this reporting code.
