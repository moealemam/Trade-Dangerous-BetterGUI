"""Phase 1 GUI behaviour: filters, feedback, progress, navigation, windows."""

# ruff: noqa: SLF001

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from nicegui import ui
from nicegui.testing.user_simulation import user_simulation

import tradedangerous.guiapp.shell as shell_module
from tradedangerous.guiapp import feedback, window_state
from tradedangerous.guiapp.feedback import FeedbackCenter, explain_failure
from tradedangerous.guiapp.job import Job, duration_text
from tradedangerous.guiapp.profiles import CommandDraft, GuiStore
from tradedangerous.guiapp.shell import AppShell
from tradedangerous.guiapp.td_exec import (
    GuiCommandRequest, GuiCommandResult, ProgressReporter, TdCommandProcess,
)
from tradedangerous.guiapp.tools import TOOLS
from tradedangerous.guiapp.tools.summary import form_summary, result_summary
from tradedangerous.misc import progress
from tradedangerous.misc.progress import ProgressEvent

from .test_gui_smoke import _store, isolated_shell  # noqa: F401


# -- saved drafts and location ----------------------------------------------

def test_supply_and_demand_move_to_runs_main_form():
    store = GuiStore.default()
    store.drafts['run'] = CommandDraft(
        main_values={'demand': 7},
        advanced_values={'supply': 500, 'demand': 900, 'limit': 3},
    )
    loaded = GuiStore.from_dict(store.to_dict())
    draft = loaded.drafts['run']
    # The visible value wins, and nothing hidden is left to override it.
    assert draft.main_values == {'supply': 500, 'demand': 7}
    assert draft.advanced_values == {'limit': 3}


def test_location_fills_only_empty_or_unchanged_starting_points(isolated_shell):  # noqa: F811
    store = _store('run')
    store.drafts['nav'] = CommandDraft(main_values={'starting': 'Lave'})
    shell = AppShell(store)
    shell._store_location('Sol', 'Abraham Lincoln')

    run = store.drafts['run'].main_values
    assert run['starting'] == 'Sol/Abraham Lincoln'
    assert store.drafts['nav'].main_values['starting'] == 'Lave'
    assert store.drafts['sell'].main_values['near'] == 'Sol'
    assert 'near' not in store.get_or_create_draft('olddata').main_values

    store.drafts['buy'].main_values.pop('near')
    shell._store_location('Achenar', None)
    assert run['starting'] == 'Achenar'
    assert 'startStation' not in run
    assert GuiStore.from_dict(store.to_dict()).location_system == 'Achenar'


# -- failures ----------------------------------------------------------------

@pytest.mark.parametrize(
    ('error_type', 'text', 'fix', 'empty'),
    [
        ('NoProfitableTrades', 'Error: none', 'loosen', True),
        ('NoReachableRoute', 'none', 'loosen', True),
        ('NoDataError', 'Error: no rows\nPossible causes:\n- x', 'loosen', True),
        (
            'NoDataError',
            'Error: There is no trading data for ANY station in the local',
            'import', False,
        ),
        ('MissingDB', 'no database', 'import', False),
        ('InvalidForm', 'Run requires Capacity.', 'ship', False),
        ('InvalidForm', 'Market requires Station.', 'edit', False),
        ('AmbiguousSystem', 'two matches', 'edit', False),
        ('OperationalError', '(sqlite3) database is locked', 'none', False),
        ('KeyError', "'x'", 'none', False),
    ],
)
def test_failures_get_a_fix(error_type, text, fix, empty):
    failure = explain_failure(error_type, text)
    assert (failure.fix, failure.empty) == (fix, empty)
    assert failure.message
    assert 'Possible causes' not in failure.detail


@pytest.mark.parametrize('text', [
    "unknown system: 'Lavee'", 'Unrecognized item: Lavee',
])
def test_unknown_names_are_picked_out(text):
    assert explain_failure('CommandLineError', text).unknown_name == 'Lavee'


def test_sql_dumps_are_not_shown():
    detail = explain_failure(
        'OperationalError', 'too many SQL variables\n[SQL: SELECT ?,?,?]',
    ).detail
    assert detail == 'too many SQL variables'


