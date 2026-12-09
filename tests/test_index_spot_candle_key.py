from datetime import datetime, timezone, timedelta

from app.universe import resolve_nse

IST = timezone(timedelta(hours=5, minutes=30))


def _future_row(symbol="NIFTYFPI", key="NSE_FO|58876"):
    expiry = datetime(2027, 1, 26, 15, 30, tzinfo=IST).timestamp() * 1000
    return {
        "segment": "NSE_FO",
        "underlying_symbol": symbol,
        "underlying_type": "INDEX",
        "instrument_type": "FUT",
        "instrument_key": key,
        "trading_symbol": f"{symbol} FUT 26 JAN 27",
        "expiry": expiry,
        "lot_size": 65,
        "tick_size": 0.05,
    }


def test_index_uses_cash_index_key_for_candles_but_keeps_future_contract_metadata():
    rows = [
        _future_row(),
        {
            "segment": "NSE_INDEX",
            "name": "Nifty FPI 150",
            "trading_symbol": "Nifty FPI 150",
            "instrument_key": "NSE_INDEX|Nifty FPI 150",
        },
    ]

    universe = resolve_nse(
        rows, datetime(2026, 12, 9, 10, 0, tzinfo=IST),
        [], [], index_allowlist=["NIFTYFPI"], require_options=False,
    )

    assert len(universe.normal) == 1
    item = universe.normal[0]
    assert item.symbol == "NIFTYFPI"
    assert item.key == "NSE_INDEX|Nifty FPI 150"
    assert item.is_index is True
    assert item.lot == 65
    assert item.expiry == "26JAN27"


def test_index_retains_futures_candle_key_when_cash_index_master_row_missing():
    universe = resolve_nse(
        [_future_row()],
        datetime(2026, 12, 9, 10, 0, tzinfo=IST),
        [], [], index_allowlist=["NIFTYFPI"], require_options=False,
    )

    assert len(universe.normal) == 1
    assert universe.normal[0].key == "NSE_FO|58876"
