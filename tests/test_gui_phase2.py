"""Phase 2 GUI behaviour: result tables, entity menus, routes and history."""

# ruff: noqa: SLF001

from __future__ import annotations

import asyncio
import csv
import io
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from nicegui import ui

from tradedangerous.db.station_types import FLEET_CARRIER_TYPE_IDS
from tradedangerous.guiapp import results_view
from tradedangerous.guiapp.entities import Entity, item_entity, station_entity
from tradedangerous.guiapp.formats import age_days, age_level, age_text, table_credits
from tradedangerous.guiapp.layout.entity_menu import entity_actions
from tradedangerous.guiapp.profiles import CommandDraft
from tradedangerous.guiapp.result_history import ResultHistory
from tradedangerous.guiapp.result_table import PAGE_SIZE, Column, ResultTable, Shown
from tradedangerous.guiapp.session import ExecutionState
from tradedangerous.guiapp.td_exec import (
    GuiCommandRequest, GuiCommandResult, _run_stops, _snapshot_station,
)

from .test_gui_phase1 import _drive
from .test_gui_smoke import isolated_shell  # noqa: F401


# -- formats -----------------------------------------------------------------

@pytest.mark.parametrize(('text', 'days'), [
    ('  35.65', 35.65), (0.5, 0.5), ('12.0min', 12 / 1440), ('3.9hr', 3.9 / 24),
    ('1,204d', 1204), ('-', None), (None, None), ('', None),
])
def test_every_spelling_of_an_age_is_understood(text, days):
    assert age_days(text) == (None if days is None else pytest.approx(days))


def test_ages_and_credits_are_written_short():
    assert [age_text(d) for d in (0.01, 0.5, 1.9, 40.2)] == [
        '<1h', '12h', '46h', '40d',
    ]
    assert [age_level(d) for d in (0.5, 3, 10, 60)] == [
        'fresh', 'recent', 'old', 'stale',
    ]
    assert table_credits(999_999) == '999,999'
    assert table_credits(1_240_000) == '1.24M'


def test_names_are_split_into_system_and_station():
    assert station_entity('Sol/Daedalus') == Entity('station', 'Daedalus', 'Sol')
    assert station_entity('Sol/Daedalus').place == 'Sol/Daedalus'
    assert station_entity('Sol') == Entity('system', 'Sol', 'Sol')
    assert station_entity(None) is None
    assert item_entity('Chemicals/Tritium').name == 'Tritium'


# -- the table ---------------------------------------------------------------

class _Host:
    def __init__(self, choices=None):
        self.views, self.choices, self.opened = {}, dict(choices or {}), []

    def view_state(self, key, default):
        return self.views.setdefault(key, default)

    def column_choices(self, _key):
        return self.choices

    def save_column_choices(self, _key, choices):
        self.choices = choices

    def open_entity_menu(self, entities, position, row_text=None):
        self.opened.append((list(entities), position, row_text))


COLUMNS = (
    Column('station', 'Station', 'entity', 'title', 1),
    Column('price', 'Price', 'credits', 'key', 1),
    Column('age', 'Age', 'age', 'key', 1),
    Column('note', 'Note', 'text', 'detail', 3),
)


def _rows():
    return [
        {'station': Entity('station', 'Beta', 'Sol'), 'price': 300, 'age': 40.0},
        {'station': Entity('station', 'alpha', 'Sol'), 'price': None, 'age': 0.1},
        {'station': Entity('station', 'Gamma', 'Lave'), 'price': 2_500_000, 'age': 2.0},
    ]


def test_heading_clicks_go_up_then_down_then_back():
    table = ResultTable('t', COLUMNS, _rows(), _Host())
    seen = []
    for _ in range(3):
        table.sort_by('price')
        seen.append(table.order)
    # A row without a price is last both ways.
    assert seen == [[0, 2, 1], [2, 0, 1], [0, 1, 2]]
    table.sort_by('station')
    assert table.order == [1, 0, 2]


def test_filter_needs_every_word_and_survives_a_redraw():
    host = _Host()
    table = ResultTable('t', COLUMNS, _rows(), host)
    table.filter_by('GAM 2.50')
    assert table.order == [2]
    assert ResultTable('t', COLUMNS, _rows(), host).order == [2]
    table.filter_by(None)
    assert len(table.order) == 3


