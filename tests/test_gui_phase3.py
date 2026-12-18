"""Phase 3 GUI: legality, import sources, export, maintenance, avoid lists."""

# ruff: noqa: SLF001

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import sqlite3
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from nicegui import ui

from tradedangerous.db import make_engine_from_config
from tradedangerous.db.legality import Coverage
from tradedangerous.guiapp import data_tools, results_view
from tradedangerous.guiapp.entities import Entity
from tradedangerous.guiapp.import_sources import (
    IMPORT_SOURCES, clear_one_shot_options, import_problems,
)
from tradedangerous.guiapp.name_list import split_names
from tradedangerous.guiapp.result_table import ResultTable
from tradedangerous.guiapp.session import ExecutionState, ExecutionStatus
from tradedangerous.guiapp.td_exec import (
    GuiCommandRequest, GuiCommandResult, TdExecutor, _add_route_legality,
)
from tradedangerous.guiapp.td_exec_import import build_import_argv
from tradedangerous.guiapp.tools import TOOLS
from tradedangerous.guiapp.tools.summary import form_summary, result_summary

from .helpers import isolated_trade_env  # noqa: F401
from .test_gui_phase1 import _drive
from .test_gui_phase2 import RESULTS, STATION, _action, _Host, _route
from .test_gui_smoke import isolated_shell  # noqa: F401


# -- what reaches the command line -------------------------------------------

def _argv(command, **values):
    """The arguments a form produces, without running anything."""
    seen = []
    executor = TdExecutor()
    executor._execute_td_command = lambda _request, argv: (
        seen.append(argv) or GuiCommandResult(command, ok=False)
    )
    known = values.pop('legalityKnown', None)
    executor.execute(GuiCommandRequest(
        command, main_values=values,
        global_values={'legalityKnown': known, 'credits': 10, 'capacity': 10,
                       'jump_range_full_ly': 10.0},
    ))
    return seen[0]


@pytest.mark.parametrize(('command', 'form'), [
    ('run', {'starting': 'Sol'}),
    ('trade', {'origin': 'Sol', 'dest': 'Lave'}),
    ('sell', {'search': 'Gold'}),
])
def test_illegal_goods_are_left_out_unless_allowed(command, form):
    def flags(**values):
        return [flag for flag in _argv(command, **form, **values) if 'legal' in flag]

    assert flags(legalityKnown=True) == ['--legal-only']
    assert flags(legalityKnown=True, legalStrict=True) == ['--legal-strict']
    assert flags(legalityKnown=True, allowIllegal=True, legalStrict=True) == []
    # No data: the filter could not work, so nothing pretends that it does.
    assert flags(legalityKnown=False, legalStrict=True) == []


def test_avoid_lists_and_station_filter_reach_the_commands():
    for command in ('buy', 'sell'):
        argv = _argv(command, search='Gold', avoid='Sol\nLave/Hub')
        assert argv[-4:] == ['--avoid', 'Sol', '--avoid', 'Lave/Hub']
    assert '--stations' in _argv('local', near='Sol', stations=True)


def _import_argv(**values):
    return build_import_argv(
        resolved=values, append_option=TdExecutor._append_option,
        append_flag=TdExecutor._append_flag,
    )[2:]


@pytest.mark.parametrize(('values', 'argv'), [
    ({'all': True}, ['-P', 'eddblink', '-O', 'all']),
    ({'source': 'nonsense', 'all': True}, ['-P', 'eddblink', '-O', 'all']),
    ({'station': True}, ['-P', 'eddblink', '-O', 'station']),
    ({'source': 'legality'}, ['-P', 'spansh', '-O', 'legality']),
    (
        {'source': 'legality', 'legality.recent': True,
         'legality.file': ' "C:\\my files\\dump.gz" '},
        ['-P', 'spansh', '-O', 'legality', '-O', 'recent',
         '-O', 'file=C:\\my files\\dump.gz'],
    ),
    # Leftovers from another source stay out of it.
    (
        {'source': 'spansh', 'spansh.maxage': 7, 'legality.recent': True, 'all': True},
        ['-P', 'spansh', '-O', 'maxage=7'],
    ),
    ({'source': 'journal'}, ['-P', 'journal']),
    ({'source': 'edmc_batch', 'edmc_batch.folder': 'D:/p'},
     ['-P', 'edmc_batch', '-O', 'folder=D:/p']),
    (
        {'source': 'file', 'file.filename': 'a.prices', 'file.--url': 'http://x/y',
         'file.--merge-import': True},
        ['a.prices', '--url', 'http://x/y', '--merge-import'],
    ),
])
def test_each_import_source_builds_its_own_command(values, argv):
    assert _import_argv(**values) == argv


