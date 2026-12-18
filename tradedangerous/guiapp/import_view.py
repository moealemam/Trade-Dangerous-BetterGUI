"""Import workspace widgets for long-running TD import operations."""

from collections.abc import Mapping
from typing import Any, Callable
from nicegui import ui
from tradedangerous.misc.progress import ProgressEvent
from .import_sources import (
    DEFAULT_SOURCE, IMPORT_SOURCES, ImportOption, ImportSource, selected_source,
)
from .job import Job
from .profiles import CommandDraft
from .session import ExecutionState, ExecutionStatus

UPDATE_TD_URL = 'https://github.com/bgol/UpdateTD'

# (label, eddblink option) for each checkbox on the Import page.
IMPORT_OPTION_FIELDS: tuple[tuple[str, str], ...] = (
    ('All', 'all'),
    ('Clean', 'clean'),
    ('Optimize', 'optimize'),
    ('Force', 'force'),
    ('Solo', 'solo'),
    ('Purge', 'purge'),
    ('7 Days', '7days'),
    ('Units', 'units'),
)

IMPORT_HELP_ROWS: tuple[tuple[str, str], ...] = (
    ('All', 'Update everything with the latest dump files.'),
    ('Clean', 'Erase all data and rebuild it from scratch.'),
    ('Optimize', 'Optimise the database after processing (use this occasionally).'),
    (
        'Force',
        'Regenerate selected data even if the source file has not changed since the previous import.',
    ),
    (
        'Solo',
        'Create the database schema and import core system, station and '
        'reference data, but do not download crowdsourced market listings '
        'or ship-vendor data. Solo overrides All and Clean.',
    ),
    ('Purge', 'Remove empty systems that previously had fleet carriers.'),
    (
        '7 Days',
        'Ignore data more than 7 days old during import, then expire old records after import.',
    ),
    (
        'Units',
        'Treat 0-unit listings as zero-priced supply or demand to avoid false availability.',
    ),
)

