"""Prohibited goods: storing them, importing them, and leaving them out."""

from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, text

from tradedangerous import TradeException, TradeORM
from tradedangerous.db import legality, lifecycle
from tradedangerous.db.legality import ItemNames, StationRules
from tradedangerous.db.orm_models import (
    Item, Station, StationItem, StationLegality, StationProhibited, System,
)
from tradedangerous.planner import data_gateway, failures, resolver
from tradedangerous.planner.run_request import RunRequest
from tradedangerous.planner.run_route import plan_route
from tradedangerous.plugins import spansh_legality

from .helpers import isolated_trade_env, strip_ansi  # noqa: F401

PROG = 'trade'
OLD = datetime(2026, 1, 1, tzinfo=timezone.utc)
NEW = datetime(2026, 6, 1, tzinfo=timezone.utc)


@pytest.fixture
def tdb(isolated_trade_env):  # noqa: F811, ARG001
    """The fixture database, which predates the legality tables."""
    handle = TradeORM()
    yield handle
    handle.close(final=True)
    handle.engine.dispose()


def _station(tdb, name, system='Sol'):
    return tdb.session.scalars(
        select(Station).join(System).where(
            Station.name == name, System.name == system,
        )
    ).one().station_id


def _item(tdb, name):
    return tdb.session.scalars(select(Item.item_id).where(Item.name == name)).one()


def _prohibit(tdb, rules, when=NEW):
    """``{station: [goods]}``; an empty list means "known, all legal"."""
    legality.ensure_schema(tdb.engine)
    legality.store(tdb.session, [
        StationRules(
            _station(tdb, station), when, tuple(_item(tdb, item) for item in goods),
        )
        for station, goods in rules.items()
    ])
    tdb.session.commit()


# -- storing -----------------------------------------------------------------

def test_old_databases_are_unknown_until_the_tables_are_added(tdb):
    assert not legality.has_tables(tdb.session)
    assert not legality.has_data(tdb.session)
    assert legality.coverage(tdb.session) == (0, None)
    pair = (_station(tdb, 'Daedalus'), _item(tdb, 'Gold'))
    assert legality.statuses(tdb.session, [pair]) == {pair: 'unknown'}
    tdb.session.rollback()
    legality.ensure_schema(tdb.engine)
    legality.ensure_schema(tdb.engine)  # harmless the second time
    assert legality.has_tables(tdb.session)
    assert not legality.has_data(tdb.session)


def test_nothing_prohibited_is_not_the_same_as_no_data(tdb):
    _prohibit(tdb, {'Daedalus': [], 'Galileo': ['Gold']})
    gold, silver = _item(tdb, 'Gold'), _item(tdb, 'Palladium')
    daedalus, galileo, walz = (
        _station(tdb, name) for name in ('Daedalus', 'Galileo', 'Walz Depot')
    )
    assert legality.statuses(tdb.session, [
        (daedalus, gold), (galileo, gold), (galileo, silver), (walz, gold),
    ]) == {
        (daedalus, gold): 'legal', (galileo, gold): 'illegal',
        (galileo, silver): 'legal', (walz, gold): 'unknown',
    }
    assert legality.coverage(tdb.session).stations == 2


def test_newer_rules_replace_older_ones_only(tdb):
    _prohibit(tdb, {'Galileo': ['Gold', 'Palladium']}, when=NEW)
    _prohibit(tdb, {'Galileo': ['Indium']}, when=OLD)
    galileo = _station(tdb, 'Galileo')

    def goods():
        return set(tdb.session.scalars(
            select(StationProhibited.item_id).where(
                StationProhibited.station_id == galileo,
            )
        ))

    assert goods() == {_item(tdb, 'Gold'), _item(tdb, 'Palladium')}
    _prohibit(tdb, {'Galileo': []}, when=datetime(2026, 7, 1, tzinfo=timezone.utc))
    assert goods() == set()


def test_names_are_matched_loosely_and_misses_are_counted(tdb):
    names = ItemNames(tdb.session)
    gold = _item(tdb, 'Gold')
    assert names.match(['GOLD', 'gold', 'Flux Capacitor']) == (gold,)
    names.match(['Flux Capacitor'])
    assert names.unmatched_text() == 'Flux Capacitor (×2)'


