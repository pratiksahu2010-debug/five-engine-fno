import pandas as pd

from app.engine import aggregate_minute_bars_to_5m


def test_aggregate_minute_bars_builds_session_5m_history_and_excludes_forming_bucket():
    expected = pd.Timestamp("2026-12-09T12:30:00+05:30")
    stamps = pd.date_range("2026-12-09T12:25:00+05:30", periods=11, freq="min")
    frame = pd.DataFrame(
        [[10+i, 12+i, 9+i, 11+i, 100+i] for i in range(11)],
        index=stamps,
        columns=["open", "high", "low", "close", "volume"],
    )
    result = aggregate_minute_bars_to_5m(frame, expected)
    assert list(result.index) == [
        pd.Timestamp("2026-12-09T12:25:00+05:30"), expected,
    ]
    assert result.iloc[0].to_dict() == {
        "open": 10.0, "high": 16.0, "low": 9.0, "close": 15.0, "volume": 510.0,
    }
    assert result.iloc[1].to_dict() == {
        "open": 15.0, "high": 21.0, "low": 14.0, "close": 20.0, "volume": 535.0,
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
