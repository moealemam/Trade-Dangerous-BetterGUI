"""Phase 4: following the game, background notifications, the Home page."""

# ruff: noqa: SLF001

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from nicegui import ui

from tradedangerous.guiapp.home_view import live_status_text
from tradedangerous.guiapp.live_journal import JournalTail, newest_journal
from tradedangerous.guiapp.result_history import ResultHistory
from tradedangerous.guiapp.session import ExecutionState, ExecutionStatus
from tradedangerous.guiapp.td_exec import GuiCommandRequest, GuiCommandResult

from .test_gui_phase1 import _drive
from .test_gui_smoke import isolated_shell  # noqa: F401


# -- a pretend journal folder --------------------------------------------------

def _line(event, **fields):
    return json.dumps({'timestamp': '2026-12-18T10:00:00Z', 'event': event, **fields})


class Folder:
    def __init__(self, path):
        self.path = path
        self.log = path / 'Journal.2026-12-18T100000.01.log'

    def write(self, *events, mode='a'):
        with self.log.open(mode, encoding='utf-8', newline='\n') as stream:
            for event in events:
                stream.write(event + '\n')

    def file(self, name, **data):
        (self.path / name).write_text(json.dumps(data), encoding='utf-8')


@pytest.fixture
def folder(tmp_path):
    return Folder(tmp_path)


SESSION = (
    _line('Commander', Name='Imamz'),
    _line('Music', MusicTrack='x'),
    _line('LoadGame', Commander='Imamz', ShipName='Hauler', Ship='type9',
          Credits=1000),
    _line('Loadout', CargoCapacity=256, Rebuy=5000, ShipName='Hauler'),
    _line('Location', StarSystem='Sol', Docked=True, StationName='Daedalus'),
)


def test_a_session_is_read_from_the_start(folder):
    folder.write(*SESSION)
    tail = JournalTail(folder.path)
    assert tail.poll() is True
    state = tail.state
    assert (state.commander, state.ship_name, state.credits) == ('Imamz', 'Hauler', 1000)
    assert (state.cargo_capacity, state.insurance) == (256, 5000)
    assert (state.system, state.station, state.docked) == ('Sol', 'Daedalus', True)
    assert state.game_running
    assert tail.poll() is False


def test_only_new_lines_are_read_and_half_lines_wait(folder):
    folder.write(*SESSION)
    tail = JournalTail(folder.path)
    tail.poll()
    full = _line('FSDJump', StarSystem='Lave', Docked=False)
    with folder.log.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write(full[:30])
    assert tail.poll() is False
    with folder.log.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write(full[30:] + '\n')
    assert tail.poll() is True
    assert (tail.state.system, tail.state.station, tail.state.docked) == ('Lave', None, False)


def test_docking_undocking_and_trading_follow_the_events(folder):
    folder.write(*SESSION)
    tail = JournalTail(folder.path)
    tail.poll()
    folder.write(_line('Undocked'))
    tail.poll()
    assert (tail.state.docked, tail.state.station) == (False, None)
    folder.write(
        _line('Docked', StationName='Burnell', StarSystem='Sol'),
        _line('MarketSell', TotalSale=500), _line('MarketBuy', TotalCost=200),
    )
    tail.poll()
    assert (tail.state.station, tail.state.credits) == ('Burnell', 1300)


def test_the_balance_and_hold_come_from_the_files_the_game_rewrites(folder):
    folder.write(*SESSION)
    folder.file('Status.json', Balance=9_000_000)
    folder.file('Cargo.json', Vessel='Ship', Inventory=[
        {'Name': 'gold', 'Name_Localised': 'Gold', 'Count': 10},
        {'Name': 'tritium', 'Count': 5},
        {'Name': 'junk', 'Count': 0},
    ])
    tail = JournalTail(folder.path)
    tail.poll()
    assert tail.state.credits == 9_000_000
    assert tail.state.cargo == {'Gold': 10, 'Tritium': 5}
    assert tail.state.cargo_used == 15
    # A ship in the hangar, not the one being flown, is not the hold.
    folder.file('Cargo.json', Vessel='SRV', Inventory=[{'Name': 'x', 'Count': 1}])
    (folder.path / 'Cargo.json').touch()
    tail.poll()
    assert tail.state.cargo == {'Gold': 10, 'Tritium': 5}


def test_a_new_journal_file_takes_over(folder, tmp_path):
    folder.write(*SESSION)
    tail = JournalTail(folder.path)
    tail.poll()
    newer = tmp_path / 'Journal.2026-12-18T120000.01.log'
    newer.write_text(_line('Location', StarSystem='Achenar', Docked=False) + '\n')
    assert newest_journal(tmp_path) == newer
    tail.poll()
    assert tail.state.system == 'Achenar'
    assert tail.state.journal == newer.name
    # Other files in the folder are not journals.
    (tmp_path / 'Journal.backup.log').write_text('x')
    assert newest_journal(tmp_path) == newer


