"""Smoke tests: every registered GUI tool page renders without errors.

These drive the real AppShell through NiceGUI's in-process user simulation
(no browser, no server). They never touch the player's saved GUI state and
use a stub search service, so no Trade Dangerous database is needed. NiceGUI
fails the scenario if anything logs at ERROR level while it runs.
"""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest

from nicegui.testing.user_simulation import user_simulation

import tradedangerous.guiapp.shell as shell_module
from tradedangerous.guiapp.profiles import GuiStore
from tradedangerous.guiapp.shell import AppShell
from tradedangerous.guiapp.tools import TOOLS


# Text that only appears once the tool's own workspace has been built.
TOOL_MARKERS: dict[str, str] = {
    'home': 'Do something',
    'run': 'Run Overrides',
    'buy': 'Buy Search',
    'sell': 'Sell Search',
    'trade': 'Direct Route',
    'local': 'Local Search',
    'market': 'Market Station',
    'browse': 'Search for a station',
    'nav': 'Navigation Route',
    'olddata': 'Old Data Search',
    'import': 'Start Import',
    'export': 'Export to CSV',
    'maintenance': 'Your data',
    'settings': 'Advanced Settings',
}


def _stub_search_service() -> MagicMock:
    service = MagicMock()
    for name in (
        'suggest_systems',
        'suggest_stations',
        'suggest_items',
        'suggest_buy_search',
        'suggest_run_avoid',
    ):
        getattr(service, name).return_value = []
    service.resolve_system.return_value = None
    return service


@pytest.fixture
def isolated_shell(monkeypatch):
    """Keep the shell away from the real state file and database."""
    monkeypatch.setattr(shell_module, 'save_gui_store', lambda *_a, **_k: None)
    service = _stub_search_service()
    monkeypatch.setattr(shell_module, 'get_gui_search_service', lambda: service)
    return service


def _store(selected: str) -> GuiStore:
    store = GuiStore.default()
    # A non-None data mode means first-run setup is complete, so every tool
    # is reachable (otherwise the shell pins the user to Import).
    store.data_mode = 'crowdsourced'
    store.selected_command = selected
    return store


def test_every_tool_has_a_smoke_marker():
    assert set(TOOL_MARKERS) == set(TOOLS)


@pytest.mark.parametrize('tool_id', list(TOOLS))
def test_tool_page_renders(isolated_shell, tool_id):  # noqa: ARG001
    async def scenario() -> None:
        async with user_simulation(
            lambda: AppShell(_store(tool_id)).build()
        ) as user:
            await user.open('/')
            await user.should_see('Commander Details')
            await user.should_see(TOOL_MARKERS[tool_id])

    asyncio.run(scenario())


def test_switching_between_every_tool(isolated_shell):  # noqa: ARG001
    shells: list[AppShell] = []

    def root() -> None:
        shell = AppShell(_store('run'))
        shells.append(shell)
        shell.build()

    async def scenario() -> None:
        async with user_simulation(root) as user:
            await user.open('/')
            await user.should_see(TOOL_MARKERS['run'])
            shell = shells[-1]
            for tool_id in [*TOOLS, 'run']:
                user.find(marker=f'tab-{tool_id}').click()
                await user.should_see(TOOL_MARKERS[tool_id])
                assert shell.session.selected_command == tool_id

    asyncio.run(scenario())


def test_first_run_pins_the_player_to_import(isolated_shell):  # noqa: ARG001
    def root() -> None:
        store = GuiStore.default()  # data_mode None: first run
        AppShell(store).build()

    async def scenario() -> None:
        async with user_simulation(root) as user:
            await user.open('/')
            await user.should_see(TOOL_MARKERS['import'])

    asyncio.run(scenario())


@pytest.mark.parametrize('theme', ['elite', 'default'])
def test_changing_theme_applies_and_persists(isolated_shell, theme):  # noqa: ARG001
    shells: list[AppShell] = []

    def root() -> None:
        shell = AppShell(_store('settings'))
        shells.append(shell)
        shell.build()

    async def scenario() -> None:
        async with user_simulation(root) as user:
            await user.open('/')
            await user.should_see(TOOL_MARKERS['settings'])
            shell = shells[-1]
            shell._on_theme_changed(theme)  # noqa: SLF001
            assert shell.store.layout['theme'] == theme
            assert f'td-theme-{theme}' in shell.root_container.classes
            await user.should_see(TOOL_MARKERS['settings'])

    asyncio.run(scenario())