def test_every_import_command_is_accepted_by_the_command_line():
    from tradedangerous import commands
    for source in IMPORT_SOURCES.values():
        values = {'source': source.source_id}
        for option in source.options:
            if option.name in ('--reset-all', 'filename'):
                continue  # exclusive with options tried here
            values[source.key(option)] = True if option.kind == 'flag' else '1'
        commands.CommandIndex().parse(['trade', 'import', *_import_argv(**values)])


@pytest.mark.parametrize(('values', 'problem'), [
    ({}, None),
    ({'source': 'legality'}, None),
    ({'source': 'file'}, 'needs: File or Address'),
    ({'source': 'edmc_batch', 'edmc_batch.folder': '  '}, 'needs: Folder or Files'),
    ({'source': 'file', 'file.filename': 'a', 'file.--download': True}, 'needs an address'),
    ({'source': 'file', 'file.filename': 'a', 'file.--merge-import': True,
      'file.--reset-all': True}, 'not both'),
    ({'source': 'spansh', 'spansh.file': 'a,b.json'}, 'comma'),
])
def test_imports_that_cannot_work_are_stopped_first(values, problem):
    problems = import_problems(values)
    assert (not problems) if problem is None else (problem in problems[0])


def test_destructive_import_options_do_not_stick():
    values = {'file.--reset-all': True, 'spansh.force_baseline': True, 'source': 'file'}
    assert clear_one_shot_options(values)
    assert values == {'source': 'file'}


# -- the switch on the page --------------------------------------------------

def _with_legality(service, stations):
    service.legality_coverage = lambda: Coverage(
        stations, datetime(2026, 12, 1, tzinfo=timezone.utc) if stations else None,
    )


def _switch(user):
    return user.find(marker='legal-only').elements.pop()


@pytest.mark.parametrize('tool', ['run', 'trade', 'sell'])
def test_the_switch_is_on_by_default_once_there_is_data(
    isolated_shell, monkeypatch, tool,  # noqa: F811
):
    _with_legality(isolated_shell, 10)

    async def scenario(user, shell, _runners):
        await asyncio.sleep(0.3)
        assert shell.legality_known is True
        switch = _switch(user)
        assert switch.value
        assert switch.enabled
        await user.should_not_see(marker='get-legality')
        switch.value = False
        assert shell.session.draft.main_values['allowIllegal'] is True
        await user.should_not_see(marker='legal-strict')
        switch.value = True
        assert 'allowIllegal' not in shell.session.draft.main_values

    _drive(monkeypatch, scenario, tool=tool)


def test_without_data_the_switch_is_off_and_points_to_the_import(
    isolated_shell, monkeypatch,  # noqa: F811
):
    _with_legality(isolated_shell, 0)

    async def scenario(user, shell, _runners):
        await asyncio.sleep(0.3)
        switch = _switch(user)
        assert not switch.value
        assert not switch.enabled
        # Being unusable is not the player's choice, so nothing is saved.
        assert 'allowIllegal' not in shell.session.draft.main_values
        user.find(marker='get-legality').click()
        await user.should_see('Where from?')
        assert shell.session.selected_command == 'import'
        assert shell.session.draft.main_values['source'] == 'legality'
        # "Update" in the status bar is about prices, so it goes back to them.
        with user:
            await shell.open_import()
        assert 'source' not in shell.session.draft.main_values
        await user.should_see('Or only update some of it')

    _drive(monkeypatch, scenario, tool='run')


def test_buy_has_nothing_to_check(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, _shell, _runners):
        await user.should_not_see(marker='legal-only')

    _drive(monkeypatch, scenario, tool='buy')


# -- results -----------------------------------------------------------------

@pytest.fixture
def rows(monkeypatch):
    built = {}
    monkeypatch.setattr(ResultTable, 'build', lambda self: built.update({self.key: self}))
    monkeypatch.setattr(results_view, '_intro', lambda *_parts: None)
    monkeypatch.setattr(results_view, 'ui', MagicMock())

    def render(command, **changes):
        result = {**RESULTS[command]}
        result['rows'] = [{**result['rows'][0], **changes}]
        results_view.render_command_results(command, result, '', _Host())
        table = next(iter(built.values()))
        built.clear()
        cell = table.page_rows()[0]['cells'].get('legality')
        return cell and cell['t']

    return render


def test_badges_say_illegal_unknown_or_nothing(rows):
    assert rows('sell', legality='legal') is None
    assert rows('sell', legality='unknown') == 'Legality unknown'
    assert rows('sell', legality='illegal') == 'Illegal'
    black_market = {**STATION, 'blackMarket': 'Y'}
    assert rows('sell', legality='illegal', station=black_market) == 'Illegal, black market'
    assert rows('trade', legality='illegal', to_blackmarket='Y') == 'Illegal, black market'
    assert rows('market', legality='illegal') == 'Illegal'
    # One line above the table covers a whole unknown market.
    assert rows('market', legality='unknown') is None


