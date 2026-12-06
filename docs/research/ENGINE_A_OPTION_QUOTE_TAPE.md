# Engine A option quote tape

This research-only tape stores timestamped option quote observations for the ATM,
ITM and OTM candidates attached to an Engine A signal. It is separate from the
compact JSONB MFE/MAE summary and is intended for offline analysis.

Each row is keyed by signal, option instrument and exchange quote timestamp.
It stores module, underlying symbol and direction, underlying signal entry
reference, candidate moneyness/selection state, instrument key, bid/ask/LTP,
displayed depth quantities, volume, open interest, spread, quote age and Greeks
when the quote source supplies them. Missing Greeks remain NULL; they are never
inferred or backfilled. Duplicate observations are ignored.

The tape does not gate signals, select a different contract, place orders or
claim executable fills. Long-option entry/exit analysis should use ask-to-bid
assumptions and apply separately measured fees and slippage.

## Scope and limitations

The current engine calls quote tracking for open signals. Therefore the tape
captures while a signal is open; it does not yet promise a post-close observation
window. Upstox standard-account quote availability and freshness determine what
is captured. This is forward collection, not historical option-chain recovery.