def test_a_truncated_or_damaged_journal_does_not_break_following(folder):
    folder.write(*SESSION)
    tail = JournalTail(folder.path)
    tail.poll()
    folder.write('{"event":"Docked" broken', _line('Undocked'))
    tail.poll()
    assert tail.state.docked is False
    folder.write(_line('Location', StarSystem='Sol', Docked=False), mode='w')
    tail.poll()
    assert tail.state.system == 'Sol'


def test_an_empty_folder_is_simply_quiet(tmp_path):
    tail = JournalTail(tmp_path)
    assert tail.poll() is False
    assert tail.state.journal is None


def test_status_text():
    assert live_status_text(enabled=False, state=None, problem=None) == 'Off'
    assert live_status_text(enabled=True, state=None, problem='No folder') == 'No folder'
    assert live_status_text(enabled=True, state=None, problem=None).startswith('Looking')


# -- the page ------------------------------------------------------------------

def _live_shell(monkeypatch, folder, scenario, tool='home', **prefs):
    async def run(user, shell, runners):
        shell.store.journal_dir = str(folder.path)
        shell.store.layout.update(prefs)
        await scenario(user, shell, runners)

    _drive(monkeypatch, run, tool=tool)


def test_following_the_game_updates_where_you_are(isolated_shell, monkeypatch, folder):  # noqa: F811
    folder.write(*SESSION)

    async def scenario(user, shell, _runners):
        with user:
            await shell._poll_live()
        await asyncio.sleep(0.1)
        assert (shell.store.location_system, shell.store.location_station) == ('Sol', 'Daedalus')
        assert shell.session.global_state.credits == 1000
        assert shell.session.ship_state.capacity == 256
        assert shell.credits_input.value == '1000'
        assert 'td-live' in shell.location_chip.classes
        await user.should_see('Following the game')

        folder.write(_line('FSDJump', StarSystem='Lave', Docked=False))
        with user:
            await shell._poll_live()
        assert shell.store.location_system == 'Lave'
        await user.should_see('Lave')

    _live_shell(monkeypatch, folder, scenario, live_journal=True)


def test_it_does_nothing_unless_asked(isolated_shell, monkeypatch, folder):  # noqa: F811
    folder.write(*SESSION)

    async def scenario(_user, shell, _runners):
        await shell._poll_live()
        assert shell.live_state is None
        assert shell.store.location_system is None

    _live_shell(monkeypatch, folder, scenario)


def test_a_missing_journal_folder_is_explained(isolated_shell, monkeypatch, folder):  # noqa: F811
    async def scenario(user, shell, _runners):
        shell.store.journal_dir = str(folder.path / 'nowhere')
        with user:
            await shell._poll_live()
        assert shell.live_problem
        await user.should_see('does not exist')

    _live_shell(monkeypatch, folder, scenario, live_journal=True)


def test_turning_the_switch_on_starts_following(isolated_shell, monkeypatch, folder):  # noqa: F811
    folder.write(*SESSION)

    async def scenario(user, shell, _runners):
        user.find(marker='live-journal').elements.pop().value = True
        await asyncio.sleep(0.3)
        assert shell.store.layout['live_journal'] is True
        assert shell.store.location_system == 'Sol'

    _live_shell(monkeypatch, folder, scenario)


def test_home_acts_on_where_you_are(isolated_shell, monkeypatch, folder):  # noqa: F811
    folder.write(*SESSION)
    folder.file('Cargo.json', Vessel='Ship', Inventory=[
        {'Name': 'gold', 'Name_Localised': 'Gold', 'Count': 90},
    ])

    async def scenario(user, shell, runners):
        with user:
            await shell._poll_live()
        await user.should_see('Gold · 90 t')
        user.find(marker='sell-cargo').click()
        await user.should_see(marker='progress-card')
        values = runners[0].request.main_values
        assert (shell.session.selected_command, values['search'], values['near']) == (
            'sell', 'Gold', 'Sol',
        )
        runners[0].result = GuiCommandResult(
            'sell', ok=True, structured_result={'rows': [{'station': {}}]},
        )
        await user.should_see('Sell: 1 result found')
        with user:
            await shell.select_tool('home')
        await user.should_see(marker='recent-search')
        user.find(kind=ui.button, content='Sell').elements  # the tab, still there

    _live_shell(monkeypatch, folder, scenario, live_journal=True)


def test_home_without_a_location_says_so(isolated_shell, monkeypatch, folder):  # noqa: F811
    async def scenario(user, _shell, runners):
        near = user.find(marker='near-me').elements.pop()
        best = user.find(marker='best-route').elements.pop()
        assert not near.enabled and not best.enabled
        await user.should_see('Searches you make appear here.')
        assert not runners

    _live_shell(monkeypatch, folder, scenario)


