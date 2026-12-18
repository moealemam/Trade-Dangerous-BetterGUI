"""Everything that shows the running job: top bar, status bar, results card."""
# ruff: noqa: SLF001
# This module is an extracted part of AppShell; it builds the shell's widgets
# and wires them to the shell's own (private) event handlers.

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from nicegui import ui

from tradedangerous.guiapp.job import Job
from tradedangerous.guiapp.tools import tool_label

if TYPE_CHECKING:
    from tradedangerous.guiapp.shell import AppShell


def set_bar(bar: Any, fraction: float | None) -> None:
    """Show a known fraction, or a moving bar when it isn't known."""
    if fraction is None:
        bar.props('indeterminate')
        return
    bar.props(remove='indeterminate')
    bar.value = round(fraction, 3)


def progress_bar(size: str = '8px') -> Any:
    return ui.linear_progress(value=0, show_value=False, size=size).props(
        'instant-feedback'
    )


class JobView:
    """The widgets that follow the running job. Safe to update when idle."""

    def __init__(self, shell: 'AppShell') -> None:
        self._shell = shell
        self._top_bar: Any = None
        self._status: Any = None
        self._cancel: Any = None
        self._error: Any = None
        self._data_age: Any = None
        # Present only while the running tool's results pane is on screen.
        self._card: dict[str, Any] | None = None

    def build_top_bar(self) -> None:
        self._top_bar = progress_bar('4px').classes('td-top-progress')
        self._top_bar.style('visibility: hidden')

    def build_status_bar(self) -> None:
        with ui.element('footer').classes('td-status'):
            self._status = ui.label('Ready').classes('td-status-text').props(
                'aria-live=off'
            )
            self._cancel = ui.button(
                'Cancel', on_click=self._shell.cancel_job,
            ).props('flat dense no-caps').mark('cancel-job')
            self._cancel.set_visibility(False)
            self._error = ui.button(
                'Last error', icon='warning',
                on_click=self._shell.show_last_error,
            ).props('flat dense no-caps').mark('last-error')
            self._error.set_visibility(False)
            ui.element('div').classes('td-spacer')
            self._data_age = ui.label('').classes('td-data-age')
            ui.button(
                'Update', on_click=self._shell.open_import,
            ).props('flat dense no-caps').tooltip('Download newer market data')

    def build_card(self) -> None:
        """Progress card and placeholder rows for the results pane."""
        with ui.card().classes('w-full gap-2').mark('progress-card'):
            phase = ui.label('').classes('text-weight-medium')
            bar = progress_bar()
            detail = ui.label('').classes('text-sm')
            timing = ui.label('').classes('text-sm')
        for _ in range(4):
            ui.skeleton(height='3.5rem').classes('w-full')
        self._card = {
            'phase': phase, 'bar': bar, 'detail': detail, 'timing': timing,
        }

    def drop_card(self) -> None:
        self._card = None

    def set_data_age(self, text: str, *, stale: bool) -> None:
        if self._data_age is None:
            return
        self._data_age.text = text
        self._data_age.classes(
            add='td-stale' if stale else '', remove='' if stale else 'td-stale',
        )

    def set_error(self, present: bool) -> None:
        if self._error is not None:
            self._error.set_visibility(present)

    def update(self, job: Job | None, idle_text: str = 'Ready') -> None:
        if self._status is None:
            return
        self._cancel.set_visibility(job is not None)
        self._top_bar.style(
            'visibility: ' + ('hidden' if job is None else 'visible')
        )
        if job is None:
            self._status.text = idle_text
            return
        fraction = job.fraction
        set_bar(self._top_bar, fraction)
        percent = '' if fraction is None else f' · {fraction:.0%}'
        self._status.text = f'{tool_label(job.command)}: {job.phase}{percent}'
        if self._card is not None:
            set_bar(self._card['bar'], fraction)
            self._card['phase'].text = job.phase + percent
            self._card['detail'].text = job.detail
            self._card['timing'].text = job.timing_text()
