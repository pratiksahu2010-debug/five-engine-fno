"""Causal offline replay for all five signal engines.

This is research-only. It never places orders and reports underlying-price R,
not option-premium P&L. Signals are evaluated on completed bars and entered
at the next completed bar's open.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import time

import numpy as np
import pandas as pd

from .config import IST
from .common import Ctx, SymbolInfo
from .indicators import Features
from .morning_breakout_research import add_morning_breakout_features
from .signal_engines import ema_cross, donchian, opening_range, morning_v1, hybrid
from .signal_engines.base import directional_round

REPLAY_ENGINES = {
    "A": ema_cross,
    "D": donchian,
    "G": opening_range,
    "MORNING_V1": morning_v1,
    "HYBRID": hybrid,
}
_ORIGINAL_REPLAY_ENGINES = dict(REPLAY_ENGINES)


@dataclass(frozen=True)
class ReplayConfig:
    stop_atr: float = 1.2
    target_r: float = 1.5
    max_bars: int = 12
    morning_native: bool = False
    morning_stop_atr: float = 2.5
    session_end: time = time(15, 30)
    candle_minutes: int = 5


def _validate_frame(frame: pd.DataFrame) -> pd.DataFrame:
    required = ("open", "high", "low", "close", "volume")
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError("historical frame is empty")
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None:
        raise ValueError("historical timestamps must be timezone-aware")
    if not frame.index.is_monotonic_increasing or frame.index.has_duplicates:
        raise ValueError("historical timestamps must be unique and ascending")
    if any(column not in frame.columns for column in required):
        raise ValueError("historical frame is missing OHLCV columns")
    out = frame.loc[:, required].copy()
    out.index = out.index.tz_convert(IST)
    values = out.apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("historical OHLCV contains missing or non-finite values")
    if ((out["volume"] < 0).any() or (out["high"] < out["low"]).any()
            or (out["high"] < out[["open", "close"]].max(axis=1)).any()
            or (out["low"] > out[["open", "close"]].min(axis=1)).any()):
        raise ValueError("historical OHLCV contains impossible bars")
    return out


def _add_replay_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Precompute indicators and Morning V1 context once per symbol."""
    enriched = add_morning_breakout_features(frame)
    slot = enriched.index.hour * 60 + enriched.index.minute
    same_slot = enriched["volume"].groupby(slot).transform(
        lambda values: values.shift(1).rolling(5, min_periods=3).mean()
    )
    fallback = enriched["volume"].shift(1).rolling(20, min_periods=1).mean()
    baseline = same_slot.where(same_slot.notna() & (same_slot > 0), fallback)
    enriched["rvol"] = (
        enriched["volume"] / baseline.replace(0, np.nan)
    ).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    return enriched


