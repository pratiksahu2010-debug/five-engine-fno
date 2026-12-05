"""Run the offline five-engine replay against a timestamped OHLCV CSV.

Example:
python scripts/replay_csv.py --csv data/reliance_5m.csv --symbol RELIANCE \
  --instrument-key "NSE_EQ|INE002A01018" --tick 0.05 \
  --trades-out reliance_trades.csv
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.common import SymbolInfo
from app.replay import ReplayConfig, replay_symbol, summarize_replay


def main():
    parser = argparse.ArgumentParser(description="Offline causal replay for the five F&O signal engines")
    parser.add_argument("--csv", required=True, help="CSV with timestamp, open, high, low, close, volume")
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--instrument-key", default="HISTORICAL_CSV")
    parser.add_argument("--tick", type=float, default=0.05)
    parser.add_argument("--timestamp-column", default="timestamp")
    parser.add_argument("--engines", default="A,D,G,MORNING_V1,HYBRID")
    parser.add_argument(
        "--morning-native", action="store_true",
        help="Replay only Morning V1 with its separate 2.5 ATR stop and no fixed target",
    )
    parser.add_argument(
        "--include-morning-native", action="store_true",
        help="Include baseline and native-stop Morning V1 variants in one pass",
    )
    parser.add_argument("--trades-out", default="replay_trades.csv")
    args = parser.parse_args()

    data = pd.read_csv(args.csv)
    if args.timestamp_column not in data.columns:
        raise SystemExit(f"Missing timestamp column: {args.timestamp_column}")
    timestamps = pd.to_datetime(data.pop(args.timestamp_column), errors="raise")
    if timestamps.dt.tz is None:
        raise SystemExit("CSV timestamps must include a timezone, preferably +05:30 (IST)")
    data.index = pd.DatetimeIndex(timestamps)
    data.index.name = "timestamp"

    engines = [item.strip().upper() for item in args.engines.split(",") if item.strip()]
    info = SymbolInfo(
        symbol=args.symbol.upper(), key=args.instrument_key, module="fno",
        tick=args.tick,
    )
    trades = replay_symbol(
        info, data, engine_ids=engines,
        config=ReplayConfig(morning_native=args.morning_native),
        include_morning_native=args.include_morning_native,
    )
    summary = summarize_replay(trades)
    pd.DataFrame(trades).to_csv(args.trades_out, index=False)
    print(json.dumps({
        "symbol": info.symbol,
        "engines": engines,
        "trades": len(trades),
        "summary": summary,
        "trades_csv": str(Path(args.trades_out).resolve()),
        "pnl_basis": "underlying-price gross R; not option-premium P&L",
    }, indent=2, default=str))


if __name__ == "__main__":
    main()