class ImportWorkspace:
    """Render import options plus live progress using the shared execution state."""
    
    def __init__(
        self,
        draft: CommandDraft,
        execution: ExecutionState,
        *,
        initial_setup: bool,
        on_changed: Callable[[], None],
        on_execute: Callable[[], None],
        on_arm_stop: Callable[[], None],
        on_cancel_stop: Callable[[], None],
        on_stop: Callable[[], None],
        source_notes: Mapping[str, str] | None = None,
    ) -> None:
        self.draft = draft
        self.execution = execution
        self.initial_setup = initial_setup
        self.on_changed = on_changed
        self.on_execute = on_execute
        self.on_arm_stop = on_arm_stop
        self.on_cancel_stop = on_cancel_stop
        self.on_stop = on_stop
        # What is known about each source, such as when it last ran.
        self.source_notes = dict(source_notes or {})
        self.source_controls: list[Any] = []
        self.source_buttons: dict[str, Any] = {}
        self.source_note_labels: dict[str, Any] = {}
        self.options_host: Any = None
        self.job: Job | None = None
    
    def build(self) -> None:
        self.help_dialog = ui.dialog()
        with self.help_dialog:
            with ui.card().classes('gap-2').style(
                'width: min(52rem, 90vw); max-width: 90vw;'
            ):
                ui.label('Import help')
                with ui.column().classes('w-full gap-2'):
                    for label, text in IMPORT_HELP_ROWS:
                        with ui.row().classes('w-full items-start gap-4 no-wrap'):
                            ui.label(label).classes('min-w-32 text-weight-medium')
                            ui.label(text).classes(
                                'text-sm text-gray-700 whitespace-pre-wrap'
                            )
                ui.button('Close', on_click=self.help_dialog.close)
        
        self.option_checkboxes = {}
        # `refresh()` updates checkbox values from execution/session state.
        # Suppress the resulting on_change events so refreshes stay read-only.
        self._syncing_checkboxes = False
        
        with ui.column().classes('w-full gap-2').style(
            'padding: 0.25rem 0.5rem 0.5rem 0.25rem;'
        ):
            self.onboarding_card = ui.card().classes('w-full gap-2')
            with self.onboarding_card:
                ui.label('Choose your data workflow').classes('text-lg')
                ui.label(
                    'Trade Dangerous needs an initial Import before its '
                    'database-backed commands are available. Use the '
                    'existing Solo option below to choose a workflow, '
                    'then select Start Import.'
                ).classes('text-sm text-gray-700 whitespace-pre-wrap')
                ui.label('Crowdsourced').classes('text-weight-medium')
                ui.label(
                    'Leave Solo unticked. The normal Trade Dangerous '
                    'Import initialises and populates the database with '
                    'the standard crowdsourced data.'
                ).classes('text-sm text-gray-700 whitespace-pre-wrap')
                ui.label('Solo').classes('text-weight-medium')
                ui.label(
                    'Tick Solo if you maintain your own observed market '
                    'data. Initial Import creates the database schema and '
                    'imports core system, station and reference data, but '
                    'does not download crowdsourced market listings or '
                    'ship-vendor data.'
                ).classes('text-sm text-gray-700 whitespace-pre-wrap')
                ui.label(
                    'I maintain my own solo data with EDMC + UpdateTD '
                    '(or another data source).'
                ).classes('text-sm text-gray-700 whitespace-pre-wrap')
                ui.link(
                    'EDMC + UpdateTD',
                    UPDATE_TD_URL,
                    new_tab=True,
                ).classes('text-sm')
                ui.label(
                    'EDMC + UpdateTD is the recommended and supported '
                    'workflow for ongoing solo data collection. Another '
                    'data source may be used, but is not specifically '
                    'supported by Trade Dangerous.'
                ).classes('text-sm text-gray-700 whitespace-pre-wrap')
            with ui.row().classes('w-full gap-2 items-center'):
                self.start_button = ui.button(
                    'Start Import',
                    on_click=self.on_execute,
                )
                self.stop_button = ui.button(
                    'Stop',
                    on_click=self.on_arm_stop,
                )
            
            # The first import has to lay the foundations, which only the
            # default source does with the Solo choice explained above.
            if not self.initial_setup:
                self._build_source_picker()
            self.options_host = ui.column().classes('w-full gap-3')
            self._render_options()

            self.stop_confirm_card = ui.card().classes('w-full gap-2')
            with self.stop_confirm_card:
                ui.label('Stop import?')
                ui.label(
                    'Stopping import now may leave your local Trade Dangerous '
                    'database inconsistent. Run import again before using '
                    'the app normally.'
                ).classes('text-sm text-gray-700 whitespace-pre-wrap')
                with ui.row().classes('gap-2'):
                    ui.button('Cancel', on_click=self.on_cancel_stop)
                    ui.button('Stop Import Anyway', on_click=self.on_stop)
            
            with ui.card().classes('w-full gap-1'):
                self.status_label = ui.label('')
                self.parent_label = ui.label('').classes('text-sm text-gray-700')
                self.parent_bar = self._progress_bar()
                self.child_label = ui.label('').classes('text-sm text-gray-700')
                self.child_bar = self._progress_bar()
                self.timing_label = ui.label('').classes('text-sm text-gray-700')
                self.stop_requested_label = ui.label(
                    'Stopping import...'
                ).classes('text-warning')
                self.error_label = ui.label('').classes(
                    'text-negative whitespace-pre-wrap'
                )
            
            with ui.expansion('Log', icon='article', value=True).classes('w-full'):
                with ui.column().classes('w-full').style(
                    'height: 24rem; overflow-y: auto;'
                ):
                    self.log_label = ui.label('').classes(
                        'font-mono text-sm whitespace-pre-wrap'
                    )
        
        self.refresh(self.execution)
        self.refresh_onboarding(
            initial_setup=self.initial_setup,
            running=self.execution.status == ExecutionStatus.RUNNING,
        )
    
    def _build_source_picker(self) -> None:
        with ui.card().classes('w-full gap-1'):
            ui.label('Where from?').classes('text-base')
            chosen = selected_source(self.draft.main_values)
            for source in IMPORT_SOURCES.values():
                with ui.element('button').props(
                    f'type=button aria-pressed={str(source is chosen).lower()}'
                ).classes('td-source').mark(f'source-{source.source_id}') as button:
                    ui.label(source.label).classes('text-weight-medium')
                    ui.label(source.summary).classes('text-sm')
                    note = ui.label(self.source_notes.get(source.source_id, ''))
                    note.classes('text-sm td-muted')
                button.on(
                    'click',
                    lambda _event, source=source: self.choose_source(source),
                )
                self.source_buttons[source.source_id] = button
                self.source_note_labels[source.source_id] = note

    def choose_source(self, source: ImportSource) -> None:
        if self.execution.status == ExecutionStatus.RUNNING:
            return
        if source.source_id == DEFAULT_SOURCE:
            self.draft.main_values.pop('source', None)
        else:
            self.draft.main_values['source'] = source.source_id
        for source_id, button in self.source_buttons.items():
            pressed = str(source_id == source.source_id).lower()
            button.props(f'aria-pressed={pressed}')
        self._render_options()
        self.on_changed()

    def set_source_notes(self, notes: Mapping[str, str]) -> None:
        for source_id, label in self.source_note_labels.items():
            label.text = notes.get(source_id, '')

    def _render_options(self) -> None:
        source = selected_source(self.draft.main_values)
        self.option_checkboxes = {}
        self.source_controls = []
        self.options_host.clear()
        with self.options_host, ui.card().classes('w-full gap-3'):
            if source.source_id == DEFAULT_SOURCE:
                self._build_option_group(
                    'Options', list(IMPORT_OPTION_FIELDS), False,
                    include_help=True,
                )
                if self.initial_setup:
                    return
                ui.label('Or only update some of it').classes('text-base')
            elif source.note:
                ui.label(source.note).classes('text-sm whitespace-pre-wrap')
            self._build_source_options(source)

    def _build_source_options(self, source: ImportSource) -> None:
        with ui.row().classes('w-full gap-x-6 gap-y-2 items-center'):
            for option in source.options:
                if option.kind == 'flag':
                    self._build_source_option(source, option)
        for option in source.options:
            if option.kind != 'flag':
                self._build_source_option(source, option)

    def _build_source_option(
        self, source: ImportSource, option: ImportOption,
    ) -> None:
        key = source.key(option)
        if option.kind == 'flag':
            control = ui.checkbox(
                option.label, value=self._bool_value(key),
                on_change=lambda event: self._set_bool(key, event.value),
            )
            # Kept in step by refresh(), like the everyday options.
            self.option_checkboxes[key] = control
        elif option.kind == 'number':
            control = ui.number(
                option.label, value=self.draft.main_values.get(key), min=0,
                on_change=lambda event: self._set_value(key, event.value),
            ).classes('w-64')
        else:
            control = ui.input(
                option.label, value=self.draft.main_values.get(key) or '',
                on_change=lambda event: self._set_value(key, event.value),
            ).classes('w-full')
        control.tooltip(option.help)
        self.source_controls.append(control)

    def _set_value(self, key: str, value: Any) -> None:
        if value in (None, ''):
            self.draft.main_values.pop(key, None)
        else:
            self.draft.main_values[key] = value
        self.on_changed()

    def _build_option_group(
        self,
        title: str,
        options: list[tuple[str, str]],
        running: bool,
        include_help: bool = False,
    ) -> None:
        with ui.row().classes('w-full items-center justify-between'):
            ui.label(title).classes('text-base text-gray-700')
            if include_help:
                ui.button('Help', on_click=self.help_dialog.open)
        
        help_text = dict(IMPORT_HELP_ROWS)
        with ui.row().classes('w-full gap-x-6 gap-y-2 items-center'):
            for label, key in options:
                checkbox = ui.checkbox(
                    label,
                    value=self._bool_value(key),
                    on_change=lambda event, opt=key: self._set_bool(
                        opt,
                        event.value,
                    ),
                ).classes('w-32')
                if label in help_text:
                    checkbox.tooltip(help_text[label])
                self.option_checkboxes[key] = checkbox
                if running:
                    checkbox.disable()
    
    def _set_bool(self, key: str, value: Any) -> None:
        if self._syncing_checkboxes:
            return
        
        if value:
            self.draft.main_values[key] = True
        else:
            self.draft.main_values.pop(key, None)
        self.on_changed()
    
    def _bool_value(self, key: str) -> bool:
        return bool(self.draft.main_values.get(key))
    
    def refresh(self, execution: ExecutionState) -> None:
        self.execution = execution
        running = execution.status == ExecutionStatus.RUNNING
        if not running:
            self.job = None
        
        self._syncing_checkboxes = True
        try:
            for key, checkbox in self.option_checkboxes.items():
                checkbox.value = self._bool_value(key)
                checkbox.update()
                # Freeze the option set while an import is in flight so the
                # saved draft continues to match the running command.
                if running:
                    checkbox.disable()
                else:
                    checkbox.enable()
        finally:
            self._syncing_checkboxes = False
        for control in self.source_controls:
            control.set_enabled(not running)

        if running:
            self.start_button.disable()
            self.stop_button.enable()
        else:
            self.start_button.enable()
            self.stop_button.disable()
        
        self.stop_confirm_card.set_visibility(
            running and execution.import_stop_confirming
        )
        
        self.status_label.text = execution.import_status_text or (
            f'Import status: {execution.status.value.capitalize()}'
        )
        self._set_optional_label(
            self.parent_label,
            self._progress_text(
                execution.import_parent_label,
                execution.import_parent_value,
                execution.import_parent_total,
            ),
        )
        self._set_optional_label(
            self.child_label,
            self._progress_text(
                execution.import_child_label,
                execution.import_child_value,
                execution.import_child_total,
            ),
        )
        self._set_bar(
            self.parent_bar,
            running and bool(execution.import_parent_label),
            execution.import_parent_value,
            execution.import_parent_total,
        )
        self._set_bar(
            self.child_bar,
            running and bool(execution.import_child_label),
            execution.import_child_value,
            execution.import_child_total,
        )
        self._set_optional_label(
            self.timing_label,
            self._timing_text(execution) if running else '',
        )
        self.stop_requested_label.set_visibility(
            execution.import_stop_requested
        )
        self._set_optional_label(
            self.error_label,
            execution.error_message or '',
        )
        self.log_label.text = self._log_text(execution)

    def refresh_onboarding(
        self,
        *,
        initial_setup: bool,
        running: bool,
    ) -> None:
        self.initial_setup = initial_setup
        self.onboarding_card.set_visibility(initial_setup and not running)
    
    @staticmethod
    def _progress_bar() -> Any:
        return ui.linear_progress(value=0, show_value=False, size='8px')

    @staticmethod
    def _set_bar(
        bar: Any,
        visible: bool,
        value: int | None,
        total: int | None,
    ) -> None:
        bar.set_visibility(visible)
        if total:
            bar.props(remove='indeterminate')
            bar.value = round(min(1.0, (value or 0) / total), 3)
        else:
            bar.props('indeterminate')

    def _timing_text(self, execution: ExecutionState) -> str:
        # Follow the innermost counter: that is the one moving.
        child = bool(execution.import_child_label)
        if self.job is None:
            self.job = Job('import')
        self.job.update(ProgressEvent(
            label=str(
                execution.import_child_label if child
                else execution.import_parent_label
            ),
            value=(
                execution.import_child_value if child
                else execution.import_parent_value
            ) or 0,
            total=(
                execution.import_child_total if child
                else execution.import_parent_total
            ),
        ))
        text = self.job.timing_text()
        rate = self.job.rate()
        if rate is not None and rate >= 1:
            text += f' · {rate:,.0f} per second'
        return text

    @staticmethod
    def _set_optional_label(label: Any, text: str) -> None:
        label.text = text
        label.set_visibility(bool(text))
    
    @staticmethod
    def _log_text(execution: ExecutionState) -> str:
        log_text = '\n'.join(execution.import_log_lines)
        if log_text:
            return log_text
        # Fall back to buffered output for failures or non-streaming code paths.
        return '\n'.join(
            part for part in (
                execution.diagnostics_output,
                execution.raw_output,
            ) if part
        ) or 'No import activity yet.'
    
    @staticmethod
    def _progress_text(
        label: str | None,
        value: int | None,
        total: int | None,
    ) -> str:
        if not label:
            return ''
        if value is None:
            return label
        if total is None:
            return f'{label}: {value}'
        return f'{label}: {value}/{total}'
