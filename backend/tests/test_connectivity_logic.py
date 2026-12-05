"""Decision logic of the connection checks, using simulated server responses.

These run without PostgreSQL or Memurai. The real connections are covered by
tests/integration (scripts\\test.ps1 -Integration).
"""

from __future__ import annotations

import sys
import types

import pytest

from app.core.config import Settings
from app.core.connectivity import check_database, check_redis


def settings() -> Settings:
    return Settings(_env_file=None, db_password="x")


# ---------- simulated psycopg ----------
class FakeCursor:
    def __init__(self, answers):
        self._answers = iter(answers)
        self._current = None

    def execute(self, sql, params=None):
        self._current = next(self._answers)

    def fetchone(self):
        return self._current

    def fetchall(self):
        return self._current

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, answers):
        self._answers = answers

    def cursor(self):
        return FakeCursor(self._answers)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def install_fake_psycopg(monkeypatch, answers=None, error=None):
    module = types.ModuleType("psycopg")

    def connect(**kwargs):
        if error:
            raise error
        return FakeConnection(answers)

    module.connect = connect
    monkeypatch.setitem(sys.modules, "psycopg", module)


def db_answers(tables=44, extensions=None, search_path="lq, public"):
    if extensions is None:
        extensions = [("vector", "0.8.0"), ("citext", "1.6"), ("pg_trgm", "1.6")]
    return [
        ("lq_app", "lead_qualification", "16.4"),  # user, db, version
        (tables,),  # table count
        extensions,  # extensions
        (search_path,),  # search_path
    ]


def test_database_all_good(monkeypatch):
    install_fake_psycopg(monkeypatch, db_answers())
    result = check_database(settings())
    assert result.ok
    assert "44 tables" in result.detail
    assert result.warnings == []


def test_database_wrong_table_count_fails(monkeypatch):
    install_fake_psycopg(monkeypatch, db_answers(tables=10))
    result = check_database(settings())
    assert not result.ok
    assert any("expected 44 tables" in w for w in result.warnings)


@pytest.mark.parametrize("tables", [42, 43])  # Part 4 migrations not fully applied
def test_database_missing_migration_gives_upgrade_hint(monkeypatch, tables):
    install_fake_psycopg(monkeypatch, db_answers(tables=tables))
    result = check_database(settings())
    assert not result.ok
    assert any("migrate.ps1 upgrade" in w for w in result.warnings)


def test_database_old_pgvector_fails(monkeypatch):
    exts = [("vector", "0.4.4"), ("citext", "1.6"), ("pg_trgm", "1.6")]
    install_fake_psycopg(monkeypatch, db_answers(extensions=exts))
    result = check_database(settings())
    assert not result.ok
    assert any("too old" in w for w in result.warnings)


def test_database_missing_extension_fails(monkeypatch):
    install_fake_psycopg(monkeypatch, db_answers(extensions=[("citext", "1.6")]))
    result = check_database(settings())
    assert not result.ok
    assert any("vector" in w and "pg_trgm" in w for w in result.warnings)


def test_database_search_path_warning_only(monkeypatch):
    install_fake_psycopg(monkeypatch, db_answers(search_path='"$user", public'))
    result = check_database(settings())
    assert result.ok  # still usable, just a warning
    assert any("search_path" in w for w in result.warnings)


def test_database_connection_error_is_reported(monkeypatch):
    install_fake_psycopg(monkeypatch, error=RuntimeError("password authentication failed"))
    result = check_database(settings())
    assert not result.ok
    assert "password authentication failed" in result.detail


# ---------- simulated redis ----------
class FakeRedis:
    store: dict = {}
    fail = False

    @classmethod
    def from_url(cls, url, **kwargs):
        if cls.fail:
            raise ConnectionError("Connection refused")
        return cls()

    def ping(self):
        return True

    def info(self, section):
        return {"redis_version": "7.2.6", "executable": "C:\\Program Files\\Memurai\\memurai.exe"}

    def set(self, key, value, ex=None):
        self.store[key] = value

    def get(self, key):
        return self.store.get(key)

    def delete(self, key):
        self.store.pop(key, None)


@pytest.fixture
def fake_redis(monkeypatch):
    module = types.ModuleType("redis")
    FakeRedis.fail = False
    module.Redis = FakeRedis
    monkeypatch.setitem(sys.modules, "redis", module)
    return FakeRedis


def test_redis_ok_detects_memurai(fake_redis):
    result = check_redis(settings())
    assert result.ok
    assert result.detail.startswith("Memurai")
    assert "7.2.6" in result.detail


def test_redis_down_gives_helpful_message(fake_redis):
    fake_redis.fail = True
    result = check_redis(settings())
    assert not result.ok
    assert "Memurai service running" in result.detail