# -- progress ----------------------------------------------------------------

@pytest.fixture
def observed():
    events: list[ProgressEvent] = []
    progress.set_observer(events.append)
    yield events
    progress.set_observer(None)


def test_planner_progress_reaches_an_observer(observed):
    # show=False is what the planner passes without --progress.
    bar = progress.Progress(max_value=4, label='Planning route', show=False)
    task = bar.open_subtask('Stations', 10)
    bar.update_task(task, advance=5)
    assert (observed[-1].detail_value, observed[-1].detail_total) == (5, 10)
    bar.close_subtask(task)
    bar.increment(1, description='Hop 1')
    assert observed[-1] == ProgressEvent('Hop 1', value=1, total=4)
    bar.increment(9)
    assert observed[-1].total == 10  # never reads as more than all of it
    bar.clear()


def test_without_an_observer_a_hidden_bar_does_nothing():
    bar = progress.Progress(max_value=4, show=False)
    bar.increment(1)
    assert bar.open_subtask('x', 2) is None
    bar.clear()


def test_progress_is_throttled_but_new_steps_are_not(monkeypatch):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(
        'tradedangerous.guiapp.td_exec.time.monotonic', lambda: clock.now,
    )
    sent = []
    report = ProgressReporter(sent.append)
    for value in range(50):
        report(ProgressEvent('Scan', value=value))
    assert len(sent) == 1
    report(ProgressEvent('Rank'))
    assert sent[-1].label == 'Rank'
    clock.now += 0.2
    report(ProgressEvent('Rank', value=9))
    assert sent[-1].value == 9


def test_worker_progress_and_result_share_the_pipe():
    runner = TdCommandProcess(GuiCommandRequest(command='run'))
    result = GuiCommandResult(command='run', ok=True)
    runner._process = MagicMock()
    for message in (
        ProgressEvent('A'), ProgressEvent('B', value=2, total=4), result,
    ):
        runner._child_conn.send(message)
    assert runner.poll_result() == result
    assert runner.progress.label == 'B'
    assert runner.poll_result() is None
    runner.close()


def test_a_terminated_worker_reports_cancelled():
    runner = TdCommandProcess(GuiCommandRequest(command='run'))
    runner._process = MagicMock()
    runner._process.is_alive.side_effect = [True, False]
    runner.terminate('Run was cancelled.')
    result = runner.poll_result()
    assert result.cancelled
    assert not result.ok
    runner.close()


def test_job_arithmetic(monkeypatch):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(
        'tradedangerous.guiapp.job.time.monotonic', lambda: clock.now,
    )
    job = Job('run', started=0.0)
    assert job.fraction is None
    job.update(ProgressEvent('Hops', 0, 4))
    clock.now = 10
    # The planner rewords its label as it goes; that isn't a new step.
    job.update(ProgressEvent('Best +5', 1, 4))
    job.update(ProgressEvent('Hops', 1, 4, 'Stations', 5, 10))
    assert job.fraction == pytest.approx(1.5 / 4)
    assert job.phase == 'Hops · 1 of 4'
    assert job.detail == 'Stations · 5 of 10'
    assert job.remaining() == pytest.approx(30)
    assert duration_text(3725) == '1h 02m'


# -- summaries ---------------------------------------------------------------

def test_summaries():
    assert form_summary(
        'run', {'starting': 'Sol', 'hops': 4, 'supply': 500},
    ) == 'Run · from Sol · 4 hops · supply ≥ 500'
    assert form_summary('run', {}) == 'Run · from anywhere'
    assert result_summary(
        'run', {'routes': [{'total_profit': 1_240_000}, {'total_profit': 5}]},
    ) == '2 routes found · best +1.24M cr'
    assert result_summary('run', {'routes': []}) is None
    assert result_summary('buy', {'rows': [{}]}) == '1 result found'
    assert result_summary('market', {'rows': [{}, {}]}) == '2 commodities found'
    assert result_summary('local', None) is None


# -- window memory -----------------------------------------------------------

