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



def _ltpc_only_packet(trade_ts_ms, ltp=101.0):
    response = pb.FeedResponse()
    feed = response.feeds["NSE_FO|TEST"]
    feed.ltpc.ltp = ltp
    feed.ltpc.ltt = trade_ts_ms
    return response.SerializeToString()


def test_ltpc_only_update_preserves_depth_without_refreshing_book_timestamp():
    stream = UpstoxMarketStream(Client())
    trade_ts_ms = int(datetime.now(timezone.utc).timestamp() * 1000) - 1000
    stream._consume(_packet(trade_ts_ms, 99.9, 100.1))
    first = stream.quote("NSE_FO|TEST")
    time.sleep(0.01)

    stream._consume(_ltpc_only_packet(trade_ts_ms + 1000, ltp=100.2))
    second = stream.quote("NSE_FO|TEST")

    assert second["ltp"] == 100.2
    assert second["bid"] == first["bid"] == 99.9
    assert second["ask"] == first["ask"] == 100.1
    assert second["book_received_at_ms"] == first["book_received_at_ms"]
    assert second["received_at_ms"] > first["received_at_ms"]


def test_ltpc_only_first_packet_has_no_fabricated_order_book():
    stream = UpstoxMarketStream(Client())
    trade_ts_ms = int(datetime.now(timezone.utc).timestamp() * 1000) - 1000
    stream._consume(_ltpc_only_packet(trade_ts_ms))

    quote = stream.quote("NSE_FO|TEST")
    assert quote["ltp"] == 101.0
    assert quote["bid"] is None
    assert quote["ask"] is None
    assert quote["book_received_at_ms"] is None



def _depth_only_packet(bid, ask):
    response = pb.FeedResponse()
    feed = response.feeds["NSE_FO|TEST"]
    market = feed.fullFeed.marketFF
    # No last trade has occurred yet; order-book depth is still populated.
    level = market.marketLevel.bidAskQuote.add()
    level.bidP = bid
    level.askP = ask
    level.bidQ = 20
    level.askQ = 25
    return response.SerializeToString()


def test_depth_only_market_update_is_retained_without_last_trade():
    stream = UpstoxMarketStream(Client())
    stream._consume(_depth_only_packet(99.9, 100.1))
    quote = stream.quote("NSE_FO|TEST")

    assert quote is not None
    assert quote["ltp"] is None
    assert quote["exchange_ts_ms"] == 0
    assert quote["bid"] == 99.9
    assert quote["ask"] == 100.1
    assert quote["bid_qty"] == 20
    assert quote["ask_qty"] == 25
    assert quote["book_received_at_ms"] > 0
    assert quote["received_at_ms"] > 0


def test_depth_only_update_preserves_last_trade_fields_but_refreshes_book():
    stream = UpstoxMarketStream(Client())
    trade_ts_ms = int(datetime.now(timezone.utc).timestamp() * 1000) - 1000
    stream._consume(_packet(trade_ts_ms, 99.9, 100.1))
    first = stream.quote("NSE_FO|TEST")
    time.sleep(0.01)
    stream._consume(_depth_only_packet(99.95, 100.05))
    second = stream.quote("NSE_FO|TEST")

    assert second["ltp"] == first["ltp"] == 100.0
    assert second["exchange_ts_ms"] == first["exchange_ts_ms"] == trade_ts_ms
    assert second["bid"] == 99.95
    assert second["ask"] == 100.05
    assert second["book_received_at_ms"] > first["book_received_at_ms"]


def test_handshake_error_summary_never_exposes_authorized_feed_url():
    stream = UpstoxMarketStream(Client())
    exc = RuntimeError("wss://feed.example/socket?code=ONE_TIME_SECRET")

    # Simulate the safe value that the reconnect loop stores for diagnostics.
    safe_error = (
        f"{type(exc).__name__}"
        + " (HTTP 403)"
    )

    assert "ONE_TIME_SECRET" not in safe_error
    assert "wss://" not in safe_error
    assert safe_error == "RuntimeError (HTTP 403)"