def test_columns_nobody_fills_are_left_out():
    table = ResultTable('t', COLUMNS, _rows(), _Host())
    assert [column.key for column in table.columns] == ['station', 'price', 'age']


def test_cells_carry_links_exact_values_and_age_colours():
    cells = ResultTable('t', COLUMNS, _rows(), _Host()).page_rows()[2]['cells']
    assert cells['station'] == {'t': 'Gamma', 'e': True}
    assert cells['price'] == {'t': '2.50M', 'f': '2,500,000 cr'}
    assert cells['age']['c'] == 'td-age td-age-recent'


def test_csv_has_raw_values_in_the_order_shown_without_hidden_columns():
    rows = _rows()
    rows[0]['station'] = Entity('station', '=cmd()', 'Sol')
    table = ResultTable('t', COLUMNS, rows, _Host({'age': 'hide'}))
    table.sort_by('price')
    assert list(csv.reader(io.StringIO(table.csv_text()))) == [
        ['Station', 'Price'],
        ["'=cmd()", '300'], ['Gamma', '2500000'], ['alpha', ''],
    ]


def test_only_one_page_is_sent_to_the_browser():
    rows = [{'price': number} for number in range(PAGE_SIZE * 2 + 5)]
    table = ResultTable('t', COLUMNS, rows, _Host())
    assert len(table.page_rows()) == PAGE_SIZE
    table.turn_page(9)
    assert table.state.page == 2
    assert len(table.page_rows()) == 5
    table.filter_by('104')
    assert table.state.page == 0


def test_column_choices_are_saved_and_marked():
    host = _Host()
    table = ResultTable('t', COLUMNS, _rows(), host)
    table.choose_column('age', 'show')
    assert host.choices == {'age': 'show'}
    assert 'td-c-show' in table._browser_column(COLUMNS[2])['css']
    table.choose_column('age', 'auto')
    assert host.choices == {}


# -- what each command's rows become -----------------------------------------

STATION = {
    'name': 'Daedalus', 'dbname': 'Sol/Daedalus', 'lsText': '216',
    'market': 'Y', 'blackMarket': 'N', 'maxPadSize': 'L', 'planetary': 'N',
    'fleet': 'N', 'settlement': 'N',
}
SOL = {'name': 'Sol', 'dbname': 'SOL/'}

RESULTS = {
    'buy': {
        'summary': {'mode': 'Item', 'queries': {'1': {'name': 'Gold'}}, 'near': SOL, 'ly': 20.0},
        'rows': [{'station': STATION, 'dist': 0.0, 'item': {'name': 'Gold'},
                  'price': 35372, 'units': -1, 'age': '  35.65'}],
    },
    'sell': {
        'summary': {'item': {'name': 'Gold'}},
        'rows': [{'station': STATION, 'price': 55094, 'demand': 11, 'age': '-'}],
    },
    'trade': {
        'summary': {'fromStation': SOL, 'toStation': STATION, 'originMulti': True,
                    'destMulti': False, 'autoLimit': 0, 'local': False, 'cargo_space': 100},
        'rows': [{'item': 'Chemicals/Tritium', 'from_station': 'Burnell Station',
                  'to_station': 'Daedalus', 'sup_price': 50, 'sup_units': 9, 'dem_price': 90,
                  'dem_units': 5, 'sup_age': '3.9hr', 'dem_age': '8d', 'gain': 40, 'units': 5}],
    },
    'market': {
        'summary': {'origin': STATION, 'buying': False, 'selling': False},
        'rows': [{'item': {'name': 'Gold'}, 'buyCr': 3633, 'avgBuy': 3396, 'buyUnits': 1842,
                  'buyLevel': 3, 'sellCr': 0, 'avgSell': 0, 'sellUnits': 0, 'sellLevel': 0,
                  'age': 0.2}],
    },
    'local': {
        'summary': {'near': SOL, 'ly': 5.0, 'stations': 1},
        'rows': [
            {'system': SOL, 'dist': 0.0,
             'stations': [{'station': STATION, 'age': '   0.17', 'item_count': 101}]},
            {'system': {'name': 'Empty'}, 'dist': 4.0, 'stations': []},
        ],
    },
    'nav': {
        'summary': {'fromSys': {'name': 'Sol'}, 'toSys': {'name': 'Lave'}, 'maxLy': 30.0},
        'rows': [{'action': 'Depart', 'system': {'name': 'Sol'}, 'jumpLy': 0.0, 'totalLy': 0.0,
                  'dirLy': 114.5,
                  'stations': [{'station': STATION, 'age': '0.17', 'item_count': 101}]}],
    },
    'olddata': {
        'summary': {}, 'near': None,
        'rows': [{'station': STATION, 'age': 45.6, 'dist': 0.0}],
    },
}


