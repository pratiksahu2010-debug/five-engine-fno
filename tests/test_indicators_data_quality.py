import numpy as np
import pandas as pd

from app.indicators import add_indicators, candle_index_error, compute_features
from app.config import IST


def _frame(index):
    close = 100.0 + np.linspace(0.0, 2.0, len(index))
    return pd.DataFrame({
        "open": close - 0.1,
        "high": close + 0.5,
        "low": close - 0.5,
        "close": close,
        "volume": np.full(len(index), 1000.0),
    }, index=index)


def test_regular_completed_five_minute_sequence_is_accepted():
    index = pd.date_range("2026-12-01 09:15", periods=45, freq="5min", tz=IST)
    frame = add_indicators(_frame(index))
    assert candle_index_error(index, 5) is None
    assert compute_features(frame, 5) is not None


def test_missing_intraday_candle_is_rejected():
    index = pd.date_range("2026-12-01 09:15", periods=46, freq="5min", tz=IST).delete(20)
    frame = add_indicators(_frame(index))
    assert candle_index_error(index, 5) == "candle_gap"
    assert compute_features(frame, 5) is None


def test_overnight_gap_between_sessions_is_allowed():
    first = pd.date_range("2026-12-01 09:15", periods=23, freq="5min", tz=IST)
    second = pd.date_range("2026-12-02 09:15", periods=22, freq="5min", tz=IST)
    index = first.append(second)
    frame = add_indicators(_frame(index))
    assert candle_index_error(index, 5) is None
    assert compute_features(frame, 5) is not None


def test_naive_candle_timestamps_are_rejected():
    index = pd.date_range("2026-12-01 09:15", periods=45, freq="5min")
    frame = add_indicators(_frame(index))
    assert candle_index_error(index, 5) == "naive_timestamps"
    assert compute_features(frame, 5) is None


def test_misaligned_candle_timestamps_are_rejected():
    index = pd.date_range("2026-12-01 09:15", periods=45, freq="5min", tz=IST)
    index = index.delete(20).insert(20, pd.Timestamp("2026-12-01 10:51", tz=IST))
    assert candle_index_error(index, 5) == "misaligned_candle_timestamps"