def test_show_illegal_reruns_the_search_on_screen(isolated_shell, monkeypatch):  # noqa: F811
    _with_legality(isolated_shell, 10)

    async def scenario(user, shell, runners):
        await asyncio.sleep(0.3)
        user.find(marker='run-tool').click()
        await user.should_see(marker='progress-card')
        assert runners[0].request.global_values['legalityKnown'] is True
        result = {**RESULTS['sell'], 'summary': {'item': {'name': 'Gold'}, 'excluded': 3}}
        runners[0].result = GuiCommandResult('sell', ok=True, structured_result=result)
        await user.should_see('3 trades left out because they are illegal.')
        shell.session.draft.main_values['search'] = 'Silver'  # edited since
        user.find(marker='show-illegal').click()
        await user.should_see(marker='progress-card')
        values = runners[1].request.main_values
        assert (values['search'], values['allowIllegal']) == ('Gold', True)

    _drive(monkeypatch, scenario, tool='sell', search='Gold')


def test_route_sales_carry_their_legality(isolated_trade_env):  # noqa: F811, ARG001
    from tradedangerous import TradeORM
    from tradedangerous.db import legality

    tdb = TradeORM()
    try:
        legality.ensure_schema(tdb.engine)
        station, item = tdb.session.execute(
            legality.select(legality.Station.station_id, legality.Item.item_id).limit(1)
        ).one()
        legality.store(tdb.session, [legality.StationRules(
            station, datetime(2026, 1, 1, tzinfo=timezone.utc), (item,),
        )])
        hop = SimpleNamespace(
            destination_station=SimpleNamespace(station_id=station, black_market='Y'),
            cargo=SimpleNamespace(lines=[SimpleNamespace(item_id=item)]),
        )
        snapshot = {'routes': [_route(5)]}
        _add_route_legality(
            snapshot, SimpleNamespace(routes=[SimpleNamespace(hops=[hop])]),
            SimpleNamespace(excluded=2), tdb.session,
        )
    finally:
        tdb.close(final=True)
        tdb.engine.dispose()
    sale = snapshot['routes'][0]['stops'][1]['sell'][0]
    assert (sale['legality'], sale['black_market']) == ('illegal', 'Y')
    assert snapshot['excluded'] == 2


def test_an_illegal_sale_is_marked_on_the_route(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, _runners):
        route = _route(5000)
        route['stops'][1]['sell'] = [{
            **route['stops'][1]['sell'][0], 'legality': 'illegal', 'black_market': 'Y',
        }]
        shell.executions['run'] = ExecutionState(
            structured_result={'routes': [route], 'excluded': 1},
        )
        with user:
            await shell.select_tool('run')
        await user.should_see('Illegal here · has a black market')
        await user.should_see('1 trade left out because it is illegal.')

    _drive(monkeypatch, scenario, near='Sol')


# -- avoid lists -------------------------------------------------------------

def test_the_menu_uses_the_current_tools_own_avoid_list(
    isolated_shell, monkeypatch,  # noqa: F811
):
    async def scenario(user, shell, _runners):
        with user:
            _action(shell, Entity('station', 'Hub', 'Lave'), 'Add to avoid (Sell list)')()
        assert shell.store.drafts['sell'].advanced_values['avoid'] == 'Lave/Hub'
        assert 'run' not in shell.store.drafts or (
            'avoid' not in shell.store.drafts['run'].advanced_values
        )

    _drive(monkeypatch, scenario, tool='sell', search='Gold')


def test_names_are_split_at_lines_and_commas():
    assert split_names('Sol\n Lave/Hub , \nZaonce') == ['Sol', 'Lave/Hub', 'Zaonce']
    assert split_names(None) == []


# -- import page -------------------------------------------------------------

def test_choosing_a_source_shows_its_options(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, _runners):
        for source in IMPORT_SOURCES.values():
            user.find(marker=f'source-{source.source_id}').click()
            for option in source.options:
                await user.should_see(option.label)
            if source.note:
                await user.should_see(source.note)
        assert shell.session.draft.main_values['source'] == 'file'

    _drive(monkeypatch, scenario, tool='import')


def test_an_import_with_something_missing_does_not_start(
    isolated_shell, monkeypatch,  # noqa: F811
):
    async def scenario(user, shell, _runners):
        user.find('Start Import').click()
        await user.should_see('A .prices file or address needs: File or Address.')
        assert shell.job is None

    _drive(monkeypatch, scenario, tool='import', source='file')


