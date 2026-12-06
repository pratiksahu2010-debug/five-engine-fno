"""Export Engine A and Hybrid premium observations and completed-trade net ROE.

The exporter is read-only. It does not update Neon or call broker APIs.
A completed trade's exit is the first fresh option bid sampled shortly after the
underlying signal's closed_at timestamp. Missing quotes remain unscored.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.roe import calculate_net_option_roe, summarize_net_roe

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

ROE_COLUMNS = [
    "signal_id", "module", "symbol", "side", "signal_status", "closed_at",
    "roe_status", "roe_type", "price_basis", "moneyness", "instrument_key",
    "entry_premium", "entry_source", "exit_bid", "exit_quote_timestamp",
    "exit_quote_delay_sec", "fee_schedule_status", "fee_schedule_note",
    "cost_breakdown_completeness",
    "gross_pnl_per_unit", "gross_roe_pct", "cost_per_unit", "cost_basis",
    "net_pnl_per_unit", "net_roe_pct", "quantity", "quantity_basis",
    "capital_deployed_rupees", "net_pnl_rupees", "brokerage_rupees",
    "exchange_charges_rupees", "stt_rupees", "stamp_duty_rupees",
    "sebi_charges_rupees", "ipft_charges_rupees", "gst_rupees",
    "other_fees_rupees", "slippage_rupees", "total_cost_rupees",
    "exit_book_age_sec",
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
                       closed_at, entry, sl, tp1, option_tracking, actual_option_costs
                  FROM signals
                 WHERE module IN (%s, %s)
                   AND option_tracking IS NOT NULL
                   AND (option_tracking ? 'contract_research'
                        OR option_tracking ? 'instrument_key')
                 ORDER BY bar_ts, symbol
                """,
                ("A", "HYBRID"),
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
                 WHERE module IN (%s, %s)
                 ORDER BY COALESCE(quote_received_at, quote_timestamp), signal_id, instrument_key
                """,
                ("A", "HYBRID"),
            )
            return cursor.fetchall()


def _net_roe_rows(signals, quote_rows):
    by_signal = {}
    for quote in quote_rows:
        by_signal.setdefault(quote.get("signal_id"), []).append(quote)
    results = []
    for signal in signals:
        calculated = calculate_net_option_roe(
            signal, by_signal.get(signal.get("id"), []),
        )
        results.append({
            "signal_id": signal.get("id"),
            "module": signal.get("module"),
            "symbol": signal.get("symbol"),
            "side": signal.get("side"),
            "signal_status": signal.get("status"),
            "closed_at": signal.get("closed_at"),
            **calculated,
        })
    return results


def _net_roe_summary(rows):
    report = {}
    for module in ("A", "HYBRID"):
        module_rows = [row for row in rows if row.get("module") == module]
        report[module] = {
            "overall": summarize_net_roe(module_rows),
            "by_side": {
                side: summarize_net_roe([row for row in module_rows if row.get("side") == side])
                for side in ("LONG", "SHORT")
            },
        }
    report["important_note"] = (
        "Premium ROE uses ask-side entry and first fresh bid within 30 seconds after "
        "signal close. Estimated costs are used unless manually reconciled actual costs "
        "and quantity are present. It is paper-observed, not a historical option backtest."
    )
    return report


def main():
    parser = argparse.ArgumentParser(description="Export Engine A and Hybrid option premium net ROE")
    parser.add_argument("--out", default="a_hybrid_option_research.csv")
    parser.add_argument("--quotes-out", default=None,
                        help="CSV path for raw quote tape (default: <out>_quote_tape.csv)")
    parser.add_argument("--roe-out", default="a_hybrid_net_roe_trades.csv")
    parser.add_argument("--summary-out", default="a_hybrid_net_roe_summary.json")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL") or os.getenv("NEON_DATABASE_URL"))
    args = parser.parse_args()
    if not args.database_url:
        raise SystemExit("Set DATABASE_URL (or NEON_DATABASE_URL), or pass --database-url")

    signals = load_rows(args.database_url)
    records = flatten_option_research(signals)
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

    roe_rows = _net_roe_rows(signals, quote_records)
    roe_output = Path(args.roe_out)
    roe_output.parent.mkdir(parents=True, exist_ok=True)
    with roe_output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ROE_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(roe_rows)

    summary = _net_roe_summary(roe_rows)
    summary_output = Path(args.summary_out)
    summary_output.parent.mkdir(parents=True, exist_ok=True)
    summary_output.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"Exported {len(records)} contract summaries from A + Hybrid to {output}")
    print(f"Exported {len(quote_records)} timestamped quote rows to {quote_output}")
    print(f"Exported {len(roe_rows)} per-signal premium ROE rows to {roe_output}")
    print(f"Net ROE summary written to {summary_output}")
    print("No database writes or broker requests were made.")


if __name__ == "__main__":
    main()
