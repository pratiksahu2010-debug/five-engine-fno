"""Export Engine A ATM/ITM/OTM premium observations from Neon to CSV.

Usage:
  DATABASE_URL='postgresql://...' python scripts/export_option_research.py --out option_research.csv

The script is read-only. It does not update Neon or call broker APIs.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path

COLUMNS = [
    "signal_id", "module", "symbol", "side", "bar_ts", "trade_day",
    "signal_status", "underlying_entry", "underlying_sl", "underlying_tp1",
    "moneyness", "candidate_status", "instrument_key", "option_symbol",
    "strike", "expiry", "tracking_status", "entry_price", "entry_source",
    "entry_bid", "entry_ask", "entry_ltp", "last_bid", "last_ask", "last_ltp",
    "mark_source", "entry_quote_timestamp", "last_quote_timestamp",
    "last_quote_age_sec", "mfe_points", "mae_points", "mfe_pct", "mae_pct",
    "estimated_total_cost_pct", "estimated_net_mfe_pct", "estimated_net_mae_pct",
    "quote_samples",
]


def _mapping(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            return decoded if isinstance(decoded, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def flatten_option_research(rows):
    """Create one export row per signal x moneyness candidate."""
    flattened = []
    for signal in rows:
        tracking = _mapping(signal.get("option_tracking"))
        candidates = _mapping(tracking.get("contract_research"))
        for label in ("ATM", "ITM", "OTM"):
            candidate = _mapping(candidates.get(label))
            if not candidate:
                continue
            flattened.append({
                "signal_id": signal.get("id"),
                "module": signal.get("module"),
                "symbol": signal.get("symbol"),
                "side": signal.get("side"),
                "bar_ts": signal.get("bar_ts"),
                "trade_day": signal.get("trade_day"),
                "signal_status": signal.get("status"),
                "underlying_entry": signal.get("entry"),
                "underlying_sl": signal.get("sl"),
                "underlying_tp1": signal.get("tp1"),
                "moneyness": label,
                "candidate_status": candidate.get("status"),
                "instrument_key": candidate.get("instrument_key"),
                "option_symbol": candidate.get("tsym"),
                "strike": candidate.get("strike"),
                "expiry": candidate.get("expiry"),
                **{
                    key: candidate.get(key)
                    for key in COLUMNS
                    if key in candidate and key not in {
                        "signal_id", "module", "symbol", "side", "bar_ts",
                        "trade_day", "signal_status", "underlying_entry",
                        "underlying_sl", "underlying_tp1", "moneyness",
                        "candidate_status", "instrument_key", "option_symbol",
                        "strike", "expiry",
                    }
                },
            })
    return flattened


def load_rows(dsn: str):
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
    except ImportError as exc:
        raise SystemExit("Install psycopg2-binary before running this exporter") from exc

    with psycopg2.connect(dsn) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT id, module, symbol, side, bar_ts, trade_day, status,
                       entry, sl, tp1, option_tracking
                  FROM signals
                 WHERE module = %s
                   AND option_tracking IS NOT NULL
                   AND option_tracking ? 'contract_research'
                 ORDER BY bar_ts, symbol
                """,
                ("A",),
            )
            return cursor.fetchall()


QUOTE_COLUMNS = [
    "signal_id", "module", "symbol", "side", "underlying_entry", "moneyness",
    "candidate_status", "instrument_key", "quote_timestamp", "quote_received_at",
    "exchange_trade_timestamp", "book_received_at", "book_quote_age_sec", "bid", "ask", "ltp", "bid_qty", "ask_qty",
    "volume", "open_interest", "spread_pct", "quote_age_sec",
    "implied_volatility", "delta", "gamma", "theta", "vega",
]


def load_quote_tape(dsn: str):
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
    except ImportError as exc:
        raise SystemExit("Install psycopg2-binary before running this exporter") from exc

    with psycopg2.connect(dsn) as connection:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT signal_id, module, symbol, side, underlying_entry, moneyness,
                       candidate_status, instrument_key, quote_timestamp, quote_received_at,
                       exchange_trade_timestamp, book_received_at, book_quote_age_sec, bid, ask, ltp, bid_qty, ask_qty,
                       volume, open_interest, spread_pct, quote_age_sec,
                       implied_volatility, delta, gamma, theta, vega
                  FROM option_quote_observations
                 WHERE module = %s
                 ORDER BY quote_received_at, signal_id, instrument_key
                """,
                ("A",),
            )
            return cursor.fetchall()


def main():
    parser = argparse.ArgumentParser(description="Export Engine A option premium research observations")
    parser.add_argument("--out", default="engine_a_option_research.csv")
    parser.add_argument("--quotes-out", default=None,
                        help="CSV path for raw quote tape (default: <out>_quote_tape.csv)")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL") or os.getenv("NEON_DATABASE_URL"))
    args = parser.parse_args()
    if not args.database_url:
        raise SystemExit("Set DATABASE_URL (or NEON_DATABASE_URL), or pass --database-url")

    records = flatten_option_research(load_rows(args.database_url))
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)

    quote_records = load_quote_tape(args.database_url)
    quote_output = Path(args.quotes_out) if args.quotes_out else output.with_name(
        output.stem + "_quote_tape.csv"
    )
    quote_output.parent.mkdir(parents=True, exist_ok=True)
    with quote_output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=QUOTE_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(quote_records)

    print(f"Exported {len(records)} contract summaries from Engine A to {output}")
    print(f"Exported {len(quote_records)} timestamped quote rows to {quote_output}")
    print("No database writes or broker requests were made.")


if __name__ == "__main__":
    main()