def _features_at(enriched: pd.DataFrame, pos: int, candle_minutes: int = 5):
    """O(1) feature extraction after one vectorized indicator pass."""
    if pos < 44:
        return None
    window = enriched.iloc[pos - 44:pos + 1]
    required = ("open", "high", "low", "close", "volume")
    ohlcv = window.loc[:, required].to_numpy(dtype=float)
    if not np.isfinite(ohlcv).all():
        return None
    op, hi, lo, cl, vol = ohlcv.T
    if ((vol < 0).any() or (hi < lo).any()
            or (hi < np.maximum(op, cl)).any()
            or (lo > np.minimum(op, cl)).any()):
        return None
    row = enriched.iloc[pos]
    needed = [row.ema9, row.ema21, row.vwap, row.rsi, row.adx,
              row.pdi, row.mdi, row.atr, row.close, row.rvol]
    if any(pd.isna(value) or not np.isfinite(float(value)) for value in needed):
        return None
    if (row.atr <= 0 or row.close <= 0 or not 0 <= row.rsi <= 100
            or not 0 <= row.adx <= 100 or row.pdi < 0 or row.mdi < 0):
        return None
    slope_ref = float(enriched["ema21"].iloc[pos - 3])
    rsi_prev = float(enriched["rsi"].iloc[pos - 1])
    adx_prev2 = float(enriched["adx"].iloc[pos - 2])
    if not all(np.isfinite(value) for value in (slope_ref, rsi_prev, adx_prev2)):
        return None
    diff = (enriched["ema9"].iloc[pos - 20:pos + 1]
            - enriched["ema21"].iloc[pos - 20:pos + 1]).to_numpy(dtype=float)
    signs = np.sign(diff)
    flips = np.nonzero(np.diff(signs) != 0)[0]
    n_cross = int(len(flips))
    cross_age = int((len(signs) - 1) - (flips[-1] + 1)) if n_cross else None
    rng = float(row.high - row.low)
    body = abs(float(row.close - row.open))
    return Features(
        bar_ts=enriched.index[pos],
        bar_end=enriched.index[pos] + pd.Timedelta(minutes=candle_minutes),
        open=float(row.open), high=float(row.high), low=float(row.low), close=float(row.close),
        volume=float(row.volume), ema9=float(row.ema9), ema21=float(row.ema21),
        ema21_slope=float(row.ema21 - slope_ref), vwap=float(row.vwap),
        rsi=float(row.rsi), rsi_prev=rsi_prev, adx=float(row.adx),
        adx_prev2=adx_prev2, adx_max10=float(enriched["adx"].iloc[pos - 9:pos + 1].max()),
        pdi=float(row.pdi), mdi=float(row.mdi), atr=float(row.atr),
        atr_pct=float(row.atr / row.close * 100), rvol=float(row.rvol),
        crosses20=n_cross, cross_age=cross_age,
        body_frac=(body / rng) if rng > 0 else 0.0,
        close_pos=(float(row.close - row.low) / rng) if rng > 0 else 0.5,
        range_atr=(rng / float(row.atr)) if rng > 0 else 0.0,
    )


def _fresh_cross_candidate(pos: int, side: int, signs, dates) -> bool:
    for age in range(3):
        at = pos - age
        if at <= 0:
            continue
        before, after = signs[at - 1], signs[at]
        crossed = (before <= 0 and after > 0) if side > 0 else (before >= 0 and after < 0)
        if crossed and dates[at] == dates[pos]:
            return True
    return False


def _candidate_context(enriched: pd.DataFrame):
    """Cheap necessary-condition masks; the live strategy modules remain final authority."""
    index = enriched.index
    dates = np.asarray([stamp.date() for stamp in index], dtype=object)
    diff = (enriched["ema9"] - enriched["ema21"]).to_numpy(dtype=float)
    signs = np.sign(diff)
    high = enriched["high"].to_numpy(dtype=float)
    low = enriched["low"].to_numpy(dtype=float)
    close = enriched["close"].to_numpy(dtype=float)
    donchian_high = pd.Series(high).rolling(12, min_periods=12).max().shift(1).to_numpy()
    donchian_low = pd.Series(low).rolling(12, min_periods=12).min().shift(1).to_numpy()
    morning_high = pd.Series(high).rolling(20, min_periods=20).max().shift(1).to_numpy()
    morning_low = pd.Series(low).rolling(20, min_periods=20).min().shift(1).to_numpy()
    opening_ranges = {}
    for day, group in enriched.groupby(dates, sort=True):
        if len(group) < 4:
            continue
        first_three = group.iloc[:3]
        observed = tuple(stamp.hour * 60 + stamp.minute for stamp in first_three.index)
        if observed == (555, 560, 565):
            opening_ranges[day] = (
                float(first_three["high"].max()), float(first_three["low"].min())
            )
    return dates, signs, donchian_high, donchian_low, morning_high, morning_low, opening_ranges, close