def test_a_reset_keeps_legality_for_stations_that_come_back(tdb):
    _prohibit(tdb, {'Galileo': ['Gold'], 'Daedalus': []})
    galileo, gold = _station(tdb, 'Galileo'), _item(tdb, 'Gold')
    survivors = [
        (model, [
            {c.key: getattr(row, c.key) for c in model.__table__.columns}
            for row in tdb.session.scalars(query)
        ])
        for model, query in (
            (System, select(System).where(System.name == 'Sol')),
            (Station, select(Station).where(Station.station_id == galileo)),
        )
    ]
    category = tdb.session.execute(
        text('SELECT category_id, name FROM Category')
    ).mappings().all()
    items = tdb.session.execute(
        text('SELECT item_id, name, category_id FROM Item')
    ).mappings().all()
    tdb.close()
    tdb.engine.dispose()

    lifecycle.reset_db(tdb.engine, db_path=tdb.db_path)
    session = tdb.session
    assert legality.restore(session) == 0  # nothing loaded yet: backup kept
    for model, rows in survivors:
        for row in rows:
            session.add(model(**row))
        session.commit()
    for table, rows in (('Category', category), ('Item', items)):
        for row in rows:
            columns = ', '.join(row)
            values = ', '.join(f':{key}' for key in row)
            session.execute(
                text(f'INSERT INTO {table} ({columns}) VALUES ({values})'), dict(row),
            )
    session.commit()
    assert legality.restore(session) == 1  # Daedalus did not come back
    assert legality.statuses(session, [(galileo, gold)]) == {(galileo, gold): 'illegal'}
    assert not list(tdb.db_path.parent.glob('legality-backup*'))
    assert legality.restore(session) == 0


def test_resetting_an_empty_database_keeps_an_earlier_backup(tdb):
    _prohibit(tdb, {'Galileo': ['Gold']})
    tdb.close()
    lifecycle.reset_db(tdb.engine, db_path=tdb.db_path)
    lifecycle.reset_db(tdb.engine, db_path=tdb.db_path)
    assert (tdb.db_path.parent / legality.BACKUP_NAME).exists()


def test_template_and_orm_agree(tdb):
    """SQLite is built from the .sql file, everything else from the ORM."""
    def shape():
        return {
            name: tdb.session.execute(text(f'PRAGMA table_info({name})')).all()
            for name in ('StationLegality', 'StationProhibited')
        }

    legality.ensure_schema(tdb.engine)
    from_orm = {
        table: [(column[1], column[3], column[5]) for column in columns]
        for table, columns in shape().items()
    }
    tdb.close()
    lifecycle.reset_db(tdb.engine, db_path=tdb.db_path)
    from_sql = {
        table: [(column[1], column[3], column[5]) for column in columns]
        for table, columns in shape().items()
    }
    assert from_orm == from_sql


# -- importing ---------------------------------------------------------------

def _dump(tdb):
    def station(name, prohibited, when='2026-06-01T10:00:00Z'):
        return {
            'id': _station(tdb, name), 'name': name,
            'market': {
                'updateTime': when, 'prohibitedCommodities': prohibited,
                'commodities': [{'name': 'Gold', 'buyPrice': 1}] * 3,
            },
            'outfitting': {'modules': [{'name': 'x'}]},
        }

    systems = [
        {'name': 'Sol', 'stations': [station('Galileo', ['Gold', 'Moon Cheese'])],
         'bodies': [{'name': 'Mars [a]', 'stations': [station('Walz Depot', [])]}]},
        {'name': 'Elsewhere', 'stations': [
            {'id': 5, 'market': {
                'updateTime': '2026-06-01T10:00:00Z', 'prohibitedCommodities': []}},
            {'id': _station(tdb, 'Daedalus'), 'name': 'no market'},
        ]},
    ]
    lines = ',\n'.join(json.dumps(system, separators=(',', ':')) for system in systems)
    return f'[\n{lines}\n]\n'.encode()


def _tdenv():
    notes = []
    return SimpleNamespace(
        NOTE=lambda message, *args: notes.append(message.format(*args)), notes=notes,
    )


@pytest.mark.parametrize('packed', [True, False])
def test_legality_only_import_touches_nothing_else(tdb, tmp_path, packed):
    path = tmp_path / 'dump'
    path.write_bytes(gzip.compress(_dump(tdb)) if packed else _dump(tdb))
    market = tdb.session.execute(text('SELECT COUNT(*) FROM StationItem')).scalar()
    tdenv = _tdenv()
    assert spansh_legality.import_legality(tdb, tdenv, str(path)) == 2
    gold = _item(tdb, 'Gold')
    galileo, walz, daedalus = (
        _station(tdb, name) for name in ('Galileo', 'Walz Depot', 'Daedalus')
    )
    assert legality.statuses(
        tdb.session, [(galileo, gold), (walz, gold), (daedalus, gold)],
    ) == {(galileo, gold): 'illegal', (walz, gold): 'legal', (daedalus, gold): 'unknown'}
    assert any('Moon Cheese (×1)' in note for note in tdenv.notes)
    assert market == tdb.session.execute(
        text('SELECT COUNT(*) FROM StationItem')
    ).scalar()


