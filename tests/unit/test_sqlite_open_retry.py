"""Opening the settings store survives a passing SQLite error."""

import sqlite3

import pytest

from artemis.config import sqlite_store


def flaky(monkeypatch, failures):
    real, calls = sqlite_store.SettingsStore._open, []

    def opening(self):
        calls.append(1)
        if len(calls) <= failures:
            raise sqlite3.OperationalError("disk I/O error")
        return real(self)

    monkeypatch.setattr(sqlite_store.SettingsStore, "_open", opening)
    monkeypatch.setattr(sqlite_store, "OPEN_RETRY_SECONDS", 0)
    return calls


def test_a_passing_error_is_retried(tmp_path, monkeypatch):
    calls = flaky(monkeypatch, failures=2)
    with sqlite_store.SettingsStore(tmp_path / "s.db").connection() as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)
    assert len(calls) == 3


def test_a_lasting_error_still_surfaces(tmp_path, monkeypatch):
    calls = flaky(monkeypatch, failures=99)
    store = sqlite_store.SettingsStore(tmp_path / "s.db")
    with pytest.raises(sqlite3.OperationalError):
        with store.connection():
            pass
    assert len(calls) == sqlite_store.OPEN_ATTEMPTS


def test_an_error_inside_the_block_is_not_retried(tmp_path, monkeypatch):
    calls = flaky(monkeypatch, failures=0)
    store = sqlite_store.SettingsStore(tmp_path / "s.db")
    with pytest.raises(sqlite3.OperationalError):
        with store.connection() as conn:
            conn.execute("SELECT * FROM missing_table")
    assert len(calls) == 1