def _candidate_engines(pos: int, features: Features, context) -> set[str]:
    dates, signs, dh, dl, mh, ml, opening_ranges, close = context
    day = dates[pos]
    candidates = set()
    if (_fresh_cross_candidate(pos, 1, signs, dates)
            or _fresh_cross_candidate(pos, -1, signs, dates)):
        candidates.update(("A", "HYBRID"))
    if pos >= 12 and (
        (np.isfinite(dh[pos]) and close[pos] > dh[pos])
        or (np.isfinite(dl[pos]) and close[pos] < dl[pos])
    ):
        candidates.add("D")
    opening_range = opening_ranges.get(day)
    if opening_range is not None and (
        close[pos] > opening_range[0] or close[pos] < opening_range[1]
    ):
        candidates.add("G")
    if (time(9, 45) <= features.bar_end.time() <= time(11, 0)
            and pos >= 20 and (
                (np.isfinite(mh[pos]) and close[pos] > mh[pos])
                or (np.isfinite(ml[pos]) and close[pos] < ml[pos])
            )):
        candidates.add("MORNING_V1")
    return candidates


def _simulate_one(signal, frame: pd.DataFrame, signal_pos: int,
                  info: SymbolInfo, engine_id: str, config: ReplayConfig) -> dict | None:
    entry_pos = signal_pos + 1
    if entry_pos >= len(frame):
        return None
    signal_ts = frame.index[signal_pos]
    entry_ts = frame.index[entry_pos]
    if (entry_ts.date() != signal_ts.date()
            or entry_ts - signal_ts != pd.Timedelta(minutes=config.candle_minutes)):
        return None

    side = 1 if signal.side == "LONG" else -1
    entry = float(frame["open"].iloc[entry_pos])
    atr = float(signal.atr)
    if not math.isfinite(entry) or entry <= 0 or not math.isfinite(atr) or atr <= 0:
        return None
    native_morning = engine_id == "MORNING_V1" and config.morning_native
    stop_atr = config.morning_stop_atr if native_morning else config.stop_atr
    raw_stop = entry - side * stop_atr * atr
    stop = directional_round(raw_stop, info.tick, "down" if side > 0 else "up")
    risk = abs(entry - stop)
    if not math.isfinite(risk) or risk <= 0:
        return None
    target = None if native_morning else directional_round(
        entry + side * config.target_r * risk, info.tick,
        "up" if side > 0 else "down",
    )

    if native_morning:
        same_session = [
            pos for pos in range(entry_pos, len(frame))
            if frame.index[pos].date() == signal_ts.date()
        ]
        last_pos = same_session[-1] if same_session else entry_pos - 1
    else:
        last_pos = min(len(frame) - 1, entry_pos + config.max_bars - 1)
    exit_price = None
    exit_ts = None
    exit_reason = None
    bars_held = 0
    for pos in range(entry_pos, last_pos + 1):
        ts = frame.index[pos]
        if ts.date() != signal_ts.date():
            break
        bar_end = ts + pd.Timedelta(minutes=config.candle_minutes)
        if bar_end.time() > config.session_end:
            break
        bar = frame.iloc[pos]
        op, hi, lo, close = (float(bar[key]) for key in ("open", "high", "low", "close"))
        bars_held += 1
        hit_stop = lo <= stop if side > 0 else hi >= stop
        hit_target = (hi >= target if side > 0 else lo <= target) if target is not None else False
        if hit_stop:
            exit_price = min(op, stop) if side > 0 else max(op, stop)
            exit_ts, exit_reason = ts, "SL"
            break
        if hit_target:
            exit_price = target
            exit_ts, exit_reason = ts, "TP"
            break
        if bar_end.time() >= config.session_end or pos == last_pos:
            exit_price = close
            exit_ts, exit_reason = ts, "EOD" if bar_end.time() >= config.session_end else "TIME"
            break

    if exit_price is None or exit_ts is None:
        return None
    gross_points = side * (exit_price - entry)
    return {
        "engine": engine_id, "symbol": info.symbol, "side": signal.side,
        "signal_bar_ts": signal_ts.isoformat(), "entry_bar_ts": entry_ts.isoformat(),
        "entry": entry, "stop": stop, "target": target,
        "exit_bar_ts": exit_ts.isoformat(), "exit": exit_price,
        "exit_reason": exit_reason, "bars_held": bars_held,
        "signal_atr": atr, "risk_points": risk, "gross_points": gross_points,
        "gross_r": gross_points / risk, "gross_return_pct": gross_points / entry * 100.0,
    }