@pytest.fixture
def tables(monkeypatch):
    """The tables a result is turned into, without drawing them."""
    built = {}
    monkeypatch.setattr(ResultTable, 'build', lambda self: built.update({self.key: self}))
    monkeypatch.setattr(results_view, '_intro', lambda *_parts: None)
    monkeypatch.setattr(results_view, 'ui', MagicMock())

    def render(command):
        results_view.render_command_results(command, RESULTS[command], '', _Host())
        return built

    return render


def test_buy_and_sell_rows(tables):
    row = tables('buy')['buy'].rows[0]
    assert row['station'].place == 'Sol/Daedalus'
    # "Where to sell this" looks around the seller.
    assert row['item'] == Entity('item', 'Gold', 'Sol')
    assert row['units'] == Shown(None, '?')
    assert (row['ls'], row['pad'], row['age']) == (216, 'Large', 35.65)
    table = tables('sell')['sell']
    assert table.rows[0]['age'] is None
    # No Near system, so no distance to show.
    assert 'dist' not in [column.key for column in table.columns]


def test_direct_rows_know_the_system_at_each_end(tables):
    row = tables('trade')['direct'].rows[0]
    assert row['from'].place == 'Sol/Burnell Station'
    assert row['to'].place == 'Sol/Daedalus'
    assert row['item'].name == 'Tritium'
    assert row['total'] == 200


def test_market_leaves_the_untraded_side_blank(tables):
    table = tables('market')['market']
    assert table.rows[0]['demand'] == Shown(1842, '1,842 High')
    keys = [column.key for column in table.columns]
    assert 'pays' in keys
    assert 'charges' not in keys


def test_local_and_nav_are_one_row_per_station(tables):
    local = tables('local')['local'].rows
    assert [row['system'].name for row in local] == ['Sol', 'Empty']
    assert local[1]['station'].text == 'No stations'
    built = tables('nav')
    assert built['nav'].rows[0]['stations'] == 1
    assert built['nav-stations'].rows[0]['station'].place == 'Sol/Daedalus'


def test_olddata_distance_needs_a_place_to_measure_from(tables):
    assert tables('olddata')['olddata'].rows[0]['dist'] is None


# -- worker snapshots --------------------------------------------------------

def test_carriers_and_settlements_reach_the_gui():
    # Real stations have no such columns; the station type says which it is.
    station = SimpleNamespace(name='Q7X', type_id=min(FLEET_CARRIER_TYPE_IDS), ls_from_star=1)
    assert _snapshot_station(station)['fleet'] == 'Y'
    assert _snapshot_station(station)['settlement'] == 'N'


def test_route_snapshot_describes_the_flight():
    def system(name, x):
        return SimpleNamespace(dbname=name, x=x, y=0, z=0)

    leg = SimpleNamespace(
        is_same_system=False, jumps=2, distance_ly=15.0,
        systems=(system('Sol', 0), system('A', 10), system('B', 15)),
    )
    hop = SimpleNamespace(
        source_station=SimpleNamespace(dbname='Sol/X'),
        destination_station=SimpleNamespace(dbname='B/Y'),
        cargo=SimpleNamespace(lines=()), raw_profit=7, jump_path=leg,
    )
    first, last = _run_stops([hop], 100)
    assert first['leg'] == {
        'same_system': False, 'jumps': 2, 'ly': 15.0,
        'systems': [{'name': 'A', 'ly': 10.0}, {'name': 'B', 'ly': 5.0}],
    }
    assert first['nav'] == ['A · 10.0 ly', 'B · 5.0 ly']
    assert last['leg'] is None


# -- history -----------------------------------------------------------------

def _search(rows=1, **values):
    return (
        GuiCommandRequest('local', main_values=values),
        ExecutionState(structured_result={'rows': [{}] * rows}),
    )


