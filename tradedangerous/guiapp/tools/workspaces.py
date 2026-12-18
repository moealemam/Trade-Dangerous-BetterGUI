"""Per-tool workspace factories.

Each factory builds one tool's input workspace inside the caller's current
NiceGUI container, wiring it to the shell's callbacks and the shared search
adapters. The tool registry points at these, so the shell renders whichever
tool is selected without a per-command if/elif chain.
"""
# ruff: noqa: SLF001
# This module is an extracted part of AppShell; it builds the shell's widgets
# and wires them to the shell's own (private) event handlers.


from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from tradedangerous.guiapp.browse_view import BrowseWorkspace
from tradedangerous.guiapp.buy_sell_view import BuySellWorkspace
from tradedangerous.guiapp.command_views import (
    LocalWorkspace,
    MarketWorkspace,
    OldDataWorkspace,
    TradeWorkspace,
)
from tradedangerous.guiapp.data_tools import (
    ExportWorkspace, MaintenanceWorkspace,
)
from tradedangerous.guiapp.home_view import HomeWorkspace
from tradedangerous.guiapp.legality_view import LegalitySwitch
from tradedangerous.guiapp.nav_view import NavWorkspace
from tradedangerous.guiapp.run_view import RunWorkspace
from tradedangerous.guiapp.settings_view import SettingsWorkspace
from .search_adapters import (
    safe_resolve_system,
    safe_suggest_buy_search,
    safe_suggest_items,
    safe_suggest_run_avoid,
    safe_suggest_stations,
    safe_suggest_systems,
)

if TYPE_CHECKING:
    from tradedangerous.guiapp.shell import AppShell


def _legality_switch(shell: 'AppShell') -> LegalitySwitch:
    shell.legality_switch = LegalitySwitch(
        shell.session.draft.main_values,
        known=shell.legality_known,
        on_changed=shell._on_run_draft_changed,
        on_get_data=shell.open_legality_import,
    )
    return shell.legality_switch


def build_run_workspace(shell: 'AppShell') -> None:
    workspace = RunWorkspace(
        shell.session.draft,
        on_changed=shell._on_run_draft_changed,
        on_execute=shell._on_execute_command,
        on_copy_from_profile=shell._on_copy_from_profile,
        suggest_systems=partial(safe_suggest_systems, shell),
        suggest_stations=partial(safe_suggest_stations, shell),
        suggest_run_avoid=partial(safe_suggest_run_avoid, shell),
        resolve_system=partial(safe_resolve_system, shell),
        data_mode=shell.store.data_mode,
        database_search_failed=lambda: (
            shell.search_database_error is not None
        ),
        legality_switch=_legality_switch(shell),
    )
    shell.search_database_state_listener = (
        workspace._refresh_missing_system_warnings
    )
    workspace.build()


def build_buy_sell_workspace(shell: 'AppShell') -> None:
    workspace = BuySellWorkspace(
        shell.session.selected_command,
        shell.session.draft,
        on_changed=shell._on_run_draft_changed,
        on_execute=shell._on_execute_command,
        suggest_systems=partial(safe_suggest_systems, shell),
        suggest_items=partial(safe_suggest_items, shell),
        suggest_buy_search=partial(safe_suggest_buy_search, shell),
        # Buy has no station to sell at, so nothing to check.
        legality_switch=(
            _legality_switch(shell)
            if shell.session.selected_command == 'sell' else None
        ),
    )
    workspace.build()


def build_trade_workspace(shell: 'AppShell') -> None:
    workspace = TradeWorkspace(
        shell.session.draft,
        on_changed=shell._on_run_draft_changed,
        on_execute=shell._on_execute_command,
        suggest_systems=partial(safe_suggest_systems, shell),
        suggest_stations=partial(safe_suggest_stations, shell),
        resolve_system=partial(safe_resolve_system, shell),
        legality_switch=_legality_switch(shell),
    )
    workspace.build()


def build_local_workspace(shell: 'AppShell') -> None:
    workspace = LocalWorkspace(
        shell.session.draft,
        on_changed=shell._on_run_draft_changed,
        on_execute=shell._on_execute_command,
        suggest_systems=partial(safe_suggest_systems, shell),
    )
    workspace.build()


def build_market_workspace(shell: 'AppShell') -> None:
    workspace = MarketWorkspace(
        shell.session.draft,
        on_changed=shell._on_run_draft_changed,
        on_execute=shell._on_execute_command,
        suggest_systems=partial(safe_suggest_systems, shell),
        # Market only offers stations once a system has been chosen.
        suggest_stations=lambda text, system_id=None: (
            []
            if system_id is None
            else safe_suggest_stations(shell, text, system_id=system_id)
        ),
        resolve_system=partial(safe_resolve_system, shell),
    )
    workspace.build()


def build_nav_workspace(shell: 'AppShell') -> None:
    workspace = NavWorkspace(
        shell.session.draft,
        on_changed=shell._on_run_draft_changed,
        on_execute=shell._on_execute_command,
        suggest_systems=partial(safe_suggest_systems, shell),
    )
    workspace.build()


def build_olddata_workspace(shell: 'AppShell') -> None:
    workspace = OldDataWorkspace(
        shell.session.draft,
        on_changed=shell._on_run_draft_changed,
        on_execute=shell._on_execute_command,
        suggest_systems=partial(safe_suggest_systems, shell),
    )
    workspace.build()


def build_export_workspace(shell: 'AppShell') -> None:
    ExportWorkspace(
        shell.session.draft, on_changed=shell._on_run_draft_changed,
    ).build()


def build_maintenance_workspace(shell: 'AppShell') -> None:
    MaintenanceWorkspace(
        shell.session.draft,
        engine=getattr(shell.search_service, 'engine', None),
        on_changed=shell._on_run_draft_changed,
    ).build()


def build_browse_workspace(shell: 'AppShell') -> None:
    BrowseWorkspace(shell).build()


def build_home_workspace(shell: 'AppShell') -> None:
    HomeWorkspace(shell).build()


def build_settings_workspace(shell: 'AppShell') -> None:
    workspace = SettingsWorkspace(
        pref=shell.pref,
        on_pref_changed=shell.set_pref,
        on_allow_desktop=shell.allow_desktop_notifications,
        on_restart_guide=shell.restart_guide,
        selected_theme=shell._selected_theme(),
        selected_launcher_port=shell._selected_launcher_port(),
        selected_journal_dir=shell._selected_journal_dir(),
        on_theme_changed=shell._on_theme_changed,
        on_launcher_port_changed=shell._on_launcher_port_changed,
        on_journal_dir_changed=shell._on_journal_dir_changed,
    )
    workspace.build()
