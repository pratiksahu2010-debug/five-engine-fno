from datetime import timedelta

import pandas as pd

from app.common import Ctx, SymbolInfo
from app.indicators import Features
import app.signal_engines.morning_v1 as morning


def test_morning_v1_uses_fresh_breakout_and_completed_15m_bias(monkeypatch):
    idx = pd.date_range("2026-11-03 07:55", periods=22, freq="5min", tz="Asia/Kolkata")
    highs = [102.0] * 22
    lows = [98.0] * 22
    closes = [99.0] * 22
    opens = [99.0] * 22
    highs[-1], lows[-1], opens[-1], closes[-1] = 102.6, 100.8, 101.0, 102.5
    df = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes,
                       "volume": [1000.0] * 22}, index=idx)

    def prepared(frame):
        out = frame.copy()
        out["rvol20"] = 1.8
        out["bias15"] = 1
        return out

    monkeypatch.setattr(morning, "add_morning_breakout_features", prepared)
    ts = idx[-1]
    f = Features(ts, ts + timedelta(minutes=5), opens[-1], highs[-1], lows[-1], closes[-1],
                 1000.0, 102.0, 100.0, 0.2, 100.0, 60.0, 55.0, 30.0, 28.0, 32.0,
                 30.0, 10.0, 1.0, 0.98, 1.6, 1, 0, 0.83, 0.94, 1.8)
    info = SymbolInfo("RELIANCE", "NSE_EQ|RELIANCE", "MORNING_V1", tick=0.05)
    sig, reason = morning.evaluate(info, df, f, Ctx())
    assert reason is None
    assert sig.module == "MORNING_V1"
    assert sig.side == "LONG"
    assert sig.indicator_snapshot["native_stop_research_atr"] == 2.5


def test_morning_v1_rejects_outside_time_window(monkeypatch):
    idx = pd.date_range("2026-11-03 11:05", periods=22, freq="5min", tz="Asia/Kolkata")
    df = pd.DataFrame({"open": 1.0, "high": 1.1, "low": 0.9, "close": 1.0,
                       "volume": 1000.0}, index=idx)
    monkeypatch.setattr(morning, "add_morning_breakout_features", lambda frame: frame)
    ts = idx[-1]
    f = Features(ts, ts + timedelta(minutes=5), 1, 1.1, 0.9, 1, 1000, 1, 0.9, 0.1,
                 0.95, 60, 55, 30, 28, 32, 30, 10, 0.1, 10, 1.8, 1, 0, 0.5, 0.9, 2)
    sig, reason = morning.evaluate(SymbolInfo("X", "K", "MORNING_V1"), df, f, Ctx())
    assert sig is None and reason == "time_window"
