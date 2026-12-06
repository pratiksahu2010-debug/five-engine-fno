# Engine A option quote tape

This research-only tape stores timestamped option quote observations for the ATM,
ITM and OTM candidates attached to an Engine A signal. It is separate from the
compact JSONB MFE/MAE summary and is intended for offline analysis.

Each row stores both:
- `quote_timestamp` / `quote_received_at`: local UTC time when the changed
  WebSocket snapshot was received. This is used for quote freshness and
  observation deduplication.
- `exchange_trade_timestamp`: Upstox LTPC last-traded time. It can remain
  unchanged while bid/ask depth changes, so it must not be used as the order-book
  update timestamp.

The V3 parser rejects out-of-order last-trade timestamps, but accepts changed
bid/ask, quantities, LTP, volume or OI when the last-trade timestamp is unchanged.
An identical repeated book is not treated as a new quote update. The independent
sampler polls the latest cache every two seconds and stores changed snapshots for
Engine A candidates only. It retains a closed signal's contracts for up to 15
minutes after the scanner observes the signal close.

This is a sampled latest-state tape, **not a complete exchange tick-by-tick
record**: multiple book changes between polls can be missed. The provider payload
does not expose a separate exchange order-book update timestamp in the decoded
LTPC fields, so local receipt time is explicitly labelled as observation time.
The schema migration adds separate receipt and last-trade timestamp columns.

The tape does not gate signals, select a different contract, place orders or
claim executable fills. Long-option entry/exit analysis should use ask-to-bid
assumptions and apply separately measured fees and slippage.

## Scope and limitations

The sampler observes Engine A contracts while the signal is open and for up to
15 minutes after the scanner detects closure. Upstox standard-account quote
availability and feed freshness determine what is captured. This is forward
collection, not historical option-chain recovery.


## Export

After the quote-tape schema migration has been applied by an approved deployment,
run the read-only exporter:

```bash
DATABASE_URL='your-Neon-connection-string' python scripts/export_option_research.py
```

It writes the contract summary CSV and a separate
`engine_a_option_research_quote_tape.csv` containing the timestamped raw
observations. The script performs SELECT queries only.


## Independent order-book freshness

LTPC-only packets can refresh the last traded price without carrying bid/ask
depth. The stream cache preserves the last known depth in that case, but does
not refresh its independent `book_received_at` timestamp. Each observation
therefore exports both LTP receipt age (`quote_age_sec`) and depth receipt age
(`book_quote_age_sec`). Premium execution research must reject or separately
classify stale/missing depth rather than treating an LTP update as a fresh
executable bid/ask. Migration 12 adds the depth timestamp and age columns.
