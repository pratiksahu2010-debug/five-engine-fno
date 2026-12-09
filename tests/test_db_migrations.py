import pytest

from app import db


REQUIRED_MIGRATIONS = set(range(1, 14))


def test_postgres_schema_verification_accepts_all_known_migrations():
    store = db.PostgresStore.__new__(db.PostgresStore)
    store._run = lambda _sql, params=None, fetch="none": [
        (version,) for version in sorted(REQUIRED_MIGRATIONS)
    ]
    assert store.verify_schema() is True


def test_postgres_schema_verification_fails_closed_when_migration_is_missing():
    store = db.PostgresStore.__new__(db.PostgresStore)
    store._run = lambda _sql, params=None, fetch="none": [
        (version,) for version in sorted(REQUIRED_MIGRATIONS - {11})
    ]
    with pytest.raises(RuntimeError, match=r"missing migration versions \[11\]"):
        store.verify_schema()


def test_postgres_schema_verification_fails_closed_when_ledger_is_missing():
    store = db.PostgresStore.__new__(db.PostgresStore)

    def unavailable(_sql, params=None, fetch="none"):
        raise RuntimeError("relation does not exist")

    store._run = unavailable
    with pytest.raises(RuntimeError, match="schema ledger is unavailable"):
        store.verify_schema()


def test_make_store_verifies_schema_without_migrating_by_default(monkeypatch):
    calls = []

    class FakePostgresStore:
        kind = "postgres"

        def __init__(self, _dsn):
            pass

        def verify_schema(self):
            calls.append("verify")

        def init(self):
            calls.append("migrate")

        def close(self):
            pass

    monkeypatch.setattr(db, "PostgresStore", FakePostgresStore)
    db.make_store("postgresql://test")
    assert calls == ["verify"]


def test_make_store_migrates_only_when_explicitly_enabled(monkeypatch):
    calls = []

    class FakePostgresStore:
        kind = "postgres"

        def __init__(self, _dsn):
            pass

        def verify_schema(self):
            calls.append("verify")

        def init(self):
            calls.append("migrate")

        def close(self):
            pass

    monkeypatch.setattr(db, "PostgresStore", FakePostgresStore)
    db.make_store("postgresql://test", auto_migrate=True)
    assert calls == ["migrate"]


def test_option_quote_migration_drops_legacy_exchange_timestamp_unique_constraint():
    migration = next(item for item in db.MIGRATIONS if item[0] == 13)
    sql = migration[2]
    assert "pg_get_constraintdef" in sql
    assert "UNIQUE (signal_id, instrument_key, quote_timestamp)" in sql
    assert "DROP CONSTRAINT" in sql
