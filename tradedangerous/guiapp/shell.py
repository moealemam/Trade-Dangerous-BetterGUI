"""Top-level NiceGUI shell for the new Trade Dangerous GUI."""

from __future__ import annotations

import asyncio
import difflib
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from nicegui import ui

from .profiles import GuiStore, save_gui_store
# Workspace classes stay importable from this module for callers and tests
# that reach them through the shell (the factories live in tools.workspaces).
from .run_view import RunWorkspace  # noqa: F401
from .import_runtime import (
    begin_import_stop_confirmation,
    build_import_request,
    cancel_import_stop_confirmation,
    consume_one_shot_import_flags,
    is_import_running,
    request_import_stop,
    run_import_execution,
)
from .import_sources import import_problems, selected_source
from .import_view import ImportWorkspace
from .desktop_notify import NOTIFY_JS as _NOTIFY_JS
from .journal_import import read_journal_facts
from .live_journal import JournalTail, LiveState
from .home_view import live_status_text
from .run_checklist import RunChecklist
from .checklist_store import store_checklist
from .data_tools import coverage_text
from . import presets, wizard
from .accessibility import A11Y_SCRIPT, build_skip_links
from .cli_help import command_text, option_help
from .entities import Entity
from . import native_bridge
from . import feedback
from .feedback import Action, Failure, FeedbackCenter, explain_failure
from .form_errors import clear_form_errors, show_form_errors
from .job import Job
from .wizard import FirstRouteDialog, GuideDialog
from .layout import (
    EntityMenu,
    JobView,
    ToolExtras,
    ToolNavigation,
    build_header,
    fill_location_sheet,
    render_results_pane,
    shortcut_tools,
)
from .result_history import PastSearch, ResultHistory
from .result_table import ColumnChoice
from .session import ExecutionState, ExecutionStatus, SessionState
from .td_exec import GuiCommandRequest, TdCommandProcess, TdExecutor
from .gui_search import GuiSearchDatabaseError, get_gui_search_service
from .tools import TOOLS, get_tool, is_input_only, tool_label, tool_options
from .tools.summary import form_summary, result_summary
from .tools.search_adapters import (
    SEARCH_DATABASE_ERROR_MESSAGES as _SEARCH_DATABASE_ERROR_MESSAGES,
    notify_search_database_state_changed as _notify_search_database_state_changed,
    safe_gui_search as _safe_gui_search,
    safe_resolve_system as _safe_resolve_system,
    safe_suggest_buy_search as _safe_suggest_buy_search,
    safe_suggest_items as _safe_suggest_items,
    safe_suggest_run_avoid as _safe_suggest_run_avoid,
    safe_suggest_stations as _safe_suggest_stations,
    safe_suggest_systems as _safe_suggest_systems,
)
from tradedangerous import TradeException
from tradedangerous.tradeenv import TradeEnv
from tradedangerous.tradegame import journal_path
from tradedangerous.db.legality import Coverage
from tradedangerous.misc.progress import ProgressEvent

# Enter runs the form, Esc cancels, Ctrl (or Alt, for browsers that keep
# Ctrl+number to themselves) plus 1-9 switches tool. Open dialogs and menus keep
# their own keys. Back and forward move between tools.
_PAGE_SCRIPT = """
(() => {
  const send = (name, value) => emitEvent('td_key', {name, value});
  window.addEventListener('keydown', (e) => {
    if (document.querySelector('.q-dialog, .q-menu')) return;
    if (e.key === 'Escape') { send('cancel'); return; }
    if (e.ctrlKey !== e.altKey && !e.shiftKey && /^[1-9]$/.test(e.key)) {
      e.preventDefault();
      send('tool', Number(e.key));
      return;
    }
    const t = e.target;
    if (e.key === 'Enter' && !e.repeat && t.tagName === 'INPUT'
        && t.type !== 'checkbox' && t.closest('.td-form-body')
        && !t.closest('.q-select')) {
      send('run');
    }
  });
  window.addEventListener('popstate', () => send('path', location.pathname));
})();
"""

# {tool_id: label} for every registered tool, in navigation order.
COMMAND_OPTIONS: dict[str, str] = tool_options()

__all__ = [
    'AppShell',
    'COMMAND_OPTIONS',
    '_SEARCH_DATABASE_ERROR_MESSAGES',
    '_notify_search_database_state_changed',
    '_safe_gui_search',
    '_safe_resolve_system',
    '_safe_suggest_buy_search',
    '_safe_suggest_items',
    '_safe_suggest_run_avoid',
    '_safe_suggest_stations',
    '_safe_suggest_systems',
]


LONG_JOB_SECONDS = 15.0
LIVE_POLL_SECONDS = 2.0