def test_history_is_bounded_by_searches_and_by_rows():
    history = ResultHistory()
    for number in range(14):
        history.add(*_search(near=str(number)))
    kept = history.searches('local')
    assert [search.params.main_values['near'] for search in kept] == [
        str(number) for number in range(4, 14)
    ]
    history.add(*_search(rows=200_000))
    assert len(history.searches('local')) == 1
    assert history.index_of('local', ExecutionState()) is None


def test_blank_fields_do_not_make_a_search_different():
    history = ResultHistory()
    history.add(*_search(near='Sol', limit=0))
    search = history.searches('local')[0]
    assert search.matches(CommandDraft({'near': 'Sol', 'limit': 0, 'x': '', 'y': False}))
    assert not search.matches(CommandDraft({'near': 'Sol'}))


# -- on the page -------------------------------------------------------------

def _local_result(name):
    return GuiCommandResult(
        command='local', ok=True, raw_output='text',
        structured_result={
            'summary': {'near': {'name': name}, 'ly': 5.0, 'stations': 1},
            'rows': [{
                'system': {'name': name}, 'dist': 0.0,
                'stations': [{'station': dict(STATION, dbname=f'{name}/Hub')}],
            }],
        },
    )


async def _search_near(user, shell, runners, name):
    shell.session.draft.main_values['near'] = name
    user.find(marker='run-tool').click()
    await user.should_see(marker='progress-card')
    runners[-1].result = _local_result(name)
    await user.should_see(marker='table-local')


def test_back_and_forward_through_searches(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, runners):
        await _search_near(user, shell, runners, 'Sol')
        await user.should_not_see(marker='history-back')
        await user.should_not_see(marker='edit-search')
        await _search_near(user, shell, runners, 'Lave')
        await user.should_see('2 of 2')

        user.find(marker='history-back').click()
        await user.should_see('1 of 2')
        assert shell.executions['local'].structured_result['rows'][0]['system']['name'] == 'Sol'
        # Looking back leaves the form alone until asked.
        assert shell.session.draft.main_values['near'] == 'Lave'
        user.find(marker='edit-search').click()
        await asyncio.sleep(0.1)
        assert shell.store.drafts['local'].main_values['near'] == 'Sol'
        assert 'local' not in shell.folded
        await user.should_not_see(marker='edit-search')
        # The stored search must not follow later edits to the form.
        shell.session.draft.main_values['near'] = 'Achenar'
        assert shell.history.searches('local')[0].params.main_values['near'] == 'Sol'

    _drive(monkeypatch, scenario, near='Sol')


def test_a_failure_keeps_the_way_back(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, runners):
        await _search_near(user, shell, runners, 'Sol')
        user.find(marker='run-tool').click()
        await user.should_see(marker='progress-card')
        runners[-1].result = GuiCommandResult(
            command='local', ok=False, error_message='x', error_type='NoDataError',
        )
        await user.should_see('Earlier searches')
        user.find(marker='history-back').click()
        await user.should_see(marker='table-local')

    _drive(monkeypatch, scenario, near='Sol')


def test_menu_opens_a_station_market(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, runners):
        with user:
            shell.open_entity_menu([Entity('station', 'Hub', 'Lave')], {'x': 5, 'y': 9})
        await user.should_see('Show market')
        with user:
            await _action(shell, Entity('station', 'Hub', 'Lave'), 'What can I sell')()
        await user.should_see(marker='progress-card')
        assert shell.session.selected_command == 'market'
        values = runners[-1].request.main_values
        assert (values['origin'], values['mode']) == ('Lave/Hub', 'buying')

    _drive(monkeypatch, scenario, near='Sol')


def _action(shell, entity, label):
    return next(
        action.handler for action in entity_actions(shell, entity)
        if action.label.startswith(label)
    )


def test_route_lists_take_places_once_and_can_be_undone(
    isolated_shell, monkeypatch,  # noqa: F811
):
    async def scenario(user, shell, _runners):
        run = shell.store.get_or_create_draft('run').advanced_values
        run['avoid'] = 'Gold'
        station = Entity('station', 'Hub', 'Lave')
        with user:
            _action(shell, station, 'Add to avoid')()
            _action(shell, station, 'Add to avoid')()
        assert run['avoid'] == 'Gold\nLave/Hub'
        await user.should_see("Lave/Hub is already in Run's avoid list.")
        user.find('Undo').click()
        await asyncio.sleep(0.1)
        assert run['avoid'] == 'Gold'
        shell.session.selected_command = 'nav'
        with user:
            _action(shell, Entity('system', 'Lave', 'Lave'), 'Add to via')()
        assert shell.store.drafts['nav'].main_values['via'] == 'Lave'

    _drive(monkeypatch, scenario, near='Sol')