def _screen(x, y, width, height):
    return SimpleNamespace(x=x, y=y, width=width, height=height)


LANDSCAPE = _screen(0, 0, 1920, 1080)
PORTRAIT = _screen(1920, 0, 1080, 1920)


def test_first_window_suits_the_screens_shape():
    assert window_state.choose_geometry([PORTRAIT], {}) == {
        'width': 1080, 'height': 1840,
    }
    assert window_state.choose_geometry([LANDSCAPE], {}) == {
        'width': 1550, 'height': 1000,
    }
    assert window_state.choose_geometry([], {}) == {}


def test_window_is_remembered_per_monitor():
    screens = [LANDSCAPE, PORTRAIT]
    on_portrait = {'x': 1930, 'y': 0, 'width': 1000, 'height': 1700}
    on_landscape = {'x': 10, 'y': 10, 'width': 1400, 'height': 900}
    saved = window_state.record_geometry(screens, {}, on_landscape)
    saved = window_state.record_geometry(screens, saved, on_portrait)
    assert window_state.choose_geometry(screens, saved) == on_portrait
    # Unplug the portrait monitor: fall back to the other one's own place.
    assert window_state.choose_geometry([LANDSCAPE], saved) == on_landscape


def test_minimised_window_is_not_remembered():
    minimised = {'x': -32000, 'y': -32000, 'width': 800, 'height': 600}
    assert window_state.record_geometry([LANDSCAPE], {}, minimised) is None


class _Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


def test_window_memory_stays_out_of_closing():
    # Reading the window's position from a closing handler hangs the window.
    window = MagicMock()
    window.events.moved = window.events.resized = _Event()
    window.events.closing = window.events.closed = closing = _Event()
    window_state.remember_window(window, MagicMock())
    assert closing.handlers == []


# -- the page ----------------------------------------------------------------

class _FakeRunner:
    """Stands in for the worker process; finishes when told to."""

    def __init__(self, request):
        self.command = request.command
        self.request = request
        self.pid = 1
        self.progress = ProgressEvent('Planning route', 2, 4)
        self.result = None

    def poll_result(self):
        return self.result

    def terminate(self, message):
        self.result = GuiCommandResult(
            command=self.command, ok=False, error_message=message,
            cancelled=True,
        )

    def close(self):
        pass


def _drive(monkeypatch, scenario, tool='local', **values):
    """Run ``scenario(user, shell, runners)`` against a real page."""
    runners = []

    def launch(request):
        runners.append(_FakeRunner(request))
        return runners[-1]

    monkeypatch.setattr(
        shell_module, 'TdCommandProcess', SimpleNamespace(launch=launch),
    )
    shells = []

    def root() -> None:
        store = _store(tool)
        store.get_or_create_draft(tool).main_values.update(values)
        shells.append(AppShell(store))
        shells[-1].build()

    async def run() -> None:
        async with user_simulation(root) as user:
            await user.open('/')
            await scenario(user, shells[-1], runners)

    asyncio.run(run())


def test_min_supply_and_demand_are_on_the_main_form(
    isolated_shell, monkeypatch,  # noqa: F811
):
    async def scenario(user, shell, _runners):
        for label in ('Min supply', 'Min demand'):
            field = user.find(kind=ui.number, content=label).elements.pop()
            ancestors = list(field.ancestors())
            assert not any(isinstance(a, ui.expansion) for a in ancestors)
            field.value = 250
        assert shell.session.draft.main_values['supply'] == 250
        assert shell.session.draft.main_values['demand'] == 250

    _drive(monkeypatch, scenario, tool='run')


def test_search_shows_progress_then_results(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, runners):
        user.find(marker='run-tool').click()
        await user.should_see(marker='progress-card')
        await user.should_see('Planning route · 2 of 4 · 50%')
        # Narrow layouts fold the form into its summary while searching.
        assert 'local' in shell.folded
        assert 'td-folded' in shell.page.classes

        # Other tools stay usable, and the search carries on.
        user.find(marker='tab-market').click()
        await user.should_see('Market Station')
        await user.should_not_see(marker='progress-card')
        runners[0].result = GuiCommandResult(
            command='local', ok=True, raw_output='text',
            structured_result={'rows': [{'system': 'Sol', 'stations': []}]},
        )
        await user.should_see('Local: 1 system found')
        assert shell.job is None
        user.find(kind=ui.button, content='View').click()
        await user.should_see('Local Search')
        await user.should_see('Copy Results')

    _drive(monkeypatch, scenario, near='Sol')


