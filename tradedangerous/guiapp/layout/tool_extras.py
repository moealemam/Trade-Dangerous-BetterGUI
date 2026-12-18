"""Presets, the equivalent command line, and option help, beside Run."""
# ruff: noqa: SLF001
# This module is an extracted part of AppShell; it builds the shell's widgets
# and wires them to the shell's own (private) event handlers.

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from nicegui import ui

from tradedangerous.guiapp import presets
from tradedangerous.guiapp.cli_help import option_help
from tradedangerous.guiapp.tools import get_tool, tool_label

if TYPE_CHECKING:
    from tradedangerous.guiapp.shell import AppShell


class ToolExtras:
    """Three small buttons in the action bar, for whichever tool is open."""

    def __init__(self, shell: 'AppShell') -> None:
        self._shell = shell
        self._menu: Any = None
        self._cli_button: Any = None
        self._help_button: Any = None

    def build(self) -> None:
        shell = self._shell
        with ui.button(icon='bookmarks').props(
            'flat dense round aria-label="Presets"'
        ).classes('td-extra').mark('presets') as button:
            ui.tooltip('Saved forms for this tool').props('delay=700')
            self._menu = ui.menu().classes('td-preset-menu').mark('preset-menu')
            button.on('click', self.fill)
        self._cli_button = ui.button(
            icon='terminal', on_click=shell.show_cli_command,
        ).props('flat dense round aria-label="Show the equivalent command"')
        self._cli_button.classes('td-extra').mark('show-cli')
        with self._cli_button:
            ui.tooltip('Show the equivalent command line').props('delay=700')
        self._help_button = ui.button(
            icon='help_outline', on_click=shell.show_option_help,
        ).props('flat dense round aria-label="What the options mean"')
        self._help_button.classes('td-extra').mark('option-help')
        with self._help_button:
            ui.tooltip('What the options mean').props('delay=700')

    def refresh(self) -> None:
        """Show only what the open tool can do."""
        tool = get_tool(self._shell.session.selected_command)
        has_cli = tool is not None and tool.cli is not None
        if self._cli_button is not None:
            self._cli_button.set_visibility(has_cli)
            self._help_button.set_visibility(
                has_cli and bool(option_help(tool.tool_id))
            )

    def fill(self) -> None:
        """The menu, from what is saved now."""
        shell = self._shell
        tool_id = shell.session.selected_command
        self._menu.clear()
        with self._menu:
            ui.label(f'{tool_label(tool_id)} presets').classes('td-menu-title')
            for name in presets.names(shell.store, tool_id):
                self._entry(tool_id, name)
            if not presets.names(shell.store, tool_id):
                ui.label('Nothing saved yet.').classes(
                    'px-4 py-1 text-sm td-muted'
                ).mark('no-presets')
            ui.separator()
            with ui.menu_item(on_click=shell.ask_save_preset).classes(
                'items-center gap-3'
            ).mark('save-preset'):
                ui.icon('bookmark_add').classes('text-lg')
                ui.label('Save this form as a preset...')

    def _entry(self, tool_id: str, name: str) -> None:
        shell = self._shell
        with ui.item().classes('items-center td-preset').mark('preset'):
            with ui.item_section().props('clickable').on(
                'click', lambda name=name: shell.apply_preset(name),
            ).classes('cursor-pointer').props('tabindex=0 role=button').on(
                'keydown.enter', lambda name=name: shell.apply_preset(name),
            ):
                ui.label(name)
                ui.label(presets.summary(shell.store, tool_id, name)).classes(
                    'text-xs td-muted'
                )
            with ui.item_section().props('side'):
                ui.button(
                    icon='delete',
                    on_click=lambda name=name: shell.delete_preset(name),
                ).props(
                    f'flat dense round aria-label="Delete preset {name}"'
                ).mark('delete-preset')
