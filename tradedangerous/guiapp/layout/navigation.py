"""Tool navigation: a side rail when there is room, a tab strip otherwise."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui

from tradedangerous.guiapp.tools import TOOL_GROUPS, TOOLS, tools_in_group


def shortcut_tools() -> list[str]:
    """Tool ids in on-screen order; the first nine get Ctrl+1 to Ctrl+9."""
    return [
        tool.tool_id for group in TOOL_GROUPS for tool in tools_in_group(group)
    ]


class ToolNavigation:
    """Both navigation shapes plus the current selection.

    CSS shows one shape at a time, so switching layout needs no round trip.
    """

    def __init__(self, value: str, on_select: Callable[[str], Any]) -> None:
        self._value = value
        self._on_select = on_select
        self._enabled = True
        self._buttons: dict[str, list[Any]] = {tool_id: [] for tool_id in TOOLS}
        self._busy: str | None = None

    def build_tabs(self) -> None:
        with ui.element('nav').classes('td-tabs').props('aria-label="Tools"'):
            for index, group in enumerate(TOOL_GROUPS):
                if index:
                    ui.element('div').classes('td-tab-gap')
                for tool in tools_in_group(group):
                    self._button(tool, f'tab-{tool.tool_id}')

    def build_rail(self) -> None:
        with ui.element('nav').classes('td-rail').props('aria-label="Tools"'):
            for group, heading in TOOL_GROUPS.items():
                ui.label(heading).classes('td-rail-heading')
                for tool in tools_in_group(group):
                    self._button(tool, f'rail-{tool.tool_id}')

    def _button(self, tool: Any, marker: str) -> None:
        button = ui.button(
            tool.label,
            icon=tool.icon,
            color=None,  # coloured by themes.css, which marks the active tool
            on_click=lambda: self._on_select(tool.tool_id),
        ).props('flat no-caps').classes('td-nav-button').mark(marker)
        order = shortcut_tools().index(tool.tool_id) + 1
        hint = f' (Ctrl+{order})' if order <= 9 else ''
        with button:
            ui.tooltip(tool.summary + hint).props('delay=700')
        self._buttons[tool.tool_id].append(button)

    @property
    def value(self) -> str:
        return self._value

    @value.setter
    def value(self, tool_id: str) -> None:
        self._value = tool_id
        self._refresh()

    def set_busy(self, tool_id: str | None) -> None:
        if tool_id != self._busy:
            self._busy = tool_id
            self._refresh()

    def enable(self) -> None:
        self._enabled = True
        self._refresh()

    def disable(self) -> None:
        """First run: only Import works until there is a database."""
        self._enabled = False
        self._refresh()

    def _refresh(self) -> None:
        for tool_id, buttons in self._buttons.items():
            for button in buttons:
                active = tool_id == self._value
                button.classes(
                    add='td-nav-active' if active else '',
                    remove='' if active else 'td-nav-active',
                )
                button.props(
                    'aria-current=page' if active else '',
                    remove='' if active else 'aria-current',
                )
                busy = tool_id == self._busy
                button.classes(
                    add='td-nav-busy' if busy else '',
                    remove='' if busy else 'td-nav-busy',
                )
                button.set_enabled(self._enabled or tool_id == 'import')