def replay_symbol(info: SymbolInfo, raw_frame: pd.DataFrame,
                  engine_ids=None, config: ReplayConfig = ReplayConfig(),
                  prefilter: bool = True,
                  include_morning_native: bool = False) -> list[dict]:
    """Replay each engine causally over one symbol's completed 5m OHLCV history."""
    frame = _validate_frame(raw_frame)
    if (config.max_bars < 1 or config.stop_atr <= 0 or config.target_r <= 0
            or config.morning_stop_atr <= 0):
        raise ValueError("invalid replay risk configuration")
    selected = tuple(engine_ids or REPLAY_ENGINES)
    unknown = set(selected) - set(REPLAY_ENGINES)
    if unknown:
        raise ValueError(f"unknown engine IDs: {sorted(unknown)}")
    enriched = _add_replay_features(frame)
    candidate_context = (
        _candidate_context(enriched)
        if prefilter and {"ema9", "ema21"}.issubset(enriched.columns) else None
    )
    trades = []
    one_per_day = {"G", "MORNING_V1"}
    signaled_days = {engine_id: set() for engine_id in selected}
    for pos in range(44, len(enriched) - 1):
        features = _features_at(enriched, pos, config.candle_minutes)
        if features is None:
            continue
        if not (time(9, 20) <= features.bar_end.time() <= time(15, 0)):
            continue
        signal_day = frame.index[pos].date()
        candidates = (
            _candidate_engines(pos, features, candidate_context)
            if candidate_context is not None else set(selected)
        )
        history = None
        for engine_id in selected:
            if engine_id in one_per_day and signal_day in signaled_days[engine_id]:
                continue
            strategy = REPLAY_ENGINES[engine_id]
            if (candidate_context is not None
                    and strategy is _ORIGINAL_REPLAY_ENGINES.get(engine_id)
                    and engine_id not in candidates):
                continue
            if history is None:
                history = enriched.iloc[:pos + 1]
            signal, _reason = strategy.evaluate(info, history, features, Ctx())
            if signal is None:
                continue
            if engine_id in one_per_day:
                signaled_days[engine_id].add(signal_day)
            trade = _simulate_one(signal, frame, pos, info, engine_id, config)
            if trade is not None:
                trades.append(trade)
            if (include_morning_native and engine_id == "MORNING_V1"
                    and not config.morning_native):
                native = _simulate_one(
                    signal, frame, pos, info, engine_id,
                    replace(config, morning_native=True),
                )
                if native is not None:
                    native["engine"] = "MORNING_V1_NATIVE"
                    trades.append(native)
    return sorted(trades, key=lambda item: (item["signal_bar_ts"], item["engine"], item["symbol"]))


def summarize_replay(trades: list[dict]) -> dict:
    grouped = defaultdict(list)
    for trade in trades:
        grouped[trade["engine"]].append(trade)
    report = {}
    for engine_id, rows in grouped.items():
        rows.sort(key=lambda item: (item["signal_bar_ts"], item["symbol"]))
        results = [float(row["gross_r"]) for row in rows]
        wins = [value for value in results if value > 0]
        losses = [value for value in results if value < 0]
        equity = peak = max_drawdown = 0.0
        for value in results:
            equity += value
            peak = max(peak, equity)
            max_drawdown = max(max_drawdown, peak - equity)
        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))
        report[engine_id] = {
            "trades": len(rows), "wins": len(wins), "losses": len(losses),
            "win_rate_pct": round(100.0 * len(wins) / len(rows), 2) if rows else 0.0,
            "expectancy_r": round(sum(results) / len(results), 4) if rows else 0.0,
            "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss else (None if gross_profit == 0 else "inf"),
            "max_drawdown_r": round(max_drawdown, 4),
            "net_r": round(sum(results), 4),
        }
    return report