def test_a_cut_short_file_is_an_error_not_a_success(tdb, tmp_path):
    path = tmp_path / 'dump.gz'
    path.write_bytes(gzip.compress(_dump(tdb))[:-20])
    with pytest.raises(TradeException, match='incomplete'):
        spansh_legality.import_legality(tdb, _tdenv(), str(path))


class _DroppingServer:
    """Serves one file, hanging up part way through the first request."""

    def __init__(self, body, *, replace_after_drop=False):
        self.ranges = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                wanted = self.headers.get('Range')
                server.ranges.append(wanted)
                start = int(re.match(r'bytes=(\d+)-', wanted)[1]) if wanted else 0
                self.send_response(206 if wanted else 200)
                changed = replace_after_drop and wanted
                self.send_header('Last-Modified', 'tomorrow' if changed else 'today')
                self.send_header('Content-Length', str(len(body) - start))
                self.end_headers()
                stop = len(body) if wanted else len(body) // 2
                self.wfile.write(body[start:stop])

            def log_message(self, *_args):
                pass

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self._server.server_port}/dump.json.gz'

    def __enter__(self):
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_exc):
        self._server.shutdown()
        self._server.server_close()


def test_a_dropped_download_resumes_where_it_stopped(tdb, monkeypatch):
    monkeypatch.setattr(threading.Event, 'wait', lambda self, _seconds=None: self.is_set())
    body = gzip.compress(_dump(tdb))
    with _DroppingServer(body) as server:
        assert spansh_legality.import_legality(tdb, _tdenv(), server.url) == 2
    assert server.ranges == [None, f'bytes={len(body) // 2}-']


def test_a_file_replaced_mid_download_is_not_spliced(tdb, monkeypatch):
    monkeypatch.setattr(threading.Event, 'wait', lambda self, _seconds=None: self.is_set())
    with _DroppingServer(gzip.compress(_dump(tdb)), replace_after_drop=True) as server:
        with pytest.raises(TradeException, match='published a new file'):
            spansh_legality.import_legality(tdb, _tdenv(), server.url)


# -- leaving trades out ------------------------------------------------------

def test_direct_drops_a_trade_only_where_it_is_illegal(tdb, isolated_trade_env, capsys):  # noqa: F811
    _prohibit(tdb, {"Walachnia's Gate": ['Palladium'], "Schottky Reformatory": []})
    trade = isolated_trade_env['trade']
    command = [PROG, 'direct', 'Sol', '--local', '--limit', '2']
    trade(command)
    output = strip_ansi(capsys.readouterr().out)
    assert re.search(r"Palladium\s+Walachnia's Gate.* No\n", output)
    assert re.search(r"Palladium\s+Schottky Reformatory.* Yes\n", output)
    trade([*command, '--legal-only'])
    output = strip_ansi(capsys.readouterr().out)
    assert not re.search(r'Palladium\s+Walachnia\'s Gate', output)
    assert re.search(r"Palladium\s+Schottky Reformatory", output)
    assert re.search(r'\d+ illegal trades? w(as|ere) left out', output)


def test_strict_also_drops_unknown_stations(tdb, isolated_trade_env, capsys):  # noqa: F811
    _prohibit(tdb, {"Schottky Reformatory": []})
    isolated_trade_env['trade']([PROG, 'sell', 'gold', '--near', 'sol', '--legal-strict'])
    output = strip_ansi(capsys.readouterr().out)
    assert "Schottky Reformatory" in output
    assert "Walachnia's Gate" not in output


def test_sell_says_how_many_buyers_prohibit_it(tdb, isolated_trade_env, capsys):  # noqa: F811
    _prohibit(tdb, {"Walachnia's Gate": ['Gold']})
    trade = isolated_trade_env['trade']
    trade([PROG, 'sell', 'gold', '--near', 'sol', '--ly', '1', '--legal-only'])
    output = strip_ansi(capsys.readouterr().out)
    assert "Walachnia's Gate" not in output
    assert '1 illegal trade was left out' in output


def test_without_data_the_filter_leaves_everything_in(isolated_trade_env, capsys):  # noqa: F811
    trade = isolated_trade_env['trade']
    command = [PROG, 'sell', 'gold', '--near', 'sol', '--ly', '1']
    trade(command)
    before = strip_ansi(capsys.readouterr().out)
    trade([*command, '--legal-only'])
    after = strip_ansi(capsys.readouterr().out)
    assert before.strip() in after
    assert 'no legality data yet' in after


