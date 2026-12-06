import time
from datetime import datetime, timezone

from app import MarketDataFeedV3_pb2 as pb
from app.market_stream import UpstoxMarketStream


class Client:
    pass


def _packet(trade_ts_ms, bid, ask):
    response = pb.FeedResponse()
    feed = response.feeds["NSE_FO|TEST"]
    market = feed.fullFeed.marketFF
    market.ltpc.ltp = 100.0
    market.ltpc.ltt = trade_ts_ms
    level = market.marketLevel.bidAskQuote.add()
    level.bidP = bid
    level.askP = ask
    level.bidQ = 20
    level.askQ = 25
    market.vtt = 1000
    market.oi = 5000
    market.iv = 17.5
    market.optionGreeks.delta = 0.52
    market.optionGreeks.gamma = 0.01
    market.optionGreeks.theta = -3.2
    market.optionGreeks.vega = 6.4
    return response.SerializeToString()


def test_changed_order_book_is_kept_when_last_trade_timestamp_is_same():
    stream = UpstoxMarketStream(Client())
    trade_ts_ms = int(datetime.now(timezone.utc).timestamp() * 1000) - 1000

    stream._consume(_packet(trade_ts_ms, 99.9, 100.1))
    first = stream.quote("NSE_FO|TEST")
    time.sleep(0.01)
    stream._consume(_packet(trade_ts_ms, 99.95, 100.05))
    second = stream.quote("NSE_FO|TEST")

    assert first["exchange_ts_ms"] == second["exchange_ts_ms"] == trade_ts_ms
    assert first["bid"] == 99.9
    assert second["bid"] == 99.95
    assert second["ask"] == 100.05
    assert second["received_at_ms"] > first["received_at_ms"]
    assert second["implied_volatility"] == 17.5
    assert second["delta"] == 0.52
    assert second["theta"] == -3.2


def test_identical_repeated_book_does_not_fake_a_new_update():
    stream = UpstoxMarketStream(Client())
    trade_ts_ms = int(datetime.now(timezone.utc).timestamp() * 1000) - 1000
    packet = _packet(trade_ts_ms, 99.9, 100.1)
    stream._consume(packet)
    first = stream.quote("NSE_FO|TEST")
    time.sleep(0.01)
    stream._consume(packet)
    second = stream.quote("NSE_FO|TEST")

    assert second["received_at_ms"] == first["received_at_ms"]


def test_newer_trade_timestamp_is_retained_when_book_prices_are_unchanged():
    stream = UpstoxMarketStream(Client())
    trade_ts_ms = int(datetime.now(timezone.utc).timestamp() * 1000) - 1000
    stream._consume(_packet(trade_ts_ms, 99.9, 100.1))
    first = stream.quote("NSE_FO|TEST")
    time.sleep(0.01)
    stream._consume(_packet(trade_ts_ms + 1000, 99.9, 100.1))
    second = stream.quote("NSE_FO|TEST")

    assert second["exchange_ts_ms"] == trade_ts_ms + 1000
    assert second["received_at_ms"] > first["received_at_ms"]