def test_planning_a_route_to_a_place_fills_the_form(
    isolated_shell, monkeypatch,  # noqa: F811
):
    async def scenario(user, shell, runners):
        run = shell.store.get_or_create_draft('run').main_values
        run.update(goalSystem='Achenar', endStation='Old', hops=3)
        with user:
            await _action(shell, Entity('system', 'Lave', 'Lave'), 'Plan a route to')()
        assert shell.session.selected_command == 'run'
        assert (run['ending'], run['endSystem'], run['hops']) == ('Lave', 'Lave', 3)
        assert 'endStation' not in run
        assert 'goalSystem' not in run
        assert not runners  # a route search can be long, so it waits to be asked

    _drive(monkeypatch, scenario, near='Sol')


def test_goods_are_searched_for_around_where_they_were_found(
    isolated_shell, monkeypatch,  # noqa: F811
):
    async def scenario(user, shell, runners):
        shell.store.get_or_create_draft('buy').main_values['rare'] = True
        with user:
            await _action(shell, Entity('item', 'Gold', 'Lave'), 'Where to buy')()
        await user.should_see(marker='progress-card')
        values = runners[-1].request.main_values
        assert (values['search'], values['near']) == ('Gold', 'Lave')
        assert 'rare' not in values
        # While that runs, another lookup fills its form but has to wait.
        with user:
            await _action(shell, Entity('system', 'Sol', 'Sol'), 'What is near')()
        await user.should_see('Buy is still running', retries=10)
        assert len(runners) == 1

    _drive(monkeypatch, scenario, near='Sol')


def test_column_choices_are_kept_with_the_layout(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(_user, shell, _runners):
        shell.save_column_choices('local', {'pad': 'hide'})
        shell.save_column_choices('buy', {'ls': 'show'})
        shell.save_column_choices('buy', {})
        assert shell.store.layout['columns'] == {'local': {'pad': 'hide'}}
        assert shell.column_choices('local') == {'pad': 'hide'}
        shell.store.layout['columns'] = {'local': 'damaged'}
        assert shell.column_choices('local') == {}

    _drive(monkeypatch, scenario, near='Sol')


def _route(profit):
    def stop(name, **extra):
        return {'station': name, 'sell': [], 'buy': [], 'profit': None, 'balance': 100, **extra}

    cargo = {'qty': 10, 'item': 'Gold', 'price': 5, 'capped': False}
    return {
        'origin': 'Sol/X', 'destination': 'Lave/Y', 'hop_count': 1, 'total_jumps': 2,
        'total_ly': 15.0, 'total_profit': profit, 'starting_credits': 100,
        'ending_credits': 100 + profit, 'stops': [
            stop('Sol/X', buy=[cargo], leg={
                'same_system': False, 'jumps': 2, 'ly': 15.0,
                'systems': [{'name': 'Wolf 359', 'ly': 9.0}, {'name': 'Lave', 'ly': 6.0}],
            }),
            stop('Lave/Y', sell=[cargo], profit=profit),
        ],
    }


def test_routes_are_compared_in_tabs_and_started_one_at_a_time(
    isolated_shell, monkeypatch,  # noqa: F811
):
    opened = []

    async def scenario(user, shell, _runners):
        shell._on_open_checklist = opened.append
        routes = [_route(5000), _route(3000)]
        shell.executions['run'] = ExecutionState(structured_result={'routes': routes})
        with user:
            await shell.select_tool('run')
        await user.should_see('#1  +5.00K · 2 jumps')
        await user.should_see('+5,000 cr · 500 cr/t')
        await user.should_see('↓ 2 jumps · 15.0 ly:')
        await user.should_see('Wolf 359')
        user.find(kind=ui.tab, content='#2').click()
        await user.should_see('+3,000 cr · 300 cr/t')
        user.find(marker='start-route').click()
        assert opened == [[routes[1]]]

    _drive(monkeypatch, scenario, near='Sol')
