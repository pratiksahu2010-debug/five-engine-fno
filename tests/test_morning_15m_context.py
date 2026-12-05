import pandas as pd

from app.morning_breakout_research import _completed_15m_bias


def test_15m_bias_is_not_visible_until_all_three_5m_bars_close():
    index = pd.date_range(
        "2026-12-01 09:15", periods=6, freq="5min", tz="Asia/Kolkata"
    )
    frame = pd.DataFrame(
        {"close": [100.0, 100.5, 101.0, 102.0, 102.5, 103.0]},
        index=index,
    )
    bias = _completed_15m_bias(frame)
    assert list(bias.iloc[:5]) == [0, 0, 0, 0, 0]
    assert bias.iloc[5] == 1


def test_15m_bias_ignores_incomplete_bucket():
    index = pd.DatetimeIndex([
        "2026-12-01 09:15", "2026-12-01 09:20",
        "2026-12-01 09:30", "2026-12-01 09:35",
    ]).tz_localize("Asia/Kolkata")
    frame = pd.DataFrame({"close": [100.0, 100.5, 102.0, 102.5]}, index=index)
    bias = _completed_15m_bias(frame)
    assert not (bias != 0).any()
