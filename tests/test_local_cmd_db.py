"""local: large neighbourhoods must not exceed the database's bind limit."""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from tradedangerous.commands import local_cmd

from .helpers import isolated_trade_env, strip_ansi  # noqa: F401

PROG = "trade"
# Far below the fixture's station count around Sol, so any query that binds
# one parameter per station or system would fail without chunking.
TINY_VARIABLE_LIMIT = 20


@pytest.fixture()
def tiny_sqlite_variable_limit():
    def lower_limit(dbapi_connection, _record):
        if isinstance(dbapi_connection, sqlite3.Connection):
            dbapi_connection.setlimit(
                sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, TINY_VARIABLE_LIMIT,
            )

    event.listen(Engine, "connect", lower_limit)
    try:
        yield
    finally:
        event.remove(Engine, "connect", lower_limit)


def test_local_with_station_detail_survives_low_bind_limit(
    isolated_trade_env,  # noqa: F811
    tiny_sqlite_variable_limit,  # noqa: ARG001
    monkeypatch,
    capsys,
):
    # Keep each IN-list chunk under the lowered limit (production uses 900
    # against SQLite's 32766 / MariaDB's 65535).
    monkeypatch.setattr(local_cmd, "IN_CLAUSE_CHUNK", 5)
    trade = isolated_trade_env["trade"]

    trade([PROG, "local", "Sol", "--ly", "30", "--detail", "--detail"])
    output = strip_ansi(capsys.readouterr().out)

    assert "Sol" in output
    assert "Abraham Lincoln" in output