def test_a_finished_import_is_dated_on_its_source(
    isolated_shell, monkeypatch,  # noqa: F811
):
    async def scenario(_user, shell, _runners):
        request = GuiCommandRequest('import', main_values={'source': 'journal'})
        shell.session.set_execution(status=ExecutionStatus.FAILED)
        shell._record_import(request)
        assert 'import_runs' not in shell.store.layout
        shell.session.set_execution(status=ExecutionStatus.SUCCEEDED)
        shell._record_import(request)
        assert shell._import_source_notes()['journal'].startswith('Last import: ')
        shell.store.layout['import_runs'] = {'journal': 'damaged'}
        assert 'journal' not in shell._import_source_notes()

    _drive(monkeypatch, scenario, tool='import')


# -- export and maintenance --------------------------------------------------

@pytest.fixture
def worker_env(isolated_trade_env, monkeypatch):  # noqa: F811
    monkeypatch.setenv('TD_DATA', str(isolated_trade_env['data_dir']))
    return isolated_trade_env


def test_export_writes_the_chosen_tables(worker_env):
    target = worker_env['export_dir']
    result = TdExecutor().execute(GuiCommandRequest('export', main_values={
        'path': f'"{target}"', 'tables': 'Category,Ship',
    }))
    assert result.ok, result.error_message
    assert {path.name for path in target.iterdir()} == {'Category.csv', 'Ship.csv'}
    assert [row['file'] for row in result.structured_result['rows']] == [
        'Category.csv', 'Ship.csv',
    ]
    assert result_summary('export', result.structured_result) == '2 files saved'


def test_export_explains_a_missing_folder(worker_env):
    result = TdExecutor().execute(GuiCommandRequest('export', main_values={
        'path': str(worker_env['export_dir'] / 'nowhere'),
    }))
    assert not result.ok
    assert 'not found' in result.error_message


def test_export_needs_a_table():
    assert TdExecutor().validate_request(
        GuiCommandRequest('export', main_values={'tables': ''})
    ) == ['Export needs at least one table.']
    assert 'StationItem' not in data_tools.export_tables({})


def test_export_offers_every_table_there_is():
    from tradedangerous.db.orm_models import Base
    assert {name for name, _, _ in data_tools.EXPORT_TABLES} == set(Base.metadata.tables)


def test_optimise_shrinks_the_file_and_keeps_the_data(worker_env):
    path = worker_env['data_dir'] / 'TradeDangerous.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE junk AS SELECT randomblob(1000000) AS x')
        db.execute('DROP TABLE junk')
        stations = db.execute('SELECT COUNT(*) FROM Station').fetchone()
    db.close()
    before = path.stat().st_size
    result = TdExecutor().execute(
        GuiCommandRequest('maintenance', main_values={'action': 'optimize'})
    )
    assert result.ok, result.error_message
    assert path.stat().st_size < before
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT COUNT(*) FROM Station').fetchone() == stations
    db.close()


def test_database_facts_cope_with_an_empty_database(worker_env, tmp_path):  # noqa: ARG001
    facts = {
        fact.label: fact.value
        for fact in data_tools.database_facts(make_engine_from_config())
    }
    assert facts['Contents'].endswith('stations')
    assert facts['Legality'] == 'Not known for any station'
    from sqlalchemy import create_engine
    empty = data_tools.database_facts(create_engine(f'sqlite:///{tmp_path / "new.db"}'))
    assert 'Run an import first' in next(
        fact.value for fact in empty if fact.label == 'Contents'
    )


def test_declining_a_rebuild_starts_nothing(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, _shell, runners):
        user.find(marker='run-tool').click()
        await user.should_see('Rebuild the database?')
        user.find(kind=ui.button, content='Cancel').click()
        await asyncio.sleep(0.1)
        assert not runners

    _drive(monkeypatch, scenario, tool='maintenance', action='rebuild')


def test_a_confirmed_rebuild_runs_and_reports(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, _shell, runners):
        user.find(marker='run-tool').click()
        await user.should_see('Rebuild the database?')
        user.find(kind=ui.button, content='Rebuild').click()
        await user.should_see(marker='progress-card')
        runners[0].result = GuiCommandResult(
            'maintenance', ok=True,
            structured_result={'rows': [{'step': 'Rebuild', 'result': 'All good'}]},
        )
        await user.should_see('All good')

    _drive(monkeypatch, scenario, tool='maintenance', action='rebuild')


def test_new_tools_have_summaries():
    assert form_summary('export', {'tables': 'Ship,Item'}) == (
        'Export · 2 tables · to the data folder'
    )
    assert form_summary('maintenance', {}) == 'Maintenance · optimise'
    assert form_summary('run', {'allowIllegal': True}).endswith('illegal goods too')
    assert TOOLS['trade'].label == 'Direct Trade'