def test_best_route_from_here_fills_the_start_and_runs(isolated_shell, monkeypatch, folder):  # noqa: F811
    async def scenario(user, shell, runners):
        shell.store.location_system, shell.store.location_station = 'Sol', 'Daedalus'
        shell.capacity_input.value = '10'
        shell.credits_input.value = '1000'
        shell.jump_range_full_input.value = '12'
        with user:
            await shell.route_from_here()
        await user.should_see(marker='progress-card')
        values = runners[0].request.main_values
        assert values['starting'] == 'Sol/Daedalus'
        assert shell.session.selected_command == 'run'

    _live_shell(monkeypatch, folder, scenario)


def test_recent_searches_reopen_the_result(isolated_shell, monkeypatch, folder):  # noqa: F811
    async def scenario(user, shell, _runners):
        old = ExecutionState(status=ExecutionStatus.SUCCEEDED, structured_result={'rows': [{}]})
        new = ExecutionState(status=ExecutionStatus.SUCCEEDED, structured_result={'rows': [{}]})
        shell.history.add(GuiCommandRequest('market', main_values={'origin': 'A/B'}), old)
        shell.history.add(GuiCommandRequest('market', main_values={'origin': 'C/D'}), new)
        shell.executions['market'] = new
        search = shell.history.searches('market')[0]
        with user:
            await shell.open_past_search('market', search)
        assert shell.session.selected_command == 'market'
        assert shell.executions['market'] is old

    _live_shell(monkeypatch, folder, scenario)


def test_recent_searches_are_newest_first_across_tools():
    history = ResultHistory()
    for command, near in (('local', 'A'), ('sell', 'B'), ('local', 'C')):
        history.add(
            GuiCommandRequest(command, main_values={'near': near}),
            ExecutionState(structured_result={'rows': [{}]}),
        )
    assert [(c, s.params.main_values['near']) for c, s in history.recent(2)] == [
        ('local', 'C'), ('sell', 'B'),
    ]


# -- telling you a job is done ----------------------------------------------------

def _capture(monkeypatch):
    sent = []
    monkeypatch.setattr(
        ui, 'run_javascript', lambda script, **_kw: sent.append(script),
    )
    return sent


@pytest.mark.parametrize(('elapsed', 'forced'), [(2.0, 'false'), (40.0, 'true')])
def test_long_jobs_ask_for_a_notice_whatever_the_focus(
    isolated_shell, monkeypatch, elapsed, forced,  # noqa: F811
):
    async def scenario(_user, shell, _runners):
        sent = _capture(monkeypatch)
        shell._notify_desktop(
            'local', ExecutionState(status=ExecutionStatus.SUCCEEDED),
            '12 systems found', elapsed,
        )
        assert len(sent) == 1
        assert f'"force": {forced}' in sent[0]
        assert 'Local finished' in sent[0] and '12 systems found' in sent[0]
        assert '"sound": false' in sent[0]

    _drive(monkeypatch, scenario, tool='local', near='Sol')


def test_failures_say_so_and_cancelling_is_silent(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(_user, shell, _runners):
        sent = _capture(monkeypatch)
        shell._notify_desktop(
            'local', ExecutionState(
                status=ExecutionStatus.FAILED, error_message='No database',
            ), None, 60.0,
        )
        assert 'Local failed' in sent[0] and 'No database' in sent[0]
        sent.clear()
        shell._notify_desktop(
            'local', ExecutionState(status=ExecutionStatus.CANCELLED), None, 60.0,
        )
        assert sent == []

    _drive(monkeypatch, scenario, tool='local', near='Sol')


def test_the_settings_can_turn_notices_off_and_the_sound_on(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(_user, shell, _runners):
        sent = _capture(monkeypatch)
        shell.set_pref('notify_done', False)
        shell._notify_desktop('local', ExecutionState(status=ExecutionStatus.SUCCEEDED), 'x', 99)
        assert sent == []
        shell.set_pref('notify_done', True)
        shell.set_pref('sound_done', True)
        shell._notify_desktop('local', ExecutionState(status=ExecutionStatus.SUCCEEDED), 'x', 99)
        assert '"sound": true' in sent[0]

    _drive(monkeypatch, scenario, tool='local', near='Sol')


def test_a_finished_search_notifies_through_the_real_path(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, runners):
        sent = _capture(monkeypatch)
        user.find(marker='run-tool').click()
        await user.should_see(marker='progress-card')
        runners[0].result = GuiCommandResult(
            'local', ok=True, structured_result={'rows': [{'system': 'Sol', 'stations': []}]},
        )
        await user.should_see('Local: 1 system found')
        assert any('Local finished' in script for script in sent)

    _drive(monkeypatch, scenario, tool='local', near='Sol')


def test_every_notice_script_is_valid_javascript():
    import shutil
    import subprocess
    from tradedangerous.guiapp.desktop_notify import NOTIFY_JS
    node = shutil.which('node')
    if node is None:
        pytest.skip('node is not installed')
    script = NOTIFY_JS.replace('ARGS', '{"title":"a","body":"b","force":true,"sound":false}')
    subprocess.run([node, '--check', '-'], input=f'function f(){{return {script}}}', text=True, check=True)
