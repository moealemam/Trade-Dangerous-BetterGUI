"""The results pane: progress while a search runs, then what it found."""
# ruff: noqa: SLF001
# This module is an extracted part of AppShell; it builds the shell's widgets
# and wires them to the shell's own (private) event handlers.

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from nicegui import ui

from tradedangerous.guiapp.feedback import explain_failure
from tradedangerous.guiapp.result_history import PastSearch
from tradedangerous.guiapp.results_view import render_command_results
from tradedangerous.guiapp.session import ExecutionState, ExecutionStatus
from tradedangerous.guiapp.tools import get_tool
from tradedangerous.guiapp.tools.summary import form_summary

if TYPE_CHECKING:
    from tradedangerous.guiapp.shell import AppShell


def render_results_pane(shell: 'AppShell') -> None:
    """Fill the current container for the selected tool."""
    command = shell.session.selected_command
    shell.job_view.drop_card()
    shell.other_search = None
    if shell.job is not None and shell.job.command == command:
        shell.job_view.build_card()
        return

    execution = shell.executions.get(command)
    if execution is None:
        tool = get_tool(command)
        ui.label(
            f'{tool.summary} Results appear here.' if tool else ''
        ).classes('td-empty')
        return

    _render_search_bar(shell, command)
    if execution.status is ExecutionStatus.CANCELLED:
        ui.label('Search cancelled.').classes('td-empty')
    elif execution.error_message:
        _render_failure(shell, execution)
    else:
        _render_success(shell, command, execution)
    _render_diagnostics(shell, execution)


def _render_failure(shell: 'AppShell', execution: ExecutionState) -> None:
    failure = explain_failure(execution.error_type, execution.error_message)
    with ui.card().classes('w-full gap-2'):
        with ui.row().classes('items-center gap-2 no-wrap'):
            ui.icon('search_off' if failure.empty else 'error').classes(
                'text-xl' if failure.empty else 'text-xl text-negative'
            )
            ui.label(failure.message).classes('text-weight-medium')
        if failure.detail and failure.detail != failure.message:
            ui.label(failure.detail).classes(
                'text-sm whitespace-pre-wrap td-selectable'
            )
        with ui.row().classes('gap-2'):
            for action in shell.fix_actions(
                shell.session.selected_command, failure,
            ):
                ui.button(action.label, on_click=action.handler).props(
                    'dense no-caps'
                )
            if not failure.empty:
                ui.button(
                    'Copy error',
                    on_click=lambda: shell._copy_text_to_clipboard(
                        execution.error_message, 'Error'
                    ),
                ).props('flat dense no-caps')


def _render_success(
    shell: 'AppShell',
    command: str,
    execution: ExecutionState,
) -> None:
    render_command_results(
        command, execution.structured_result, execution.raw_output, shell,
    )


def _render_search_bar(shell: 'AppShell', command: str) -> None:
    """Which search this is, and the way to the ones before and after it."""
    execution = shell.executions[command]
    searches = shell.history.searches(command)
    index = shell.history.index_of(command, execution)
    if not searches:
        return
    with ui.row().classes('w-full items-center gap-2 td-search-bar'):
        if len(searches) > 1 or index is None:
            # A failure isn't kept, so it sits after the last kept search.
            place = len(searches) if index is None else index
            ui.button(
                icon='arrow_back',
                on_click=lambda: shell.show_past_search(place - 1),
            ).props('flat round dense aria-label="Previous search"').mark(
                'history-back'
            ).set_enabled(place > 0)
            with ui.button(
                'Earlier searches' if index is None
                else f'{index + 1} of {len(searches)}',
                icon='history',
            ).props('flat dense no-caps').mark('history'), ui.menu():
                for number, search in reversed(list(enumerate(searches))):
                    ui.menu_item(
                        _search_label(command, search),
                        partial(shell.show_past_search, number),
                    )
            ui.button(
                icon='arrow_forward',
                on_click=lambda: shell.show_past_search(place + 1),
            ).props('flat round dense aria-label="Next search"').mark(
                'history-forward'
            ).set_enabled(place < len(searches) - 1)
        if index is None:
            return
        search = searches[index]
        ui.label(f'Searched at {search.at:%H:%M}').classes(
            'text-sm td-search-label'
        )
        # Shown only while the form asks for something else.
        with ui.row().classes('items-center gap-2') as shell.other_search:
            ui.label(form_summary(command, search.params.main_values)).classes(
                'text-sm'
            )
            ui.button(
                'Edit this search', icon='edit',
                on_click=lambda: shell.edit_past_search(search),
            ).props('flat dense no-caps').mark('edit-search').tooltip(
                'Put these settings back in the form'
            )
        ui.element('div').classes('td-spacer')
        text = execution.raw_output
        if text.strip():
            ui.button(
                'Copy Results', icon='content_copy',
                on_click=lambda: shell._copy_text_to_clipboard(text, 'Results'),
            ).props('flat dense no-caps').tooltip(
                'Copy the results as plain text to the clipboard'
            )


def _search_label(command: str, search: PastSearch) -> str:
    summary = form_summary(command, search.params.main_values)
    return f'{summary} · {search.at:%H:%M}'


def _render_diagnostics(shell: 'AppShell', execution: ExecutionState) -> None:
    text = execution.diagnostics_output
    if not text:
        return
    with ui.expansion(
        'Diagnostics', icon='bug_report', value=shell.show_diagnostics,
    ).classes('w-full').mark('diagnostics'):
        ui.button(
            'Copy Diagnostics',
            on_click=lambda: shell._copy_text_to_clipboard(text, 'Diagnostics'),
        ).props('dense').tooltip('Copy the diagnostics output to the clipboard')
        ui.label(text).classes('whitespace-pre-wrap text-sm td-selectable')
