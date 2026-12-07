from datetime import time

import pandas as pd

from app.config import IST
from app.db import MemoryStore
from app.tracker import (
    measure_excursions,
    measure_target_times,
    simulate,
    simulate_with_exit_time,
)


def _row(bar_ts):
    return {
        "side": "LONG",
        "entry": 100.0,
        "sl": 99.0,
        "tp1": 101.0,
        "tp2": 102.0,
        "bar_ts": pd.Timestamp(bar_ts, tz=IST),
    }


def _frame(rows):
    index = pd.DatetimeIndex([pd.Timestamp(item[0], tz=IST) for item in rows])
    return pd.DataFrame(
        [{"low": item[1], "high": item[2], "close": item[3]} for item in rows],
        index=index,
    )


def test_stop_exit_time_is_completed_candle_close_not_scanner_time():
    row = _row("2026-12-01 09:15")
    frame = _frame([("2026-12-01 09:20", 98.5, 100.5, 99.0)])

    status, result, exit_at = simulate_with_exit_time(row, frame, time(15, 15))

    assert status == "SL"
    assert result == -1.0
    assert exit_at == pd.Timestamp("2026-12-01 09:25", tz=IST).to_pydatetime()


def test_tp2_exit_time_uses_the_bar_that_confirms_tp2():
    row = _row("2026-12-01 09:15")
    frame = _frame([
        ("2026-12-01 09:20", 100.2, 101.2, 101.0),
        ("2026-12-01 09:25", 101.1, 102.2, 102.0),
    ])

    status, result, exit_at = simulate_with_exit_time(row, frame, time(15, 15))

    assert status == "TP2"
    assert result == 1.5
    assert exit_at == pd.Timestamp("2026-12-01 09:30", tz=IST).to_pydatetime()


def test_eod_exit_time_is_session_cutoff_candle_close():
    row = _row("2026-12-01 15:05")
    frame = _frame([("2026-12-01 15:10", 99.5, 100.5, 100.2)])

    status, result, exit_at = simulate_with_exit_time(row, frame, time(15, 15))

    assert status == "EOD"
    assert abs(result - 0.2) < 1e-9
    assert exit_at == pd.Timestamp("2026-12-01 15:15", tz=IST).to_pydatetime()


def test_legacy_simulate_api_still_returns_two_values():
    row = _row("2026-12-01 09:15")
    frame = _frame([("2026-12-01 09:20", 98.5, 100.5, 99.0)])

    assert simulate(row, frame, time(15, 15)) == ("SL", -1.0)


def test_memory_store_persists_strategy_exit_time_without_replacing_it():
    store = MemoryStore()
    expected = pd.Timestamp("2026-12-01 09:25", tz=IST).to_pydatetime()
    store.rows.append({"id": 7, "status": "OPEN", "cost_r": 0.0})

    store.update_outcome(7, "SL", -1.0, closed_at=expected)
    assert store.rows[0]["closed_at"] == expected

    later = pd.Timestamp("2026-12-01 09:30", tz=IST).to_pydatetime()
    store.update_outcome(7, "SL", -1.0, closed_at=later)
    assert store.rows[0]["closed_at"] == expected



def test_tracker_charges_adverse_opening_gap_through_initial_stop():
    row = _row("2026-12-01 09:15")
    stamp = pd.Timestamp("2026-12-01 09:20", tz=IST)
    frame = pd.DataFrame(
        [{"open": 97.0, "low": 96.0, "high": 100.0, "close": 98.0}],
        index=[stamp],
    )

    status, result, _ = simulate_with_exit_time(row, frame, time(15, 15))
    assert status == "SL"
    assert result == -3.0


def test_tracker_charges_adverse_gap_through_breakeven_after_tp1():
    row = _row("2026-12-01 09:15")
    index = pd.DatetimeIndex([
        pd.Timestamp("2026-12-01 09:20", tz=IST),
        pd.Timestamp("2026-12-01 09:25", tz=IST),
    ])
    frame = pd.DataFrame([
        {"open": 100.0, "low": 100.2, "high": 101.2, "close": 100.8},
        {"open": 98.0, "low": 97.0, "high": 100.0, "close": 99.0},
    ], index=index)

    status, result, _ = simulate_with_exit_time(row, frame, time(15, 15))
    assert status == "TP1_BE"
    assert result == -0.5