class AppShell:
    """Own the long-lived widgets and coordinate session/store updates."""

    # Widgets exist only once build() has run; until then updates are no-ops.
    feedback: FeedbackCenter | None = None
    job_view: JobView | None = None
    job: Job | None = None
    active_command_process: TdCommandProcess | None = None
    page: Any = None
    form_host: Any = None
    results_host: Any = None
    run_button: Any = None
    summary_label: Any = None
    ship_chip: Any = None
    location_chip: Any = None
    ship_sheet: Any = None
    location_sheet: Any = None
    location_body: Any = None
    show_diagnostics = False
    # Whether any station's prohibited goods are known; None until asked.
    legality_known: bool | None = None
    legality_switch: Any = None
    legality_text = ''
    price_age_text = ''
    price_age_stale = False
    live_state: LiveState | None = None
    live_problem: str | None = None
    _live_tail: JournalTail | None = None
    _live_folder: str | None = None
    # The results pane's note that the form has moved on, if there is one.
    other_search: Any = None
    _push_url = True

    def __init__(
        self,
        store: GuiStore,
        *,
        window_close_state: Any | None = None,
    ) -> None:
        
        self.store = store
        self.window_close_state = window_close_state
        self.session = SessionState.from_store(store)
        if self.store.data_mode is None:
            self.session.set_command(self.store, 'import')
        self.executor = TdExecutor()
        self.search_service = get_gui_search_service()
        self.search_database_error: GuiSearchDatabaseError | None = None
        self.search_database_state_listener: Callable[[], None] | None = None
        self.active_command_process: TdCommandProcess | None = None
        self.active_command_task: asyncio.Task | None = None
        
        # Each tool's latest result, so switching tools never loses one.
        self.executions: dict[str, ExecutionState] = {}
        self.history = ResultHistory()
        # What the running search was asked, to keep with its result.
        self.running_request: GuiCommandRequest | None = None
        self.entity_menu = EntityMenu(self)
        self.tool_extras = ToolExtras(self)
        # Where Browse has been, most recent last, for its Back button.
        self.browse_trail: list[dict[str, Any]] = []
        # Tools whose form is folded into the summary bar (narrow layouts).
        self.folded: set[str] = set()
        self.last_error_command: str | None = None

        self.command_select = None
        self.profile_select = None
        self.ship_name_input = None
        self.commander_name_input = None
        self.credits_input = None
        self.max_data_age_input = None
        self.capacity_input = None
        self.reserved_capacity_input = None
        self.insurance_input = None
        self.effective_capacity_label = None
        self.jump_range_full_input = None
        self.jump_range_empty_input = None
        self.workspace_host = None
        self.root_container = None
        self.body_query = None
        self.command_switch_dialog = None
        self.command_switch_message = None
        self.search_database_error_label = None
        # GUI-native Run checklist stepper; its persistent dialog is built once
        # in build() so a results-pane refresh never destroys it.
        self.run_checklist = RunChecklist()
    
    def build(self) -> None:
        # Themes are pure CSS overrides loaded once into the page head; runtime
        # theme switching only swaps classes on the body and root container.
        ui.add_head_html(
            '<style>\n'
            'html, body {\n'
            '    margin: 0;\n'
            '    height: 100%;\n'
            '    overflow: hidden;\n'
            '}\n'
            f'{self._theme_css_text()}\n'
            '</style>'
        )
        
        ui.add_body_html(f'<script>{_PAGE_SCRIPT}{A11Y_SCRIPT}</script>')
        ui.on('td_key', self._on_page_key)

        self._build_command_switch_dialog()
        self.run_checklist.build()
        self.entity_menu.build()
        self.feedback = FeedbackCenter()
        self.job_view = JobView(self)
        self.command_select = ToolNavigation(
            self.session.selected_command, self.select_tool,
        )
        self.body_query = ui.query('body')
        self.root_container = ui.element('div').classes(
            'td-app td-theme-default'
        )
        with self.root_container:
            build_skip_links()
            build_header(self)
            self.job_view.build_top_bar()
            self.search_database_error_label = ui.label('').classes(
                'td-banner text-sm text-warning whitespace-pre-wrap'
            )
            self.search_database_error_label.set_visibility(False)
            self.command_select.build_tabs()
            with ui.element('div').classes('td-body'):
                self.command_select.build_rail()
                self._build_page()
            self.job_view.build_status_bar()
            self.feedback.build_host()

        self._apply_theme()
        self._refresh_ui()
        ui.timer(0.1, self._load_data_age, once=True)
        if wizard.needs_guide(self.store) or wizard.needs_route_step(self.store):
            ui.timer(0.4, self.start_guide, once=True)
        ui.timer(0.5, self._poll_live, once=True)
        ui.timer(LIVE_POLL_SECONDS, self._poll_live)
        # Keep "3h old" honest while the window stays open.
        ui.timer(600, self._load_data_age, immediate=False)

    def _build_page(self) -> None:
        with ui.element('main').classes('td-page') as self.page:
            with ui.element('section').classes('td-form-pane').props(
                'id=td-form aria-label="Form"'
            ):
                self.form_host = ui.column().classes('td-form-body gap-3')
            with ui.element('div').classes('td-action-bar'):
                self.summary_label = ui.label('').classes('td-summary')
                ui.button(
                    'Edit', icon='edit', on_click=self.unfold_form,
                ).props('flat dense no-caps').classes('td-edit').mark('edit-form')
                self.tool_extras.build()
                self.run_button = ui.button(
                    'Run', on_click=self._on_run_button,
                ).props('no-caps').classes('td-run').mark('run-tool')
            with ui.element('section').classes('td-results-pane').props(
                'id=td-results'
            ):
                self.results_host = ui.column().classes('w-full gap-3')

    @staticmethod
    def _theme_css_text() -> str:
        return Path(__file__).with_name('themes.css').read_text(
            encoding='utf-8',
        )
    
    def _apply_theme(self) -> None:
        theme_class = f'td-theme-{self._selected_theme()}'
        
        if self.root_container is not None:
            self.root_container.classes(
                remove='td-theme-default td-theme-elite',
            )
            self.root_container.classes(
                add=theme_class,
            )
        
        if self.body_query is not None:
            self.body_query.classes(
                remove='td-theme-default td-theme-elite',
            )
            self.body_query.classes(
                add=theme_class,
            )
    
    def _build_command_switch_dialog(self) -> None:
        self.command_switch_dialog = ui.dialog().props('persistent')
        with self.command_switch_dialog, ui.card().style(
            'width: min(30rem, 95vw); max-width: 95vw;'
        ).classes('gap-3'):
            ui.label('Stop running command?').classes('text-lg')
            self.command_switch_message = ui.label('').classes(
                'whitespace-pre-wrap'
            )
            with ui.row().classes('w-full justify-end gap-2'):
                ui.button(
                    'Let It Finish',
                    on_click=lambda: self.command_switch_dialog.submit(False),
                )
                ui.button(
                    'Switch and Stop',
                    on_click=lambda: self.command_switch_dialog.submit(True),
                ).props('color=negative')
    
    @staticmethod
    def _command_label(command: str | None) -> str:
        return tool_label(command)
    
    def _has_pending_command_process(self) -> bool:
        return self.active_command_process is not None
    
    def _mark_window_close_worker(
        self,
        *,
        kind: str,
        command: str,
        pid: int | None,
    ) -> None:
        if self.window_close_state is None:
            return
        self.window_close_state.mark_running(
            kind=kind,
            command=command,
            pid=pid,
        )
    
    def _clear_window_close_worker(self) -> None:
        if self.window_close_state is None:
            return
        self.window_close_state.clear()
    
    def _switch_command(self, command: str) -> None:
        self.session.set_command(self.store, command)
        save_gui_store(self.store)
        self._refresh_ui()
        if self.page is not None and self._push_url:
            ui.navigate.history.push(f'/tool/{command}')

    async def select_tool(self, tool_id: str) -> None:
        """Open a tool, as the navigation buttons do."""
        await self._on_command_changed(SimpleNamespace(value=tool_id))

    async def open_import(self, source: str | None = None) -> None:
        """Open Import, at a given source or wherever prices come from."""
        values = self.store.get_or_create_draft('import').main_values
        if source is not None:
            values['source'] = source
        elif values.get('source') == 'legality':
            # Every other way here is about prices being missing or old.
            del values['source']
        if self.session.selected_command == 'import':
            self.import_workspace = None
            self._refresh_ui()
        await self.select_tool('import')

    async def open_legality_import(self) -> None:
        await self.open_import('legality')

    async def _on_page_key(self, event: Any) -> None:
        """Keyboard shortcuts and browser back/forward, from the page script."""
        name, value = event.args['name'], event.args.get('value')
        if name == 'run':
            if self.job is None and not is_input_only(
                self.session.selected_command
            ):
                await self._on_execute_command()
        elif name == 'cancel':
            self.cancel_job()
        elif name == 'tool':
            tools = shortcut_tools()
            if 1 <= int(value) <= len(tools):
                await self.select_tool(tools[int(value) - 1])
        elif name == 'path':
            tool_id = str(value).removeprefix('/tool/')
            if tool_id in TOOLS:
                # The browser already moved; don't add another history entry.
                self._push_url = False
                try:
                    await self.select_tool(tool_id)
                finally:
                    self._push_url = True

    def _restore_command_selection(self) -> None:
        self._refreshing_ui = True
        # Ordinary commands no longer run inside NiceGUI threads. Launch a
        # dedicated child process so tool switch and native window close can
        # stop work immediately without killing the whole GUI process.
        try:
            self.command_select.value = self.session.selected_command
        finally:
            self._refreshing_ui = False
    
    async def _confirm_stop_before_switch(self, message: str) -> bool:
        if self.command_switch_message is None or self.command_switch_dialog is None:
            return True
        self.command_switch_message.text = message
        return bool(await self.command_switch_dialog)
    
    def cancel_job(self) -> None:
        """Stop the running job. Import asks first: stopping can break the DB."""
        if self.job is None:
            return
        if self.job.command == 'import':
            self._on_begin_import_stop_confirmation()
            return
        if self.active_command_process is not None:
            self.active_command_process.terminate(
                f'{self._command_label(self.job.command)} was cancelled.'
            )

    async def _on_command_changed(self, event: Any) -> None:
        if getattr(self, '_refreshing_ui', False):
            return
        
        value = getattr(event, 'value', None)
        if value is None:
            return
        
        new_command = str(value)
        if new_command == self.session.selected_command:
            return
        if self.store.data_mode is None and new_command != 'import':
            self._restore_command_selection()
            return
        
        if is_import_running(session=self.session):
            confirmed = await self._confirm_stop_before_switch(
                'Import is still running. Switching to '
                f'{self._command_label(new_command)} will stop it '
                'immediately and may leave your local Trade Dangerous '
                'database inconsistent. Switch anyway?'
            )
            if not confirmed:
                self._restore_command_selection()
                return
            request_import_stop(
                session=self.session,
                reason=(
                    'Import was stopped when switching to '
                    f'{self._command_label(new_command)}. Your local '
                    'Trade Dangerous database may be inconsistent until '
                    'import is run again.'
                ),
            )
            self._switch_command(new_command)
            return
        
        # A running search carries on; its progress stays in the status bar.
        self._switch_command(new_command)
    
    def _on_profile_changed(self, event: Any) -> None:
        value = getattr(event, 'value', None)
        if value is None:
            return
        self.session.load_profile(self.store, str(value))
        save_gui_store(self.store)
        self._refresh_ui()
    
    def _on_new_profile(self) -> None:
        if not self._capture_ship_inputs():
            return
        self.session.create_new_ship_profile(self.store)
        save_gui_store(self.store)
        self._refresh_ui()
    
    def _on_save_profile(self) -> None:
        if not self._capture_ship_inputs():
            return
        self.session.save_ship_profile(self.store)
        save_gui_store(self.store)
        feedback.success('Ship profile saved.')
        self._refresh_ui()
    
    def _on_revert_profile(self) -> None:
        self.session.revert_ship_profile(self.store)
        self._refresh_ui()
        feedback.info('Ship profile reverted.')
    
    async def _on_delete_profile(self) -> None:
        if len(self.store.profiles) <= 1:
            feedback.warning(
                'At least one ship profile is required.',
            )
            return
        
        profile = self.store.get_profile(self.session.selected_profile_id)
        if profile is None:
            feedback.warning('Selected ship profile no longer exists.')
            self._refresh_ui()
            return
        
        profile_name = profile.ship_name or profile.profile_id
        dialog = ui.dialog()
        with dialog, ui.card().style('width: min(28rem, 90vw); max-width: 90vw;'):
            ui.label('Delete ship profile?').classes('text-lg')
            ui.label(
                f'Are you sure you want to delete "{profile_name}"? '
                'This cannot be undone.'
            ).classes('whitespace-pre-wrap')
            with ui.row().classes('w-full justify-end gap-2'):
                ui.button(
                    'Cancel',
                    on_click=lambda: dialog.submit(False),
                ).props('outline')
                ui.button(
                    'Delete',
                    on_click=lambda: dialog.submit(True),
                ).props('outline color=primary text-color=negative').style(
                    'background: #000000;'
                )
        
        if not await dialog:
            return
        
        deleted = self.store.delete_profile(profile.profile_id)
        if deleted is None:
            feedback.warning('Ship profile was not deleted.')
            self._refresh_ui()
            return
        
        self.session.load_profile(self.store, self.store.selected_profile_id)
        save_gui_store(self.store)
        self._refresh_ui()
        feedback.success(f'Deleted ship profile "{profile_name}".')

    def _on_import_from_journal(self) -> None:
        # Read current commander/ship facts from the configured (or
        # auto-discovered) journal and pre-fill the left-pane fields.
        try:
            facts = read_journal_facts(self.store.journal_dir)
        except TradeException as exc:
            self._show_journal_dialog(
                'Journal not found',
                str(exc),
                show_fix_hint=True,
            )
            return
        except Exception as exc:  # noqa: BLE001 - surface anything unexpected
            self._show_journal_dialog(
                'Could not read the journal',
                f'{type(exc).__name__}: {exc}',
                show_fix_hint=True,
            )
            return

        imported, unchanged = self._apply_journal_facts(facts)
        save_gui_store(self.store)
        self._refresh_ui()
        self._show_import_summary(imported, unchanged)

    def _apply_journal_facts(self, facts) -> tuple[list[str], list[str]]:
        # Fill only the fields the journal actually provided; everything else
        # keeps its current value. Commander/credits persist immediately;
        # ship fields land in the working profile (marked dirty) for Save.
        imported: list[str] = []
        unchanged: list[str] = []
        state = self.session.global_state
        commander = (facts.commander_name if facts.commander_name is not None
                     else state.commander_name)
        credits = facts.credits if facts.credits is not None else state.credits
        self.session.set_global_state(
            self.store,
            commander_name=commander,
            credits=credits,
            max_data_age_days=state.max_data_age_days,
        )
        (imported if facts.commander_name is not None else unchanged).append(
            'Commander Name'
        )
        (imported if facts.credits is not None else unchanged).append('Credits')

        ship = self.session.ship_state
        if facts.ship_name is not None:
            ship.ship_name = facts.ship_name
            imported.append('Ship Name')
        else:
            unchanged.append('Ship Name')
        if facts.cargo_capacity is not None:
            ship.capacity = facts.cargo_capacity
            imported.append('Capacity')
        else:
            unchanged.append('Capacity')
        if facts.insurance is not None:
            ship.insurance = facts.insurance
            imported.append('Insurance')
        else:
            unchanged.append('Insurance')
        self.session.mark_ship_dirty()
        if facts.star_system is not None:
            self._store_location(facts.star_system, facts.station_name)
            imported.append('Location')
        return imported, unchanged

    def open_location_sheet(self) -> None:
        fill_location_sheet(self)
        self.location_sheet.open()

    def set_location(self, system: str | None, station: str | None) -> None:
        self._store_location(system, station)
        save_gui_store(self.store)
        self._refresh_ui()

    def _store_location(self, system: str | None, station: str | None) -> None:
        """Record where the commander is and pre-fill starting points.

        Only an empty starting point, or one still showing the previous
        location, is filled. Anything typed by hand is left alone, and a field
        cleared later stays clear until the location changes again.
        """
        system = self._clean_text(system)
        station = self._clean_text(station) if system else None
        old_system = self.store.location_system
        old_station = self.store.location_station
        self.store.location_system = system
        self.store.location_station = station
        if system is None:
            return
        for tool in TOOLS.values():
            if tool.origin_keys is None:
                continue
            system_key, station_key, pair_key = tool.origin_keys
            values = self.store.get_or_create_draft(tool.tool_id).main_values
            current = (
                values.get(system_key),
                values.get(station_key) if station_key else None,
            )
            previous = (old_system, old_station if station_key else None)
            if any(current) and current != previous:
                continue
            values[system_key] = system
            if station_key:
                if station:
                    values[station_key] = station
                else:
                    values.pop(station_key, None)
                values[pair_key] = f'{system}/{station}' if station else system

    def _show_import_summary(
        self,
        imported: list[str],
        unchanged: list[str],
    ) -> None:
        lines: list[str] = []
        if imported:
            lines.append('Imported: ' + ', '.join(imported) + '.')
        else:
            lines.append('Nothing was imported.')
        if unchanged:
            lines.append(
                'Left unchanged (not found in journal): '
                + ', '.join(unchanged) + '.'
            )
        lines.append(
            'Ship fields are filled in the form. Click Save to keep them in '
            'the profile.'
        )
        self._show_journal_dialog('Imported from journal', '\n'.join(lines))

    def _show_journal_dialog(
        self,
        title: str,
        body: str,
        *,
        show_fix_hint: bool = False,
    ) -> None:
        # The profile area has no result pane, so report import outcomes and
        # errors in a dialog. Text is selectable so the message can be copied.
        dialog = ui.dialog()
        with dialog, ui.card().style('width: min(28rem, 90vw); max-width: 90vw;'):
            ui.label(title).classes('text-lg')
            ui.label(body).classes('whitespace-pre-wrap').style(
                'user-select: text; -webkit-user-select: text;'
            )
            if show_fix_hint:
                ui.label(
                    'Fix: open Settings and set "Journal directory" to your '
                    'Elite Dangerous saved-games folder, then try again. You '
                    'can also set the ELITE_JOURNAL_PATH environment variable.'
                ).classes('text-sm whitespace-pre-wrap').style(
                    'user-select: text; -webkit-user-select: text;'
                )
            with ui.row().classes('w-full justify-end'):
                ui.button('OK', on_click=dialog.close)
        dialog.open()
    
    def _on_global_changed(self, _event: Any) -> None:
        if getattr(self, '_refreshing_ui', False):
            return
        if not self._capture_global_inputs():
            return
        save_gui_store(self.store)
        self._refresh_context()
    
    def _on_ship_changed(self, _event: Any) -> None:
        if getattr(self, '_refreshing_ui', False):
            return
        if self._capture_ship_inputs():
            self._refresh_context()
    
    def _on_run_draft_changed(self) -> None:
        # Draft widgets mutate the persisted draft objects directly, so this
        # handler only needs to flush the latest snapshot to disk.
        save_gui_store(self.store)
        clear_form_errors(self.form_host)
        self._refresh_action_bar()
    
    def _selected_theme(self) -> str:
        # Layout is persisted as loose JSON, so tolerate stale or unknown
        # values and fall back to the stock theme.
        value = self.store.layout.get('theme')
        if value in {'default', 'elite'}:
            return str(value)
        return 'default'
    
    def _selected_launcher_port(self) -> int | None:
        return self.store.launcher_port

    def _selected_journal_dir(self) -> str | None:
        return self.store.journal_dir
    
    def _on_theme_changed(self, theme_name: str) -> None:
        theme = str(theme_name)
        if theme not in {'default', 'elite'}:
            return
        self.store.layout['theme'] = theme
        save_gui_store(self.store)
        self._apply_theme()
        self._refresh_ui()
    
    def _on_launcher_port_changed(self, port: int | None) -> None:
        self.store.launcher_port = port
        save_gui_store(self.store)

    def _on_journal_dir_changed(self, journal_dir: str | None) -> None:
        self.store.journal_dir = self._clean_text(journal_dir)
        save_gui_store(self.store)

    def _run_is_unanchored(self) -> bool:
        # No From and no To means run will search the whole galaxy. Read the
        # same draft keys build_run_argv maps onto --from/--to.
        main = self.session.draft.main_values
        has_from = bool(str(main.get('starting') or '').strip())
        has_to = bool(str(main.get('ending') or '').strip())
        return not has_from and not has_to

    @staticmethod
    async def _confirm(title: str, text: str, action: str) -> bool:
        """Ask before something that can't be taken back."""
        dialog = ui.dialog()
        with dialog, ui.card().style('width: min(28rem, 90vw); max-width: 90vw;'):
            ui.label(title).classes('text-lg')
            ui.label(text).classes('whitespace-pre-wrap')
            with ui.row().classes('w-full justify-end gap-2'):
                ui.button(
                    'Cancel', on_click=lambda: dialog.submit(False)
                ).props('outline')
                ui.button(action, on_click=lambda: dialog.submit(True)).props(
                    'color=negative'
                )
        return bool(await dialog)

    async def _confirm_unanchored_run(self) -> bool:
        # Native GUI stand-in for run's terminal 'Continue?' prompt. The GUI
        # never reads stdin; on confirmation the worker answers run's prompt.
        dialog = ui.dialog()
        with dialog, ui.card().style('width: min(28rem, 90vw); max-width: 90vw;'):
            ui.label('Search the whole galaxy?').classes('text-lg')
            ui.label(
                'No From or To system is set. Trade Dangerous will search the '
                'whole galaxy for the best trades, which can take several '
                'minutes. You can stop it from the command controls.'
            ).classes('whitespace-pre-wrap')
            with ui.row().classes('w-full justify-end gap-2'):
                ui.button(
                    'Cancel', on_click=lambda: dialog.submit(False)
                ).props('outline')
                ui.button('Search', on_click=lambda: dialog.submit(True))
        return bool(await dialog)

    def _on_begin_import_stop_confirmation(self) -> None:
        if begin_import_stop_confirmation(session=self.session):
            self._refresh_ui()
    
    def _on_cancel_import_stop_confirmation(self) -> None:
        if cancel_import_stop_confirmation(session=self.session):
            self._refresh_ui()
    
    def _on_request_import_stop(self) -> None:
        if request_import_stop(session=self.session):
            self._refresh_ui()
            return
        
        feedback.warning('No import is currently running.')
    
    def _on_copy_from_profile(self) -> None:
        # Copy the effective cargo capacity rather than raw capacity so the
        # draft sees the same usable tonnage that execution will later use.
        context = {
            'capacity': self.session.ship_state.effective_capacity,
            'insurance': self.session.ship_state.insurance,
            'jump_range_full_ly': self.session.ship_state.jump_range_full_ly,
            'jump_range_empty_ly': self.session.ship_state.jump_range_empty_ly,
            'credits': self.session.global_state.credits,
            'max_data_age_days': self.session.global_state.max_data_age_days,
        }
        copied = {
            key: value
            for key, value in context.items()
            if value is not None
        }
        self.session.draft.context_overrides.update(copied)
        save_gui_store(self.store)
        feedback.success(f'Copied {len(copied)} profile values into draft overrides.')
        self._refresh_ui()
    
    def _current_request(
        self, confirm_unanchored: bool = False,
    ) -> GuiCommandRequest:
        """The form, with the commander and ship, as one self-contained request."""
        # Drafts only store per-command fields. Snapshot the current left-pane
        # commander and ship context so execution is self-contained.
        return GuiCommandRequest(
            command=self.session.selected_command,
            main_values=dict(self.session.draft.main_values),
            advanced_values=dict(self.session.draft.advanced_values),
            context_overrides=dict(self.session.draft.context_overrides),
            global_values={
                'commander_name': self.session.global_state.commander_name,
                'credits': self.session.global_state.credits,
                'max_data_age_days': self.session.global_state.max_data_age_days,
                'legalityKnown': self.legality_known is True,
            },
            ship_profile_values={
                'ship_name': self.session.ship_state.ship_name,
                'capacity': self.session.ship_state.capacity,
                'reserved_capacity': self.session.ship_state.reserved_capacity,
                'insurance': self.session.ship_state.insurance,
                'jump_range_full_ly': self.session.ship_state.jump_range_full_ly,
                'jump_range_empty_ly': self.session.ship_state.jump_range_empty_ly,
            },
            journal_dir=self.store.journal_dir,
            confirm_unanchored=confirm_unanchored,
        )

    async def _on_execute_command(self) -> None:
        tool = get_tool(self.session.selected_command)
        if tool is not None and not tool.executable:
            feedback.warning(
                'Settings is a GUI workspace and cannot be executed.',
            )
            return
        
        if (
            self.session.selected_command == 'import'
            and self.active_command_process is not None
        ):
            feedback.warning(
                'A search is still running. Let it finish or cancel it before '
                'importing.'
            )
            return

        if self.session.selected_command == 'import':
            # Import runs through a subprocess-backed polling loop so progress
            # can stream back into the session while the worker stays killable.
            problems = import_problems(self.session.draft.main_values)
            for problem in problems:
                feedback.warning(problem)
            if problems:
                return
            if (
                self.session.draft.main_values.get('file.--reset-all')
                and self.session.draft.main_values.get('source') == 'file'
                and not await self._confirm(
                    'Delete all prices first?',
                    'Every price in the database is deleted before the file '
                    'is loaded. This cannot be undone.',
                    'Delete and import',
                )
            ):
                return
            request = build_import_request(
                draft=self.session.draft, journal_dir=self.store.journal_dir,
            )
            if consume_one_shot_import_flags(draft=self.session.draft):
                save_gui_store(self.store)
                self._refresh_ui()
            self._refresh_import_onboarding(running=True)
            self.job = Job('import')
            try:
                await run_import_execution(
                    session=self.session,
                    request=request,
                    refresh_ui=self._refresh_ui_if_alive,
                    window_close_state=self.window_close_state,
                )
                self._record_import(request)
                self._persist_initial_import_data_mode(request)
                self._announce_import()
                if wizard.needs_route_step(self.store):
                    with self.root_container:
                        ui.timer(0.5, self.offer_first_route, once=True)
                command_select = getattr(self, 'command_select', None)
                if command_select is not None:
                    if self.store.data_mode is None:
                        command_select.disable()
                    else:
                        command_select.enable()
            finally:
                self.job = None
                self._refresh_import_onboarding(
                    running=is_import_running(session=self.session),
                )
                self._refresh_job()
            if self.page is not None:
                await self._load_data_age()
            return
        
        if self._has_pending_command_process():
            active_command = None
            if self.active_command_process is not None:
                active_command = self.active_command_process.command
            feedback.warning(
                (
                    f'{self._command_label(active_command)} is already running. '
                    'Let it finish or cancel it first.'
                ),
            )
            return
        
        if not self._capture_global_inputs():
            return
        if not self._capture_ship_inputs():
            return

        if (
            self.session.selected_command == 'maintenance'
            and self.session.draft.main_values.get('action') == 'rebuild'
            and not await self._confirm(
                'Rebuild the database?',
                'The database is replaced by what is in the CSV files in the '
                'data folder. Anything else in it is lost, which usually '
                'includes all prices. The old one is kept next to it as '
                'TradeDangerous.old until the next rebuild.',
                'Rebuild',
            )
        ):
            return

        # An unanchored run (no From and no To) is a whole-galaxy search that TD
        # gates behind a confirmation. Confirm it here in the GUI; the worker
        # then answers run's prompt so it proceeds. Declining stops cleanly.
        confirm_unanchored = False
        if (
            self.session.selected_command == 'run'
            and self._run_is_unanchored()
        ):
            confirm_unanchored = await self._confirm_unanchored_run()
            if not confirm_unanchored:
                feedback.info('Galaxy-wide search cancelled.')
                return

        # Drafts only store per-command fields. Snapshot the current left-pane
        # commander and ship context so execution is self-contained.
        request = self._current_request(confirm_unanchored)
        
        problems = self.executor.validate_request(request)
        if problems:
            self._show_form_problems(problems)
            return

        clear_form_errors(self.form_host)
        self.running_request = request
        self.session.set_execution(
            status=ExecutionStatus.RUNNING,
            active_command=request.command,
        )
        try:
            # Launch the ordinary command in its own child process. The GUI
            # keeps only the request/result contract locally; all TD work now
            # happens in the worker so cancel/close can stop it cleanly.
            runner = TdCommandProcess.launch(request)
        except Exception as exc:
            self.session.set_execution(
                status=ExecutionStatus.FAILED,
                active_command=request.command,
                error_message=str(exc),
                diagnostics_output=repr(exc),
                error_type=type(exc).__name__,
            )
            self._finish_job(request.command)
            return

        self.job = Job(request.command)
        self.folded.add(request.command)
        self._refresh_execution()
        self.active_command_process = runner
        self._mark_window_close_worker(
            kind='command',
            command=request.command,
            pid=runner.pid,
        )
        self.active_command_task = asyncio.create_task(
            self._monitor_command_process(request=request, runner=runner)
        )

    def _record_import(self, request: GuiCommandRequest) -> None:
        """Remember when each source last succeeded, for the Import page."""
        if self.session.execution.status is not ExecutionStatus.SUCCEEDED:
            return
        runs = self.store.layout.get('import_runs')
        runs = dict(runs) if isinstance(runs, dict) else {}
        runs[selected_source(request.main_values).source_id] = (
            datetime.now(UTC).isoformat(timespec='seconds')
        )
        self.store.layout['import_runs'] = runs
        if self.store.data_mode is not None:
            # The very first import is saved along with the data mode.
            save_gui_store(self.store)

    def _import_source_notes(self) -> dict[str, str]:
        runs = self.store.layout.get('import_runs')
        notes = {}
        for source_id, when in (runs if isinstance(runs, dict) else {}).items():
            try:
                finished = datetime.fromisoformat(str(when)).astimezone()
            except ValueError:
                continue
            notes[source_id] = f'Last import: {finished:%d %b %Y, %H:%M}'
        if self.legality_text:
            notes['legality'] = ' · '.join(
                part for part in (notes.get('legality'), self.legality_text)
                if part
            )
        return notes

    def _persist_initial_import_data_mode(
        self,
        request: GuiCommandRequest,
    ) -> None:
        if self.store.data_mode is not None:
            return
        if self.session.execution.status is not ExecutionStatus.SUCCEEDED:
            return

        self.store.data_mode = (
            'solo' if request.main_values.get('solo') else 'crowdsourced'
        )
        save_gui_store(self.store)

    def _refresh_import_onboarding(self, *, running: bool) -> None:
        workspace = getattr(self, 'import_workspace', None)
        if workspace is None:
            return
        workspace.refresh_onboarding(
            initial_setup=self.store.data_mode is None,
            running=running,
        )
    
    # The shell polls one child process from asyncio rather than awaiting a
    # thread-pool future. That keeps the UI responsive while still letting us
    # deliver one final result snapshot or stop message into session state.
    async def _monitor_command_process(
        self,
        *,
        request: GuiCommandRequest,
        runner: TdCommandProcess,
    ) -> None:
        result = None
        try:
            while result is None:
                result = runner.poll_result()
                if result is None:
                    self.job.update(runner.progress)
                    self._refresh_job()
                    await asyncio.sleep(0.1)
        except Exception as exc:
            self.session.set_execution(
                status=ExecutionStatus.FAILED,
                active_command=request.command,
                error_message=str(exc),
                diagnostics_output=repr(exc),
                error_type=type(exc).__name__,
            )
        else:
            if result.ok:
                status = ExecutionStatus.SUCCEEDED
            elif result.cancelled:
                status = ExecutionStatus.CANCELLED
            else:
                status = ExecutionStatus.FAILED
            self.session.set_execution(
                status=status,
                active_command=result.command,
                error_message=result.error_message,
                raw_output=result.raw_output,
                diagnostics_output=result.diagnostics_output,
                structured_result=result.structured_result,
                error_type=result.error_type,
            )
        finally:
            runner.close()
            if self.active_command_process is runner:
                self.active_command_process = None
            self._clear_window_close_worker()
            if self.active_command_task is asyncio.current_task():
                self.active_command_task = None
            self._finish_job_if_alive(request.command)

    # -- finishing a job ----------------------------------------------------

    def _finish_job_if_alive(self, command: str) -> None:
        # Native close can delete the client while polling is unwinding.
        try:
            self._finish_job(command)
        except RuntimeError as exc:
            if 'deleted' not in str(exc):
                raise

    def _finish_job(self, command: str) -> None:
        """Keep the result, show it, and say how it went."""
        elapsed = self.job.elapsed if self.job is not None else 0.0
        self.job = None
        execution = self.session.execution
        self.executions[command] = execution
        summary = None
        if execution.status is ExecutionStatus.SUCCEEDED:
            summary = result_summary(command, execution.structured_result)
        if summary is not None and self.running_request is not None:
            self.history.add(self.running_request, execution)
        self.running_request = None
        if summary is None:
            # Nothing to look at, so give the form back.
            self.folded.discard(command)
        self._refresh_execution()
        self._announce(command, execution, summary)
        self._notify_desktop(command, execution, summary, elapsed)
        if command == 'maintenance' and self.page is not None:
            with self.root_container:
                ui.timer(0, self._load_data_age, once=True)

    def _announce(
        self,
        command: str,
        execution: ExecutionState,
        summary: str | None,
    ) -> None:
        if self.feedback is None:
            return
        label = self._command_label(command)
        with self.root_container:
            if execution.status is ExecutionStatus.CANCELLED:
                self.feedback.push('info', f'{label} cancelled')
                return
            if summary is not None:
                if self.last_error_command == command:
                    # It works now, so stop pointing at the old failure.
                    self.last_error_command = None
                    self.job_view.set_error(False)
                self.feedback.push(
                    'success', f'{label}: {summary}',
                    actions=(
                        Action('View', lambda: self._view_results(command)),
                    ),
                )
                return
            if execution.status is ExecutionStatus.SUCCEEDED:
                failure = Failure(
                    'Nothing matched your search', fix='loosen', empty=True,
                )
            else:
                failure = explain_failure(
                    execution.error_type, execution.error_message,
                )
            actions = tuple(self.fix_actions(command, failure))
            if failure.empty:
                self.feedback.push(
                    'info', f'{label}: {failure.message.lower()}',
                    actions=actions,
                )
                return
            self.last_error_command = command
            self.job_view.set_error(True)
            self.feedback.push(
                'error', f'{label}: {failure.message}',
                detail=(
                    failure.detail
                    if failure.detail != failure.message else ''
                ),
                actions=(
                    *actions,
                    Action('Details', self.show_last_error),
                    Action('Copy error', lambda: self._copy_text_to_clipboard(
                        execution.error_message or '', 'Error',
                    )),
                ),
            )

    def _notify_desktop(
        self,
        command: str,
        execution: ExecutionState,
        summary: str | None,
        elapsed: float,
    ) -> None:
        """Raise a desktop notification for a job nobody was watching."""
        if (
            self.page is None
            or not self.pref('notify_done', True)
            or execution.status is ExecutionStatus.CANCELLED
        ):
            return
        label = self._command_label(command)
        if execution.status is ExecutionStatus.FAILED:
            title, body = f'{label} failed', execution.error_message or ''
        elif summary is not None:
            title, body = f'{label} finished', summary
        else:
            title, body = f'{label} finished', 'Nothing matched your search.'
        arguments = {
            'title': title, 'body': body, 'force': elapsed >= LONG_JOB_SECONDS,
            'sound': self.pref('sound_done', False),
        }
        ui.run_javascript(
            _NOTIFY_JS.replace('ARGS', json.dumps(arguments))
        )

    async def allow_desktop_notifications(self) -> None:
        """Ask the window for permission, which must come from a click."""
        try:
            state = await ui.run_javascript(
                'window.Notification ? Notification.requestPermission() '
                ': "unsupported"'
            )
        except Exception:  # noqa: BLE001 - the window may refuse outright
            state = 'unsupported'
        if state == 'granted':
            feedback.success('Desktop notifications are on.')
        elif state == 'denied':
            feedback.warning(
                'Notifications are blocked for this window. The title will '
                'show when a job finishes instead.'
            )
        else:
            feedback.info(
                'This window cannot show desktop notifications. The title '
                'will show when a job finishes instead.'
            )

    def _announce_import(self) -> None:
        if self.feedback is None:
            return
        execution = self.session.execution
        if self.job is not None:
            self._notify_desktop(
                'import', execution,
                'Import finished' if execution.status
                is ExecutionStatus.SUCCEEDED else None,
                self.job.elapsed,
            )
        with self.root_container:
            if execution.status is ExecutionStatus.SUCCEEDED:
                self.feedback.push('success', 'Import finished')
            elif execution.import_status_text == 'Import stopped.':
                self.feedback.push(
                    'warning', 'Import stopped',
                    detail='Run it again before relying on the data.',
                )
            elif execution.status is ExecutionStatus.FAILED:
                failure = explain_failure(None, execution.error_message)
                self.feedback.push(
                    'error', 'Import failed',
                    detail=failure.detail or failure.message,
                    actions=(Action(
                        'Copy error',
                        lambda: self._copy_text_to_clipboard(
                            execution.error_message or '', 'Error',
                        ),
                    ),),
                )

    def fix_actions(self, command: str, failure: Failure) -> list[Action]:
        """Buttons that act on a failure."""
        def edit() -> Any:
            self.folded.discard(command)
            return self._open_tool(command)

        if failure.fix == 'import':
            return [Action('Open Import', self.open_import)]
        if failure.fix == 'ship':
            return [Action('Edit ship', self.ship_sheet.open)]
        if failure.fix == 'loosen':
            return [Action('Loosen filters', edit)]
        if failure.fix != 'edit':
            return []
        suggestion = self._closest_system(failure.unknown_name)
        if suggestion is None:
            return [Action('Edit search', edit)]

        def apply() -> Any:
            self._replace_in_draft(command, failure.unknown_name, suggestion)
            return edit()

        return [Action(f'Use {suggestion}', apply), Action('Edit search', edit)]

    def _closest_system(self, name: str | None) -> str | None:
        """The known system whose name is nearest to a misspelt one."""
        if not name:
            return None
        system = name.split('/', 1)[0].strip()
        # Autocomplete matches beginnings, so shorten until something fits.
        for length in range(len(system), 2, -1):
            matches = _safe_suggest_systems(self, system[:length])
            names = [str(getattr(match, 'value', '')) for match in matches]
            close = difflib.get_close_matches(system, names, n=1, cutoff=0.6)
            if close and close[0].casefold() != system.casefold():
                return close[0]
        return None

    def _replace_in_draft(self, command: str, old: str, new: str) -> None:
        old_system = old.split('/', 1)[0].strip().casefold()
        values = self.store.get_or_create_draft(command).main_values
        for key, value in list(values.items()):
            if not isinstance(value, str):
                continue
            system, slash, station = value.partition('/')
            if system.strip().casefold() == old_system:
                values[key] = new + slash + station
        save_gui_store(self.store)

    async def _open_tool(self, command: str) -> None:
        if self.session.selected_command == command:
            self._refresh_ui()
        else:
            await self.select_tool(command)

    async def open_tool_with(
        self, tool_id: str, values: Mapping[str, Any], *, run: bool = False,
    ) -> None:
        """Open a tool with some fields filled in, and optionally run it.

        A value of None clears its field.
        """
        # Whatever asked (a button on Home, say) may be gone once the tool
        # changes, so carry on from the page itself.
        with self.root_container:
            await self._open_tool_with(tool_id, values, run=run)

    async def _open_tool_with(
        self, tool_id: str, values: Mapping[str, Any], *, run: bool,
    ) -> None:
        fields = self.store.get_or_create_draft(tool_id).main_values
        for key, value in values.items():
            if value is None:
                fields.pop(key, None)
            else:
                fields[key] = value
        save_gui_store(self.store)
        self.folded.discard(tool_id)
        await self._open_tool(tool_id)
        if not run or self.session.selected_command != tool_id:
            return
        if self.job is not None:
            feedback.info(
                f'{self._command_label(self.job.command)} is still running. '
                'The form is filled in and ready for when it finishes.'
            )
            return
        await self._on_execute_command()

    def add_to_route_list(self, tool_id: str, key: str, name: str) -> None:
        """Add a place or commodity to a tool's via or avoid list."""
        draft = self.store.get_or_create_draft(tool_id)
        # Nav is the one form with its lists on the main page.
        values = draft.main_values if tool_id == 'nav' else draft.advanced_values
        before = str(values.get(key) or '')
        entries = [
            entry.strip() for entry in before.replace(',', '\n').splitlines()
            if entry.strip()
        ]
        label = f"{self._command_label(tool_id)}'s {key} list"
        if name.casefold() in (entry.casefold() for entry in entries):
            feedback.info(f'{name} is already in {label}.')
            return

        def save(text: str) -> None:
            if text:
                values[key] = text
            else:
                values.pop(key, None)
            save_gui_store(self.store)
            if self.session.selected_command == tool_id:
                self._render_form()

        save('\n'.join([*entries, name]))
        feedback.success(
            f'{name} added to {label}',
            actions=(Action('Undo', lambda: save(before)),),
        )

    # -- the first-run guide ---------------------------------------------------

    async def start_guide(self) -> None:
        """Show the guide on a first run, and then the route step once data is in."""
        if wizard.needs_guide(self.store):
            answers = await GuideDialog(
                journal_dir=self.store.journal_dir,
                ship_name=self.session.ship_state.ship_name,
            ).ask()
            if answers is None:
                wizard.finish(self.store, route_next=False)
                save_gui_store(self.store)
                return
            await self.apply_guide(answers)
        elif wizard.needs_route_step(self.store):
            await self.offer_first_route()

    async def apply_guide(self, answers: wizard.GuideAnswers) -> None:
        """Put the guide's answers where they live, then start the import."""
        if answers.journal_dir:
            self._on_journal_dir_changed(answers.journal_dir)
        if answers.follow_game:
            self.set_pref('live_journal', True)
        ship = self.session.ship_state
        if answers.ship_name:
            ship.ship_name = answers.ship_name
        if answers.capacity:
            ship.capacity = answers.capacity
        if answers.jump_range:
            ship.jump_range_full_ly = answers.jump_range
            if ship.jump_range_empty_ly is None:
                ship.jump_range_empty_ly = answers.jump_range
        self.session.mark_ship_dirty()
        self.session.save_ship_profile(self.store)
        wizard.finish(self.store, route_next=True)
        save_gui_store(self.store)
        await self.open_import(answers.source)

    async def offer_first_route(self) -> None:
        """The guide's last step, once there is something to plan with."""
        wizard.finish(self.store, route_next=False)
        save_gui_store(self.store)
        asked = await FirstRouteDialog(start=self.store.location_system).ask()
        if asked is None:
            return
        start, end = asked
        self.set_location(start, None)
        await self.open_tool_with('run', {
            'startSystem': start, 'starting': start,
            'ending': end, 'endSystem': end, 'goalSystem': None,
        }, run=True)

    def restart_guide(self) -> None:
        wizard.restart(self.store)
        save_gui_store(self.store)
        if self.store.data_mode is None:
            ui.timer(0, self.start_guide, once=True)
        else:
            feedback.info(
                'The guide shows only on a first run. Use Import and the ship '
                'profile to change those answers.'
            )

    # -- presets, the command line and option help ---------------------------

    def command_line(self) -> str | None:
        """The open tool's form as a CLI command, or None if it has none."""
        argv = self.executor.command_line(self._current_request())
        return None if argv is None else command_text(argv)

    async def show_cli_command(self) -> None:
        line = self.command_line()
        if line is None:
            feedback.info('This form has no command-line equivalent.')
            return
        dialog = ui.dialog()
        with dialog, ui.card().style('width: min(44rem, 92vw); max-width: 92vw;'):
            ui.label('Equivalent command').classes('text-lg')
            ui.label(
                'Run this in a terminal for the same search, or paste it into '
                'a bug report. It uses what is in the form and your ship '
                'details right now.'
            ).classes('text-sm td-muted')
            ui.label(line).classes(
                'font-mono text-sm whitespace-pre-wrap td-selectable td-cli'
            ).mark('cli-text')
            with ui.row().classes('w-full justify-end gap-2'):
                ui.button(
                    'Copy', icon='content_copy',
                    on_click=lambda: self._copy_text_to_clipboard(
                        line, 'Command',
                    ),
                ).props('flat no-caps').mark('copy-cli')
                ui.button('Close', on_click=dialog.close).props('no-caps')
        dialog.open()

    async def show_option_help(self) -> None:
        command = self.session.selected_command
        options = option_help(command)
        dialog = ui.dialog()
        with dialog, ui.card().style(
            'width: min(46rem, 92vw); max-width: 92vw; max-height: 85vh;'
        ):
            ui.label(f'{tool_label(command)}: what the options mean').classes(
                'text-lg'
            )
            ui.label(
                'These are the command-line options each setting corresponds '
                'to, with the text the command itself gives for them.'
            ).classes('text-sm td-muted')
            with ui.scroll_area().classes('w-full').style('height: 50vh;'):
                with ui.element('dl').classes('td-help').mark('option-list'):
                    for option in options:
                        with ui.element('div'):
                            with ui.element('dt'):
                                ui.label(option.usage).classes('font-mono')
                            with ui.element('dd'):
                                ui.label(option.help)
            with ui.row().classes('w-full justify-end'):
                ui.button('Close', on_click=dialog.close).props('no-caps')
        dialog.open()

    async def ask_save_preset(self) -> None:
        command = self.session.selected_command
        dialog = ui.dialog()
        with dialog, ui.card().style('width: min(26rem, 92vw);'):
            ui.label('Save as a preset').classes('text-lg')
            ui.label(
                f'Keeps this {tool_label(command)} form under a name. Your '
                'ship and commander details are not part of it.'
            ).classes('text-sm td-muted')
            box = ui.input('Name', placeholder='Big hauler loop').props(
                'outlined dense autofocus maxlength=60'
            ).classes('w-full').mark('preset-name')
            with ui.row().classes('w-full justify-end gap-2'):
                ui.button(
                    'Cancel', on_click=lambda: dialog.submit(None),
                ).props('outline no-caps')
                ui.button(
                    'Save', on_click=lambda: dialog.submit(box.value),
                ).props('no-caps').mark('save-preset-confirm')
            box.on('keydown.enter', lambda: dialog.submit(box.value))
        name = await dialog
        if name is None:
            return
        if not presets.clean_name(name):
            feedback.warning('A preset needs a name.')
            return
        existing = presets.find(self.store, command, name)
        if existing is not None and not await self._confirm(
            'Replace the preset?',
            f'There is already a preset called "{existing}". Saving replaces it.',
            'Replace',
        ):
            return
        stored = presets.save(
            self.store, command, name, self.session.draft,
        )
        save_gui_store(self.store)
        feedback.success(f'Saved the preset "{stored}".')

    def apply_preset(self, name: str) -> None:
        command = self.session.selected_command
        if not presets.apply(self.store, command, name):
            feedback.warning(f'There is no preset called "{name}".')
            return
        save_gui_store(self.store)
        self.unfold_form()
        self._render_form()
        self._refresh_action_bar()
        feedback.success(f'Loaded the preset "{name}".')

    def delete_preset(self, name: str) -> None:
        command = self.session.selected_command
        before = presets.load(self.store, command, name)
        if before is None or not presets.delete(self.store, command, name):
            return
        save_gui_store(self.store)
        self.tool_extras.fill()

        def undo() -> None:
            self.store.presets.setdefault(command, {})[name] = before.to_dict()
            save_gui_store(self.store)

        feedback.success(
            f'Deleted the preset "{name}".', actions=(Action('Undo', undo),),
        )

    # -- browsing -----------------------------------------------------------

    def _browse_values(self) -> dict[str, Any]:
        return self.store.get_or_create_draft('browse').main_values

    def save_browse_state(self) -> None:
        save_gui_store(self.store)

    async def show_in_browser(
        self, kind: str, name: str, system: str | None = None,
        *, remember: bool = True,
    ) -> None:
        """Open the Browse page on a station, system or commodity."""
        values = self._browse_values()
        here = {key: values.get(key) for key in ('kind', 'name', 'system')}
        if remember and here['name'] and here != {
            'kind': kind, 'name': name or None, 'system': system,
        }:
            self.browse_trail.append(here)
            del self.browse_trail[:-20]
        await self.open_tool_with('browse', {
            'kind': kind, 'name': name or None, 'system': system,
            # Each kind has its own sensible reach.
            'radius': None,
        })

    async def browse_entity(self, entity: Entity) -> None:
        """Open the page for a place or commodity found in a result."""
        if entity.kind == 'station':
            await self.show_in_browser('station', entity.name, entity.system)
        elif entity.kind == 'system':
            await self.show_in_browser('system', entity.name)
        elif entity.kind == 'item':
            await self.show_in_browser('item', entity.name)

    async def browse_back(self) -> None:
        if not self.browse_trail:
            return
        was = self.browse_trail.pop()
        await self.show_in_browser(
            was['kind'] or 'station', was['name'] or '', was['system'],
            remember=False,
        )

    def move_to(self, system: str, station: str | None) -> None:
        self.set_location(system, station)
        place = f'{system} / {station}' if station else system
        feedback.success(f'Your location is now {place}.')

    # -- results ------------------------------------------------------------
    # With these the shell is the ResultHost that tables and routes talk to.

    def _shown_search(self) -> PastSearch | None:
        command = self.session.selected_command
        index = self.history.index_of(command, self.executions.get(command))
        return None if index is None else self.history.searches(command)[index]

    def view_state(self, key: str, default: Any) -> Any:
        search = self._shown_search()
        return default if search is None else search.views.setdefault(key, default)

    def column_choices(self, table_key: str) -> dict[str, ColumnChoice]:
        saved = self.store.layout.get('columns')
        choices = saved.get(table_key) if isinstance(saved, dict) else None
        if not isinstance(choices, dict):
            return {}
        return {
            key: choice for key, choice in choices.items()
            if choice in ('show', 'hide')
        }

    def save_column_choices(
        self, table_key: str, choices: dict[str, ColumnChoice],
    ) -> None:
        saved = self.store.layout.get('columns')
        tables = dict(saved) if isinstance(saved, dict) else {}
        tables.pop(table_key, None)
        if choices:
            tables[table_key] = choices
        self.store.layout['columns'] = tables
        save_gui_store(self.store)

    def open_entity_menu(
        self,
        entities: Sequence[Entity],
        position: Mapping[str, Any],
        row_text: str | None = None,
    ) -> None:
        self.entity_menu.open(entities, position, row_text)

    def start_route(self, route: dict[str, Any]) -> None:
        self._on_open_checklist([route])

    async def show_illegal(self) -> None:
        command = self.session.selected_command
        search = self._shown_search()
        if search is not None:
            # The search on screen, not whatever the form says by now.
            self.edit_past_search(search)
        await self.open_tool_with(
            command, {'allowIllegal': True, 'legalStrict': None}, run=True,
        )

    def show_past_search(self, index: int) -> None:
        """Put one of this tool's earlier results back on screen."""
        command = self.session.selected_command
        searches = self.history.searches(command)
        if 0 <= index < len(searches):
            self.executions[command] = searches[index].execution
            self._refresh_execution()

    def edit_past_search(self, search: PastSearch) -> None:
        """Put a past search back in the form, ready to change and run."""
        for name in ('main_values', 'advanced_values', 'context_overrides'):
            # The session's draft is this same object, so change it in place.
            values = getattr(self.session.draft, name)
            values.clear()
            values.update(getattr(search.params, name))
        save_gui_store(self.store)
        self.folded.discard(self.session.selected_command)
        self._refresh_ui()

    async def _view_results(self, command: str) -> None:
        await self._open_tool(command)
        ui.run_javascript(
            "document.getElementById('td-results')"
            "?.scrollIntoView({behavior: 'smooth', block: 'start'})"
        )

    async def show_last_error(self) -> None:
        if self.last_error_command is None:
            return
        self.show_diagnostics = True
        try:
            await self._view_results(self.last_error_command)
        finally:
            self.show_diagnostics = False

    # -- preferences ----------------------------------------------------------

    def pref(self, key: str, default: bool) -> bool:
        value = self.store.layout.get(key)
        return default if value is None else bool(value)

    def set_pref(self, key: str, value: bool) -> None:
        self.store.layout[key] = bool(value)
        save_gui_store(self.store)
        if key == 'live_journal':
            self._live_tail = None
            self.live_problem = None
            if value:
                ui.timer(0, self._poll_live, once=True)
            else:
                self._show_live()
            self._refresh_home()

    # -- following the game ---------------------------------------------------

    def live_status_text(self) -> str:
        return live_status_text(
            enabled=self.pref('live_journal', False),
            state=self.live_state, problem=self.live_problem,
        )

    def _open_journal(self) -> JournalTail | None:
        folder = self.store.journal_dir
        if self._live_tail is not None and self._live_folder == folder:
            return self._live_tail
        try:
            path = journal_path(TradeEnv(), folder)
        except TradeException as exc:
            self.live_problem = (
                str(exc).split('. ')[0] if folder
                else 'The journal folder was not found. Set it in Settings.'
            )
            return None
        self.live_problem = None
        self._live_folder = folder
        self._live_tail = JournalTail(path)
        return self._live_tail

    async def _poll_live(self) -> None:
        """Read what the game wrote since last time, and show it."""
        if not self.pref('live_journal', False) or self.page is None:
            return
        before = self.live_problem
        tail = self._open_journal()
        if tail is None:
            if before != self.live_problem:
                self._refresh_home()
            return
        changed = await asyncio.to_thread(tail.poll)
        self.live_state = tail.state
        if changed:
            self._apply_live(tail.state)
        elif before != self.live_problem:
            self._refresh_home()

    def _apply_live(self, state: LiveState) -> None:
        """Move what the game says into the commander and ship details."""
        if state.system and (
            (state.system, state.station)
            != (self.store.location_system, self.store.location_station)
        ):
            self._store_location(state.system, state.station)
        glob = self.session.global_state
        self.session.set_global_state(
            self.store,
            commander_name=glob.commander_name or state.commander,
            credits=glob.credits if state.credits is None else state.credits,
            max_data_age_days=glob.max_data_age_days,
        )
        ship = self.session.ship_state
        if state.cargo_capacity is not None:
            ship.capacity = state.cargo_capacity
        if state.insurance is not None:
            ship.insurance = state.insurance
        self.session.mark_ship_dirty()
        save_gui_store(self.store)
        self._show_live()
        self._refresh_home()

    def _show_live(self) -> None:
        """Update the header and the commander fields without a redraw."""
        self._refreshing_ui = True
        try:
            if self.credits_input is not None:
                self.credits_input.value = self._display_text(
                    self.session.global_state.credits
                )
                self.capacity_input.value = self._display_text(
                    self.session.ship_state.capacity
                )
                self.insurance_input.value = self._display_text(
                    self.session.ship_state.insurance
                )
        finally:
            self._refreshing_ui = False
        self._refresh_context()
        if self.location_chip is not None:
            live = self.pref('live_journal', False)
            self.location_chip.classes(
                add='td-live' if live else '', remove='' if live else 'td-live',
            )

    def _refresh_home(self) -> None:
        if self.page is not None and self.session.selected_command == 'home':
            self._render_form()

    # -- what Home offers -----------------------------------------------------

    def _place_here(self) -> str | None:
        system = self.store.location_system
        if not system:
            return None
        station = self.store.location_station
        return f'{system}/{station}' if station else system

    async def route_from_here(self) -> None:
        system, station = (
            self.store.location_system, self.store.location_station,
        )
        await self.open_tool_with('run', {
            'startSystem': system, 'startStation': station,
            'starting': self._place_here(),
        }, run=True)

    async def whats_near_me(self) -> None:
        await self.open_tool_with(
            'local', {'near': self.store.location_system}, run=True,
        )

    async def sell_cargo(self, item: str) -> None:
        await self.open_tool_with('sell', {
            'search': item, 'near': self.store.location_system,
        }, run=True)

    async def open_past_search(self, command: str, search: PastSearch) -> None:
        with self.root_container:
            await self.select_tool(command)
            index = self.history.index_of(command, search.execution)
            if index is not None:
                self.show_past_search(index)

    # -- form and action bar ------------------------------------------------

    def unfold_form(self) -> None:
        self.folded.discard(self.session.selected_command)
        self._refresh_action_bar()

    async def _on_run_button(self) -> None:
        if self.job is not None:
            self.cancel_job()
        else:
            await self._on_execute_command()

    def _show_form_problems(self, problems: list[str]) -> None:
        """Mark the fields at fault; use a toast for anything off screen."""
        self.unfold_form()
        command = self.session.selected_command
        for problem in show_form_errors(self.form_host, problems):
            failure = explain_failure('InvalidForm', problem)
            actions = (
                self.fix_actions(command, failure)
                if failure.fix == 'ship' else []
            )
            with self.root_container:
                self.feedback.push('warning', problem, actions=tuple(actions))

    async def _load_data_age(self) -> None:
        """Read how old the data is without holding up the page."""
        await self._load_legality()
        await self._load_price_age()

    async def _load_legality(self) -> None:
        read = getattr(self.search_service, 'legality_coverage', None)
        known = None
        if read is not None and self.store.data_mode is not None:
            try:
                known = await asyncio.to_thread(read)
            except GuiSearchDatabaseError:
                known = None
        if not isinstance(known, Coverage):
            return
        self.legality_known = known.stations > 0
        self.legality_text = (
            coverage_text(known) if self.legality_known else ''
        )
        if self.legality_switch is not None:
            self.legality_switch.refresh(self.legality_known)
        workspace = getattr(self, 'import_workspace', None)
        if workspace is not None:
            workspace.set_source_notes(self._import_source_notes())

    async def _load_price_age(self) -> None:
        read = getattr(self.search_service, 'latest_market_update', None)
        newest = None
        if read is not None and self.store.data_mode is not None:
            try:
                newest = await asyncio.to_thread(read)
            except GuiSearchDatabaseError:
                newest = None
        if not isinstance(newest, datetime):
            self.price_age_text, self.price_age_stale = 'No market data', True
            self.job_view.set_data_age('No market data', stale=True)
            return
        now = datetime.now(UTC).replace(tzinfo=None)
        hours = max(0.0, (now - newest).total_seconds() / 3600)
        if hours < 1:
            text = 'under 1h old'
        elif hours < 48:
            text = f'{hours:.0f}h old'
        else:
            text = f'{hours / 24:.0f} days old'
        self.price_age_text = f'Market data: {text}'
        self.price_age_stale = hours >= 48
        self.job_view.set_data_age(
            f'Market data: {text}', stale=hours >= 48,
        )
        self._refresh_home()
    
    def _capture_global_inputs(self) -> bool:
        credits = self._parse_optional_int(self.credits_input.value, 'Credits')
        if credits is None and self._has_text(self.credits_input.value):
            return False
        
        max_data_age_days = self._parse_optional_float(
            self.max_data_age_input.value,
            'Max data age',
        )
        if (
            max_data_age_days is None
            and self._has_text(self.max_data_age_input.value)
        ):
            return False
        
        self.session.set_global_state(
            self.store,
            commander_name=self._clean_text(self.commander_name_input.value),
            credits=credits,
            max_data_age_days=max_data_age_days,
        )
        return True
    
    def _capture_ship_inputs(self) -> bool:
        capacity = self._parse_optional_int(self.capacity_input.value, 'Capacity')
        if capacity is None and self._has_text(self.capacity_input.value):
            return False
        
        reserved_capacity = self._parse_optional_int(
            self.reserved_capacity_input.value,
            'Reserved Capacity',
        )
        if (
            reserved_capacity is None
            and self._has_text(self.reserved_capacity_input.value)
        ):
            return False
        
        insurance = self._parse_optional_int(
            self.insurance_input.value,
            'Insurance',
        )
        if (
            insurance is None
            and self._has_text(self.insurance_input.value)
        ):
            return False
        
        jump_range_full = self._parse_optional_float(
            self.jump_range_full_input.value,
            'Jump Range (Full)',
        )
        if (
            jump_range_full is None
            and self._has_text(self.jump_range_full_input.value)
        ):
            return False
        
        jump_range_empty = self._parse_optional_float(
            self.jump_range_empty_input.value,
            'Jump Range (Empty)',
        )
        if (
            jump_range_empty is None
            and self._has_text(self.jump_range_empty_input.value)
        ):
            return False
        
        if (
            capacity is not None
            and reserved_capacity is not None
            and reserved_capacity > capacity
        ):
            feedback.error(
                'Reserved Capacity cannot exceed Capacity.',
            )
            return False
        
        # Left-pane edits apply to the working session immediately, but the
        # underlying profile is only updated when the user explicitly saves it.
        self.session.ship_state.ship_name = self._clean_text(
            self.ship_name_input.value
        )
        self.session.ship_state.capacity = capacity
        self.session.ship_state.reserved_capacity = reserved_capacity
        self.session.ship_state.insurance = insurance
        self.session.ship_state.jump_range_full_ly = jump_range_full
        self.session.ship_state.jump_range_empty_ly = jump_range_empty
        self.session.mark_ship_dirty()
        return True
    
    def _render_workspace(self) -> None:
        # Import keeps long-lived progress widgets and is rendered separately in
        # `_render_right_pane`; every other workspace can be rebuilt cheaply.
        self.search_database_state_listener = None
        self.workspace_host.clear()
        with self.workspace_host:
            tool = get_tool(self.session.selected_command)
            if tool is None or tool.build_workspace is None:
                ui.label(
                    f'{self.session.selected_command} workspace '
                    'is not wired yet.'
                )
                return
            tool.build_workspace(self)
    
    def _render_form(self) -> None:
        if self.session.selected_command == 'import':
            # Import keeps its own progress, log and stop confirmation, so its
            # widgets must survive refreshes.
            workspace = getattr(self, 'import_workspace', None)
            if workspace is None:
                self.form_host.clear()
                with self.form_host:
                    workspace = ImportWorkspace(
                        self.session.draft,
                        self.session.execution,
                        initial_setup=self.store.data_mode is None,
                        on_changed=self._on_run_draft_changed,
                        on_execute=self._on_execute_command,
                        on_arm_stop=self._on_begin_import_stop_confirmation,
                        on_cancel_stop=self._on_cancel_import_stop_confirmation,
                        on_stop=self._on_request_import_stop,
                        source_notes=self._import_source_notes(),
                    )
                    workspace.build()
                    self.import_workspace = workspace
            else:
                workspace.refresh(self.session.execution)
            return

        self.import_workspace = None
        self.form_host.clear()
        with self.form_host:
            self.workspace_host = ui.column().classes('w-full gap-3')
            self._render_workspace()

    def _on_open_checklist(self, routes: list[dict[str, Any]] | None) -> None:
        # Prefer a detached native window; fall back to the in-window dialog
        # when not in native mode or the native request channel is unavailable.
        if not routes:
            return
        token = store_checklist(routes)
        if native_bridge.request_checklist_window(f'/run-checklist/{token}'):
            return
        self.run_checklist.open_for(routes)

    async def _copy_text_to_clipboard(self, text: str, label: str) -> None:
        # Copy on the client so it works in the native (pywebview) window. Try
        # the modern async clipboard API first, then fall back to a hidden
        # textarea + execCommand('copy') where it is unavailable. The script
        # returns whether the copy actually happened, so success is only
        # reported when the client confirms it. json.dumps safely escapes the
        # arbitrary text into a JS string literal. The displayed panes are never
        # touched, so a failure leaves the text on screen to copy by hand.
        script = (
            'const text = ' + json.dumps(text) + ';\n'
            'try {\n'
            '  if (navigator.clipboard && window.isSecureContext) {\n'
            '    await navigator.clipboard.writeText(text);\n'
            '    return true;\n'
            '  }\n'
            '} catch (e) {}\n'
            'try {\n'
            '  const ta = document.createElement("textarea");\n'
            '  ta.value = text;\n'
            '  ta.style.position = "fixed";\n'
            '  ta.style.top = "-1000px";\n'
            '  ta.style.opacity = "0";\n'
            '  document.body.appendChild(ta);\n'
            '  ta.focus();\n'
            '  ta.select();\n'
            '  const ok = document.execCommand("copy");\n'
            '  document.body.removeChild(ta);\n'
            '  return ok;\n'
            '} catch (e) {\n'
            '  return false;\n'
            '}'
        )
        try:
            copied = await ui.run_javascript(script)
        except Exception:
            copied = False
        if copied:
            feedback.success(f'{label} copied to clipboard.')
        else:
            feedback.error(
                f'Could not copy {label.lower()}. '
                'Select the text and copy it manually.',
            )
    
    # Native close can delete the NiceGUI client while background polling is
    # still unwinding. Treat that specific case as shutdown noise, not a fresh
    # UI error, so the worker cleanup path can finish quietly.
    def _refresh_ui_if_alive(self) -> None:
        try:
            self._refresh_ui()
        except RuntimeError as exc:
            if 'has been deleted' in str(exc):
                return
            raise
    
    def _refresh_ui(self) -> None:
        # Pushing values back into NiceGUI widgets can fire change handlers;
        # suppress those callbacks while the shell is reflecting session state.
        self._refreshing_ui = True
        try:
            self.command_select.value = self.session.selected_command
            if self.store.data_mode is None:
                self.command_select.disable()
            else:
                self.command_select.enable()
            self.profile_select.set_options(self._profile_options())
            self.profile_select.value = self.session.selected_profile_id
            
            self.commander_name_input.value = self._display_text(
                self.session.global_state.commander_name
            )
            self.credits_input.value = self._display_text(
                self.session.global_state.credits
            )
            self.max_data_age_input.value = self._display_text(
                self.session.global_state.max_data_age_days
            )
            self.ship_name_input.value = self._display_text(
                self.session.ship_state.ship_name
            )
            self.capacity_input.value = self._display_text(
                self.session.ship_state.capacity
            )
            self.reserved_capacity_input.value = self._display_text(
                self.session.ship_state.reserved_capacity
            )
            self.insurance_input.value = self._display_text(
                self.session.ship_state.insurance
            )
            self.jump_range_full_input.value = self._display_text(
                self.session.ship_state.jump_range_full_ly
            )
            self.jump_range_empty_input.value = self._display_text(
                self.session.ship_state.jump_range_empty_ly
            )
            
            self._refresh_context()
            self._render_form()
            self._refresh_execution()
        finally:
            self._refreshing_ui = False

    def _refresh_context(self) -> None:
        """Header chips and derived labels; never touches what's being typed."""
        if self.ship_chip is None:
            return
        ship = self.session.ship_state
        capacity = ship.effective_capacity
        self.effective_capacity_label.text = (
            'Effective Capacity:'
            if capacity is None else f'Effective Capacity: {capacity}'
        )
        parts = [ship.ship_name or 'Your ship']
        if capacity is not None:
            parts.append(f'{capacity:,}t')
        if ship.jump_range_full_ly is not None:
            parts.append(f'{ship.jump_range_full_ly:g} ly')
        self.ship_chip.text = ' · '.join(parts)
        self.location_chip.text = ' / '.join(
            part for part in (
                self.store.location_system, self.store.location_station,
            ) if part
        ) or 'Set location'

    def _refresh_execution(self) -> None:
        """Results, action bar and job status. Leaves the form alone."""
        if self.page is None:
            return
        input_only = is_input_only(self.session.selected_command)
        self.page.classes(
            add='td-input-only' if input_only else '',
            remove='' if input_only else 'td-input-only',
        )
        self.results_host.clear()
        if not input_only:
            with self.results_host:
                render_results_pane(self)
        self._refresh_action_bar()
        self._refresh_job()

    def _refresh_action_bar(self) -> None:
        if self.page is None:
            return
        command = self.session.selected_command
        folded = command in self.folded
        self.page.classes(
            add='td-folded' if folded else '',
            remove='' if folded else 'td-folded',
        )
        if is_input_only(command):
            return
        self.tool_extras.refresh()
        if self.other_search is not None:
            search = self._shown_search()
            self.other_search.set_visibility(
                search is not None and not search.matches(self.session.draft)
            )
        self.summary_label.text = form_summary(
            command, self.session.draft.main_values,
        )
        running = self.job is not None and self.job.command == command
        self.run_button.text = (
            'Cancel' if running else get_tool(command).action_label
        )
        self.run_button.props(
            'icon=stop' if running else 'icon=play_arrow'
        )
        self.run_button.set_enabled(running or self.job is None)

    def _refresh_job(self) -> None:
        if self.job_view is None:
            return
        job = self.job
        if job is not None and job.command == 'import':
            execution = self.session.execution
            job.update(ProgressEvent(
                label=(
                    execution.import_parent_label
                    or execution.import_status_text or 'Starting'
                ),
                value=execution.import_parent_value or 0,
                total=execution.import_parent_total,
                detail=execution.import_child_label,
                detail_value=execution.import_child_value or 0,
                detail_total=execution.import_child_total,
            ))
        self.command_select.set_busy(job.command if job else None)
        self.job_view.update(job)

    def _profile_options(self) -> dict[str, str]:
        return {
            profile.profile_id: profile.ship_name or profile.profile_id
            for profile in self.store.profiles
        }
    
    @staticmethod
    def _display_text(value: Any) -> str:
        return '' if value is None else str(value)
    
    @staticmethod
    def _clean_text(value: Any) -> str | None:
        text = str(value or '').strip()
        return text or None
    
    @staticmethod
    def _has_text(value: Any) -> bool:
        return str(value or '').strip() != ''
    
    def _parse_optional_int(self, value: Any, label: str) -> int | None:
        cleaned = self._clean_text(value)
        if cleaned is None:
            return None
        try:
            parsed = int(cleaned)
        except ValueError:
            feedback.error(f'{label} must be an integer.')
            return None
        if parsed < 0:
            feedback.error(f'{label} must be zero or greater.')
            return None
        return parsed
    
    def _parse_optional_float(self, value: Any, label: str) -> float | None:
        cleaned = self._clean_text(value)
        if cleaned is None:
            return None
        try:
            parsed = float(cleaned)
        except ValueError:
            feedback.error(f'{label} must be numeric.')
            return None
        if parsed < 0:
            feedback.error(f'{label} must be zero or greater.')
            return None
        return parsed
