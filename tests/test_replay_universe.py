import pandas as pd
import pytest

from scripts.replay_universe import (
    chronological_sessions, filter_weekend_sessions, _summaries,
)


def test_chronological_sessions_are_disjoint_and_ordered():
    sessions = [f"2026-09-{day:02d}" for day in range(1, 31)]
    result = chronological_sessions(sessions)
    assert len(result["train"]) == 18
    assert len(result["validation"]) == 6
    assert len(result["unseen"]) == 6
    assert result["train"][-1] < result["validation"][0]
    assert result["validation"][-1] < result["unseen"][0]


def test_chronological_sessions_reject_small_or_invalid_splits():
    with pytest.raises(ValueError):
        chronological_sessions(["2026-01-01"] * 9)
    with pytest.raises(ValueError):
        chronological_sessions([f"2026-01-{day:02d}" for day in range(1, 16)],
                               0.8, 0.3)


def test_cost_sensitivity_reduces_each_trade_by_assumed_r_cost():
    trades = [
        {"engine": "A", "side": "LONG", "symbol": "X",
         "signal_bar_ts": "2026-12-01T09:15:00+05:30", "gross_r": 1.5},
        {"engine": "A", "side": "SHORT", "symbol": "Y",
         "signal_bar_ts": "2026-12-01T09:20:00+05:30", "gross_r": -1.0},
    ]
    report = _summaries(trades, 0.05)["A"]
    gross = report["gross_underlying_r"]["by_side"]
    net = report["after_assumed_cost_underlying_r"]["by_side"]
    assert gross["LONG"]["net_r"] == 1.5
    assert net["LONG"]["net_r"] == 1.45
    assert gross["SHORT"]["net_r"] == -1.0
    assert net["SHORT"]["net_r"] == -1.05



def test_weekend_bars_are_excluded_before_session_splitting_by_default():
    index = pd.DatetimeIndex([
        "2026-11-06 09:15:00+05:30",  # Friday
        "2026-11-07 09:15:00+05:30",  # Saturday
        "2026-11-08 09:15:00+05:30",  # Sunday special-session anomaly
        "2026-11-09 09:15:00+05:30",  # Monday
    ])
    frame = pd.DataFrame({"close": [100.0, 101.0, 102.0, 103.0]}, index=index)

    clean, excluded = filter_weekend_sessions(frame)

    assert excluded == 2
    assert list(clean["close"]) == [100.0, 103.0]
    assert all(stamp.day_of_week < 5 for stamp in clean.index)


def test_weekend_special_sessions_require_explicit_opt_in():
    index = pd.DatetimeIndex([
        "2026-11-08 09:15:00+05:30",
        "2026-11-09 09:15:00+05:30",
    ])
    frame = pd.DataFrame({"close": [100.0, 101.0]}, index=index)

    included, excluded = filter_weekend_sessions(frame, include_weekend_sessions=True)

    assert excluded == 0
    assert len(included) == 2


def test_weekend_filter_rejects_naive_timestamps():
    frame = pd.DataFrame(
        {"close": [100.0]},
        index=pd.DatetimeIndex(["2026-11-08 09:15:00"]),
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        filter_weekend_sessions(frame)
