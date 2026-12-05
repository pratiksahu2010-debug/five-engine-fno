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


def test_live_morning_features_reuse_existing_indicator_columns(monkeypatch):
    import app.morning_breakout_research as research

    index = pd.date_range(
        "2026-12-01 09:15", periods=45, freq="5min", tz="Asia/Kolkata"
    )
    frame = pd.DataFrame({
        "open": [100.0] * 45, "high": [101.0] * 45,
        "low": [99.0] * 45, "close": [100.0] * 45,
        "volume": [1000.0] * 45, "ema9": [100.0] * 45,
        "ema21": [99.9] * 45, "vwap": [99.8] * 45,
        "rsi": [55.0] * 45, "adx": [30.0] * 45,
        "pdi": [25.0] * 45, "mdi": [15.0] * 45,
        "atr": [0.5] * 45,
    }, index=index)

    def fail_if_recomputed(_frame):
        raise AssertionError("shared indicators should not be recalculated")

    monkeypatch.setattr(research, "add_indicators", fail_if_recomputed)
    enriched = research.add_morning_breakout_features(frame)
    assert enriched["ema9"].equals(frame["ema9"])
    assert "rvol20" in enriched and "bias15" in enriched


def test_replay_morning_features_return_precomputed_frame_without_copy(monkeypatch):
    import app.morning_breakout_research as research

    index = pd.date_range(
        "2026-12-01 09:15", periods=3, freq="5min", tz="Asia/Kolkata"
    )
    frame = pd.DataFrame({
        "open": [100.0] * 3, "high": [101.0] * 3,
        "low": [99.0] * 3, "close": [100.0] * 3,
        "volume": [1000.0] * 3, "ema9": [100.0] * 3,
        "ema21": [99.9] * 3, "vwap": [99.8] * 3,
        "rsi": [55.0] * 3, "adx": [30.0] * 3,
        "pdi": [25.0] * 3, "mdi": [15.0] * 3,
        "atr": [0.5] * 3, "rvol20": [1.6] * 3,
        "bias15": [1] * 3,
    }, index=index)
    monkeypatch.setattr(
        research, "add_indicators",
        lambda _frame: (_ for _ in ()).throw(AssertionError("must reuse frame")),
    )
    assert research.add_morning_breakout_features(frame) is frame
