import pandas as pd

from app.engine import aggregate_minute_bars_to_5m


def test_aggregate_minute_bars_uses_only_expected_completed_window():
    expected = pd.Timestamp("2026-12-09T12:30:00+05:30")
    frame = pd.DataFrame(
        [
            [10, 12, 9, 11, 100],
            [11, 13, 10, 12, 150],
            [12, 14, 11, 13, 200],
            [13, 15, 12, 14, 250],
            [14, 16, 13, 15, 300],
            [99, 100, 98, 99, 999],
        ],
        index=pd.to_datetime([
            "2026-12-09T12:30:00+05:30",
            "2026-12-09T12:31:00+05:30",
            "2026-12-09T12:32:00+05:30",
            "2026-12-09T12:33:00+05:30",
            "2026-12-09T12:34:00+05:30",
            "2026-12-09T12:35:00+05:30",
        ]),
        columns=["open", "high", "low", "close", "volume"],
    )
    result = aggregate_minute_bars_to_5m(frame, expected)
    assert len(result) == 1
    assert result.index[0] == expected
    assert result.iloc[0].to_dict() == {
        "open": 10.0, "high": 16.0, "low": 9.0, "close": 15.0, "volume": 1000.0,
    }


def test_aggregate_minute_bars_does_not_fill_missing_or_future_window():
    expected = pd.Timestamp("2026-12-09T12:30:00+05:30")
    frame = pd.DataFrame(
        [[10, 11, 9, 10, 5]],
        index=pd.to_datetime(["2026-12-09T12:35:00+05:30"]),
        columns=["open", "high", "low", "close", "volume"],
    )
    assert aggregate_minute_bars_to_5m(frame, expected).empty


def test_aggregate_minute_bars_accepts_sparse_real_trade_minutes_without_synthetic_rows():
    expected = pd.Timestamp("2026-12-09T12:30:00+05:30")
    frame = pd.DataFrame(
        [[10, 12, 9, 11, 7], [11, 13, 10, 12, 8]],
        index=pd.to_datetime([
            "2026-12-09T12:30:00+05:30",
            "2026-12-09T12:34:00+05:30",
        ]),
        columns=["open", "high", "low", "close", "volume"],
    )
    result = aggregate_minute_bars_to_5m(frame, expected)
    assert len(result) == 1
    assert result.iloc[0]["volume"] == 15
