import logging
import threading

import pandas as pd

from app.upstox import UpstoxClient


def _client_with_payload(payload, meta):
    client = UpstoxClient(token="test-token")
    def fake_get(*_args, **_kwargs):
        client._local.last_response_meta = meta
        return payload
    client._get = fake_get
    return client


def test_intraday_empty_response_logs_upstream_status_and_error_code(caplog):
    client = _client_with_payload(
        {"status": "error", "data": {"candles": []},
         "errors": [{"errorCode": "UDAPI100011", "message": "Invalid Instrument key"}]},
        {"http_status": 200, "api_status": "error",
         "error_codes": ["UDAPI100011"], "error_messages": ["Invalid Instrument key"]},
    )
    with caplog.at_level(logging.WARNING, logger="upstox"):
        result = client.intraday("NSE_FO|58876", interval=5)
    assert result.empty
    assert "endpoint=intraday" in caplog.text
    assert "instrument_key=NSE_FO|58876" in caplog.text
    assert "http_status=200" in caplog.text
    assert "api_status=error" in caplog.text
    assert "UDAPI100011" in caplog.text


def test_historical_niftyfpi_response_logs_candle_range(caplog):
    candles = [
        ["2026-12-09T09:15:00+05:30", 100, 101, 99, 100.5, 10, 1],
        ["2026-12-09T09:20:00+05:30", 100.5, 102, 100, 101.5, 12, 2],
    ]
    client = _client_with_payload(
        {"status": "success", "data": {"candles": candles}},
        {"http_status": 200, "api_status": "success",
         "error_codes": [], "error_messages": []},
    )
    with caplog.at_level(logging.INFO, logger="upstox"):
        result = client.historical(
            "NSE_FO|58876", from_date=pd.Timestamp("2026-12-08").date(),
            to_date=pd.Timestamp("2026-12-09").date(), interval=5,
        )
    assert len(result) == 2
    assert "endpoint=historical" in caplog.text
    assert "candle_count=2" in caplog.text
    assert "2026-12-09 09:15:00+05:30" in caplog.text
    assert "2026-12-09 09:20:00+05:30" in caplog.text


def test_nonempty_other_symbol_does_not_emit_niftyfpi_info_log(caplog):
    candles = [["2026-12-09T09:15:00+05:30", 100, 101, 99, 100.5, 10, 1]]
    client = _client_with_payload(
        {"status": "success", "data": {"candles": candles}},
        {"http_status": 200, "api_status": "success",
         "error_codes": [], "error_messages": []},
    )
    with caplog.at_level(logging.INFO, logger="upstox"):
        result = client.intraday("NSE_FO|12345", interval=5)
    assert len(result) == 1
    assert "Upstox candle response endpoint=intraday" not in caplog.text