SHAPES = {
    'from, one hop': {'from_text': "Sol/Ponomarenko's Drilling", 'hops': 1},
    'from, two hops': {'from_text': "Sol/Ponomarenko's Drilling", 'hops': 2},
    'from a system': {'from_text': 'Sol', 'hops': 2},
    'to a system': {'to_text': 'Sol', 'hops': 1},
    'to, two hops': {'to_text': "Sol/Schottky Reformatory", 'hops': 2},
    'between stations': {
        'from_text': "Sol/Ponomarenko's Drilling",
        'to_text': "Sol/Schottky Reformatory", 'hops': 1,
    },
    'between systems': {'from_text': 'Sol', 'to_text': 'Sol', 'hops': 2},
    'loop': {'from_text': 'Sol', 'loop': True, 'hops': 2},
    'anywhere': {'hops': 1},
    'anywhere, two hops': {'hops': 2},
    'end jumps': {'from_text': 'Sol', 'to_text': 'Sol', 'end_jumps': 1, 'hops': 1},
}


def _plan(tdb, shape, mode=None):
    request = RunRequest(
        capacity_units=100, starting_credits=50_000_000, max_jumps_per_hop=1,
        max_ly_per_jump=12.0, routes=3, legality=mode, **shape,
    )
    ends = {}
    for side in ('from', 'to'):
        name = getattr(request, f'{side}_text')
        if name:
            ends[f'{side}_endpoint'] = resolver.resolve_endpoint(
                tdb, name, option_name=f'--{side}',
            )
    try:
        return plan_route(tdb.session, dataclasses.replace(request, **ends))
    except failures.PlannerFailure as exc:
        return type(exc)


def _sales(result):
    if isinstance(result, type):
        return result
    return [
        (route.total_raw_profit, [
            (hop.source_station.station_id, hop.destination_station.station_id, [
                (line.item_id, line.quantity) for line in hop.cargo.lines
            ])
            for hop in route.hops
        ])
        for route in result.routes
    ]


def _prohibit_the_best(tdb, shape):
    """Outlaw every sale the unfiltered plan makes, so it must look again."""
    plan = _plan(tdb, shape)
    tdb.session.rollback()
    sales = {
        (hop.destination_station.station_id, line.item_id)
        for route in plan.routes for hop in route.hops for line in hop.cargo.lines
    }
    legality.ensure_schema(tdb.engine)
    legality.store(tdb.session, [
        StationRules(station, NEW, tuple(i for s, i in sales if s == station))
        for station in {station for station, _item in sales}
    ])
    tdb.session.commit()
    return plan, sales


@pytest.mark.parametrize('shape', SHAPES.values(), ids=SHAPES)
def test_run_finds_the_best_legal_route(tdb, shape):
    """Exactly what it would find if those buyers did not exist.

    That rules out both leaks and the lazy version, which plans first and
    then strikes illegal cargo from the routes it liked.
    """
    unfiltered, sales = _prohibit_the_best(tdb, shape)
    legal = _sales(_plan(tdb, shape, 'known'))
    assert legal != _sales(unfiltered)
    for station, item in sales:
        tdb.session.execute(delete(StationItem).where(
            StationItem.station_id == station, StationItem.item_id == item,
            StationItem.supply_price == 0,
        ))
        tdb.session.execute(
            StationItem.__table__.update()
            .where(
                StationItem.station_id == station, StationItem.item_id == item,
            )
            .values(demand_price=0, demand_units=0)
        )
    tdb.session.commit()
    assert legal == _sales(_plan(tdb, shape))


def test_strict_run_only_sells_where_the_rules_are_known(tdb):
    _prohibit(tdb, {"Schottky Reformatory": []})
    known = set(tdb.session.scalars(select(StationLegality.station_id)))
    plan = _plan(tdb, SHAPES['from, one hop'], 'strict')
    assert {
        hop.destination_station.station_id
        for route in plan.routes for hop in route.hops
    } == known


def test_station_pair_query_is_filtered_too(tdb):
    _prohibit(tdb, {"Walachnia's Gate": ['Palladium']})
    ends = [
        resolver.resolve_endpoint(tdb, f'Sol/{name}', option_name='--from').station
        for name in ("Ponomarenko's Drilling", "Walachnia's Gate")
    ]

    def goods(mode):
        return {
            trade.item_name for trade in data_gateway.fetch_station_pair_candidates(
                tdb.session, *ends, RunRequest(legality=mode),
                available_credits=10**9,
            )
        }

    assert goods(None) - goods('known') == {'Palladium'}