def test_tracker_charges_adverse_short_opening_gap_through_initial_stop():
    row = _row("2026-12-01 09:15")
    row.update({"side": "SHORT", "sl": 101.0, "tp1": 99.0, "tp2": 98.0})
    stamp = pd.Timestamp("2026-12-01 09:20", tz=IST)
    frame = pd.DataFrame(
        [{"open": 103.0, "low": 99.5, "high": 104.0, "close": 102.0}],
        index=[stamp],
    )

    status, result, _ = simulate_with_exit_time(row, frame, time(15, 15))
    assert status == "SL"
    assert result == -3.0


def test_tracker_charges_adverse_short_gap_through_breakeven_after_tp1():
    row = _row("2026-12-01 09:15")
    row.update({"side": "SHORT", "sl": 101.0, "tp1": 99.0, "tp2": 98.0})
    index = pd.DatetimeIndex([
        pd.Timestamp("2026-12-01 09:20", tz=IST),
        pd.Timestamp("2026-12-01 09:25", tz=IST),
    ])
    frame = pd.DataFrame([
        {"open": 100.0, "low": 98.8, "high": 99.8, "close": 99.2},
        {"open": 102.0, "low": 99.5, "high": 103.0, "close": 102.0},
    ], index=index)

    status, result, _ = simulate_with_exit_time(row, frame, time(15, 15))
    assert status == "TP1_BE"
    assert result == -0.5


def test_same_bar_tp1_and_breakeven_collision_uses_entry_not_pre_tp1_open():
    row = _row("2026-12-01 09:15")
    stamp = pd.Timestamp("2026-12-01 09:20", tz=IST)
    frame = pd.DataFrame(
        [{"open": 99.5, "low": 99.4, "high": 101.2, "close": 100.2}],
        index=[stamp],
    )

    status, result, _ = simulate_with_exit_time(row, frame, time(15, 15))
    assert status == "TP1_BE"
    assert result == 0.5



def test_tracker_ignores_candles_closing_after_session_cutoff():
    row = _row("2026-12-01 15:05")
    index = pd.DatetimeIndex([
        pd.Timestamp("2026-12-01 15:10", tz=IST),
        pd.Timestamp("2026-12-01 15:15", tz=IST),
    ])
    frame = pd.DataFrame([
        {"open": 100.0, "low": 99.5, "high": 100.5, "close": 100.2},
        {"open": 100.0, "low": 98.0, "high": 103.0, "close": 101.0},
    ], index=index)

    status, result, exit_at = simulate_with_exit_time(row, frame, time(15, 15))

    assert status == "EOD"
    assert abs(result - 0.2) < 1e-9
    assert exit_at == pd.Timestamp("2026-12-01 15:15", tz=IST).to_pydatetime()


def test_target_time_metrics_ignore_candles_closing_after_session_cutoff():
    row = _row("2026-12-01 15:00")
    index = pd.DatetimeIndex([
        pd.Timestamp("2026-12-01 15:05", tz=IST),
        pd.Timestamp("2026-12-01 15:15", tz=IST),
    ])
    frame = pd.DataFrame([
        {"low": 99.5, "high": 100.5, "close": 100.0},
        {"low": 98.0, "high": 103.0, "close": 101.0},
    ], index=index)

    assert measure_target_times(row, frame, time(15, 15)) == (None, None)


def test_excursion_metrics_ignore_candles_closing_after_session_cutoff():
    row = _row("2026-12-01 15:00")
    index = pd.DatetimeIndex([
        pd.Timestamp("2026-12-01 15:05", tz=IST),
        pd.Timestamp("2026-12-01 15:15", tz=IST),
    ])
    frame = pd.DataFrame([
        {"low": 99.5, "high": 100.5, "close": 100.0},
        {"low": 98.0, "high": 103.0, "close": 101.0},
    ], index=index)

    mfe, mae, bars, last_bar = measure_excursions(row, frame, time(15, 15))

    assert mfe == 0.5
    assert mae == 0.5
    assert bars == 1
    assert last_bar == pd.Timestamp("2026-12-01 15:05", tz=IST).to_pydatetime()
