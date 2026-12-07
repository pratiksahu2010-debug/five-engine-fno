"""Chronological all-symbol Engine A replay for CSV folders or ZIP archives.

Example:
python scripts/replay_universe.py --input data/nse-history.zip --out-dir research/a_run

Reports underlying-price R only. The configurable cost is a sensitivity
assumption per trade, not a measured option spread, fee, or slippage estimate.
"""
from __future__ import annotations

import argparse
from io import BytesIO
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.common import SymbolInfo
from app.replay import ReplayConfig, replay_symbol, summarize_replay


def chronological_sessions(sessions: list[str], train_fraction: float = 0.60,
                           validation_fraction: float = 0.20) -> dict[str, list[str]]:
    ordered = sorted(set(sessions))
    if len(ordered) < 10:
        raise ValueError("at least 10 distinct sessions are required for chronological splits")
    if not 0 < train_fraction < 1 or not 0 < validation_fraction < 1:
        raise ValueError("split fractions must be between zero and one")
    if train_fraction + validation_fraction >= 1:
        raise ValueError("train + validation fractions must be below one")
    n_train = int(len(ordered) * train_fraction)
    n_validation = int(len(ordered) * validation_fraction)
    if n_train < 1 or n_validation < 1 or n_train + n_validation >= len(ordered):
        raise ValueError("fractions leave an empty chronological split")
    return {
        "train": ordered[:n_train],
        "validation": ordered[n_train:n_train + n_validation],
        "unseen": ordered[n_train + n_validation:],
    }


def _read_sources(source: Path):
    if source.is_dir():
        for path in sorted(source.rglob("*.csv")):
            yield path.stem, path.name, path.read_bytes()
    elif source.is_file() and source.suffix.lower() == ".zip":
        with ZipFile(source) as archive:
            for name in sorted(n for n in archive.namelist()
                               if n.lower().endswith(".csv") and not n.endswith("/")):
                member = Path(name)
                yield member.stem, name, archive.read(name)
    else:
        raise ValueError("--input must be a directory of CSV files or a .zip archive")


def _symbol_name(stem: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", stem).upper()
    if not cleaned:
        raise ValueError(f"cannot derive symbol from filename {stem!r}")
    return cleaned


def filter_weekend_sessions(data: pd.DataFrame, include_weekend_sessions: bool = False) -> tuple[pd.DataFrame, int]:
    """Exclude Saturday/Sunday bars by default before replay and session splitting.

    The historical research archive intentionally excludes the 2026-11-08
    Sunday anomaly. Weekend sessions can only be included when explicitly
    requested for a separately documented special-session study.
    """
    if not isinstance(data.index, pd.DatetimeIndex) or data.index.tz is None:
        raise ValueError("weekend filtering requires timezone-aware timestamps")
    if include_weekend_sessions:
        return data, 0
    weekday_mask = data.index.tz_convert("Asia/Kolkata").day_of_week < 5
    excluded = int((~weekday_mask).sum())
    return data.loc[weekday_mask].copy(), excluded


def _summaries(trades: list[dict], cost_r: float) -> dict:
    gross = summarize_replay(trades)
    net_trades = [dict(row, gross_r=float(row["gross_r"]) - cost_r) for row in trades]
    net = summarize_replay(net_trades)
    result = {}
    for engine, metrics in gross.items():
        result[engine] = {
            "gross_underlying_r": metrics,
            "after_assumed_cost_underlying_r": net.get(engine, {}),
        }
    return result


def run(input_path: Path, out_dir: Path, timestamp_column: str,
        tick: float, cost_r: float, include_weekend_sessions: bool = False) -> dict:
    if tick <= 0 or cost_r < 0:
        raise ValueError("tick must be positive and assumed cost R cannot be negative")
    all_trades = []
    all_sessions = set()
    symbol_count = 0
    excluded_weekend_bars = 0
    for stem, source_name, raw in _read_sources(input_path):
        symbol = _symbol_name(stem)
        data = pd.read_csv(BytesIO(raw))
        if timestamp_column not in data.columns:
            raise ValueError(f"{source_name}: missing timestamp column {timestamp_column!r}")
        timestamps = pd.to_datetime(data.pop(timestamp_column), errors="raise")
        if timestamps.dt.tz is None:
            raise ValueError(f"{source_name}: timestamps must include timezone (IST preferred)")
        data.index = pd.DatetimeIndex(timestamps)
        data.index.name = "timestamp"
        data, excluded = filter_weekend_sessions(data, include_weekend_sessions)
        excluded_weekend_bars += excluded
        if data.empty:
            raise ValueError(f"{source_name}: no weekday candles remain after session filtering")
        info = SymbolInfo(symbol=symbol, key=f"HISTORICAL|{symbol}", module="fno", tick=tick)
        trades = replay_symbol(info, data, engine_ids=["A"], config=ReplayConfig())
        all_trades.extend(trades)
        all_sessions.update(str(day) for day in data.index.tz_convert("Asia/Kolkata").date)
        symbol_count += 1
    if symbol_count == 0:
        raise ValueError("no CSV files found")
    splits = chronological_sessions(sorted(all_sessions))
    split_dates = {name: set(days) for name, days in splits.items()}
    results = {}
    for name, days in splits.items():
        rows = [row for row in all_trades
                if pd.Timestamp(row["signal_bar_ts"]).date().isoformat() in split_dates[name]]
        results[name] = {
            "sessions": len(days),
            "first_session": days[0],
            "last_session": days[-1],
            "trades": len(rows),
            "metrics": _summaries(rows, cost_r),
        }
    report = {
        "engine": "A",
        "symbols": symbol_count,
        "sessions": len(all_sessions),
        "trade_count": len(all_trades),
        "weekend_bars_excluded": excluded_weekend_bars,
        "weekend_sessions_included": bool(include_weekend_sessions),
        "split_method": "chronological by unique exchange session across the supplied universe",
        "cost_assumption_r_per_trade": cost_r,
        "pnl_basis": "underlying-price R only; not CE/PE option premium P&L",
        "drawdown_note": "trade-sequence drawdown sorted by signal time and symbol; not a capital-weighted concurrent portfolio drawdown",
        "splits": results,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(all_trades).to_csv(out_dir / "engine_a_trades.csv", index=False)
    (out_dir / "engine_a_summary.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return report


def main():
    parser = argparse.ArgumentParser(description="Chronological all-symbol Engine A replay")
    parser.add_argument("--input", required=True, type=Path, help="CSV directory or ZIP archive")
    parser.add_argument("--out-dir", default="engine_a_replay", type=Path)
    parser.add_argument("--timestamp-column", default="timestamp")
    parser.add_argument("--tick", type=float, default=0.05)
    parser.add_argument("--cost-r", type=float, default=0.10,
                        help="hypothetical cost sensitivity in R per completed trade (default: 0.10)")
    parser.add_argument("--include-weekend-sessions", action="store_true",
                        help="explicitly include weekend special sessions; excluded by default")
    args = parser.parse_args()
    report = run(args.input, args.out_dir, args.timestamp_column, args.tick, args.cost_r,
                 include_weekend_sessions=args.include_weekend_sessions)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