def test_cancelling_is_not_an_error(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, _runners):
        user.find(marker='run-tool').click()
        await user.should_see(marker='progress-card')
        user.find(marker='cancel-job').click()
        await user.should_see('Local cancelled')
        assert shell.last_error_command is None
        assert 'local' not in shell.folded

    _drive(monkeypatch, scenario, near='Sol')


def test_empty_result_offers_to_loosen_filters(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, runners):
        user.find(marker='run-tool').click()
        await user.should_see(marker='progress-card')
        runners[0].result = GuiCommandResult(
            command='local', ok=False, error_message='Error: none',
            error_type='NoDataError',
        )
        await user.should_see('Local: nothing matched your search')
        await user.should_see('Loosen filters')
        assert shell.last_error_command is None

    _drive(monkeypatch, scenario, near='Sol')


def test_misspelt_system_can_be_corrected_in_one_click(
    isolated_shell, monkeypatch,  # noqa: F811
):
    isolated_shell.suggest_systems.side_effect = lambda text, limit=10: (
        [SimpleNamespace(value='Lave', label='Lave')]
        if 'lave'.startswith(text.casefold()) else []
    )

    async def scenario(user, shell, runners):
        user.find(marker='run-tool').click()
        await user.should_see(marker='progress-card')
        runners[0].result = GuiCommandResult(
            command='local', ok=False,
            error_message="unknown system: 'Lavee'",
            error_type='UnknownSystem', diagnostics_output='trace',
        )
        await user.should_see('Use Lave')
        await user.should_see(marker='last-error')
        user.find('Use Lave').click()
        await asyncio.sleep(0.1)
        assert shell.store.drafts['local'].main_values['near'] == 'Lave'

    _drive(monkeypatch, scenario, near='Lavee')


def test_missing_field_is_marked_in_place(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, runners):
        user.find(marker='run-tool').click()
        await asyncio.sleep(0.1)
        near = user.find(kind=ui.input, content='Near').elements.pop()
        assert near.props['error-message'] == 'Local requires Near.'
        assert not runners
        assert not shell.feedback.history
        near.value = 'Sol'
        await asyncio.sleep(0.1)
        assert 'error' not in near.props

    _drive(monkeypatch, scenario)


def test_keyboard_shortcuts(isolated_shell, monkeypatch):  # noqa: F811
    async def scenario(user, shell, _runners):
        async def press(name, value=None):
            with user:
                await shell._on_page_key(
                    SimpleNamespace(args={'name': name, 'value': value})
                )

        await press('tool', 1)
        assert shell.session.selected_command == 'home'
        await press('tool', 2)
        assert shell.session.selected_command == 'run'
        await press('path', '/tool/local')
        assert shell.session.selected_command == 'local'
        await press('path', '/tool/nonsense')
        assert shell.session.selected_command == 'local'
        await press('run')
        await user.should_see(marker='progress-card')
        await press('cancel')
        await user.should_see('Local cancelled')

    _drive(monkeypatch, scenario, near='Sol')


def test_repeated_messages_are_merged_and_kept():
    async def scenario() -> None:
        centers = []

        def root() -> None:
            centers.append(FeedbackCenter())
            centers[0].build_bell()
            centers[0].build_host()
            for _ in range(3):
                feedback.warning('Careful')

        async with user_simulation(root) as user:
            await user.open('/')
            await user.should_see('Careful (×3)')
            center = centers[0]
            assert [n.count for n in center.history] == [3]
            center._dismiss(center.history[0])
            assert len(center.history) == 1

    asyncio.run(scenario())


def test_every_tool_with_results_has_an_action():
    for tool in TOOLS.values():
        if not tool.input_only:
            assert tool.action_label != 'Run', tool.tool_id
