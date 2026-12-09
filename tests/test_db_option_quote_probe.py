import pytest

from app.db import PostgresStore


class _Cursor:
    def __init__(self, fail_readback=False):
        self.calls = 0
        self.fail_readback = fail_readback
        self.one = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, params=None):
        self.calls += 1
        statement = sql if isinstance(sql, str) else ""
        if "information_schema.columns" in statement:
            names = [
                "module", "symbol", "side", "bar_ts", "trade_day", "entry",
                "sl", "tp1", "tp2", "score", "trig", "details", "cost_r",
                "option_tracking", "actual_option_costs",
            ]
            self.rows = [(name, "YES", None, "NO", "NEVER") for name in names]
        elif self.calls == 5:
            self.one = (321,)
        elif self.calls == 6:
            self.one = (321,)
        elif "SELECT count(*), count(DISTINCT quote_received_at)" in statement:
            self.one = (2, 2)
        elif "SELECT signal_id,instrument_key,quote_timestamp" in statement:
            if self.fail_readback:
                self.one = None
            else:
                stamp = params[2]
                self.one = (321, params[1], stamp, stamp, stamp, stamp,
                            1.0, 1.01, 1.005, 10, 10, 100, 1000)

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.one


class _Connection:
    closed = 0

    def __init__(self, cursor):
        self._cursor = cursor
        self.rollback_count = 0

    def cursor(self):
        return self._cursor

    def rollback(self):
        self.rollback_count += 1


class _Pool:
    def __init__(self, connection):
        self.connection = connection
        self.returned = []

    def getconn(self):
        return self.connection

    def putconn(self, conn, close=False):
        self.returned.append((conn, close))


def _store(fail_readback=False):
    cursor = _Cursor(fail_readback=fail_readback)
    connection = _Connection(cursor)
    store = object.__new__(PostgresStore)
    store.pool = _Pool(connection)
    store.option_quote_storage_verified = False
    return store, connection


def test_option_quote_storage_probe_inserts_reads_back_and_rolls_back():
    store, connection = _store()

    result = store.verify_option_quote_storage()

    assert result == {
        "verified": True, "inserted": True, "read_back": True, "rolled_back": True,
    }
    assert store.option_quote_storage_verified is True
    assert connection.rollback_count == 1


def test_option_quote_storage_probe_fails_closed_when_readback_missing():
    store, connection = _store(fail_readback=True)

    with pytest.raises(RuntimeError, match="read-back returned no row"):
        store.verify_option_quote_storage()

    assert store.option_quote_storage_verified is False
    assert connection.rollback_count == 1
