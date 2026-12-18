"""The GUI tool registry: one declarative entry per GUI tool.

A *tool* is one page of the GUI: a workspace that usually wraps one Trade
Dangerous CLI command (Run, Buy, ...) but may be GUI-only (Settings). The
registry is the single source of truth for:

* the tool's id, label, navigation group, icon and one-line summary;
* how its input workspace is built;
* whether it produces results (or is input-only, like Import and Settings);
* how it maps onto the CLI, so ``tests/test_gui_cli_parity.py`` can prove
  that every CLI option is either reachable from the GUI, deliberately
  hidden (with a reason), or a tracked gap on the GUI roadmap.

Tool ids are the keys already persisted in the GUI store (drafts and the
selected command), so they must stay stable. That is why the Direct tool
keeps the id ``trade`` while mapping onto the ``direct`` CLI command.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

from tradedangerous.guiapp.import_sources import IMPORT_SOURCES
from tradedangerous.guiapp.td_exec_commands import (
    build_buy_argv,
    build_export_argv,
    build_local_argv,
    build_market_argv,
    build_nav_argv,
    build_olddata_argv,
    build_rebuild_argv,
    build_run_argv,
    build_sell_argv,
    build_trade_argv,
)
from tradedangerous.guiapp.td_exec_import import build_import_argv
from . import workspaces

if TYPE_CHECKING:
    from tradedangerous.guiapp.shell import AppShell


ToolGroup = Literal['home', 'plan', 'find', 'data', 'app']

# Navigation groups in display order, with their headings.
TOOL_GROUPS: Mapping[ToolGroup, str] = MappingProxyType({
    'home': 'Start',
    'plan': 'Plan',
    'find': 'Find',
    'data': 'Data',
    'app': 'App',
})

# Switches every TD subcommand accepts. They tune presentation or debugging,
# not what is searched, so no tool needs to expose them as fields. The GUI
# may still pass them itself (several tools force ``--detail``).
COMMON_CLI_SWITCHES: Mapping[str, str] = MappingProxyType({
    '--help': 'The GUI shows its own help text.',
    '--debug': 'Diagnostic verbosity; the GUI has a Diagnostics view.',
    '--detail': 'The GUI chooses the detail level its renderers need.',
    '--color': 'Terminal colouring; not applicable to the GUI.',
    '--quiet': 'Terminal verbosity; not applicable to the GUI.',
})


def _frozen(mapping: Mapping[str, str] | None = None) -> Mapping[str, str]:
    return MappingProxyType(dict(mapping or {}))


@dataclass(frozen=True, slots=True)
class CliMapping:
    """How a tool's form maps onto one TD CLI command.

    ``argv_builder`` is the tool's existing argv translation function.
    ``positionals`` names the CLI positional arguments the tool fills in.
    ``hidden`` lists CLI options the GUI deliberately never exposes, with the
    reason. ``gaps`` lists CLI options the GUI does not expose *yet*, with
    the roadmap item that will add them. ``samples`` are extra draft values
    that steer the argv builder down branches the parity check would
    otherwise miss (e.g. a cargo-mode select that emits one of three flags).
    """

    command: str
    argv_builder: Callable[..., list[str]]
    positionals: tuple[str, ...] = ()
    hidden: Mapping[str, str] = field(default_factory=_frozen)
    gaps: Mapping[str, str] = field(default_factory=_frozen)
    samples: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """One GUI tool (page)."""

    tool_id: str
    label: str
    group: ToolGroup
    icon: str
    summary: str
    build_workspace: Callable[['AppShell'], None] | None = None
    # Input-only tools have no Results/Diagnostics views of their own.
    input_only: bool = False
    # Whether the tool's run button runs anything.
    executable: bool = True
    # The run button's text, said as the task it performs.
    action_label: str = 'Run'
    # Draft fields that mean "where I am now", filled from the header's
    # location: (system key, station key, combined key). Unused ones are ''.
    origin_keys: tuple[str, str, str] | None = None
    cli: CliMapping | None = None


_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        tool_id='home',
        label='Home',
        group='home',
        icon='home',
        summary='Where you are, what to do next, and your recent searches.',
        build_workspace=workspaces.build_home_workspace,
        input_only=True,
        executable=False,
    ),
    ToolSpec(
        tool_id='run',
        label='Run',
        group='plan',
        icon='route',
        summary='Plan a multi-hop trade route for your ship.',
        build_workspace=workspaces.build_run_workspace,
        action_label='Plan route',
        origin_keys=('startSystem', 'startStation', 'starting'),
        cli=CliMapping(
            command='run',
            argv_builder=build_run_argv,
            hidden=_frozen({
                '--checklist': (
                    'Replaced by the GUI route checklist (Start this route).'
                ),
                '--raw': 'Plain-text terminal output; the GUI renders routes.',
                '--80col': 'Terminal width control; not applicable.',
            }),
        ),
    ),
    ToolSpec(
        tool_id='buy',
        label='Buy',
        group='find',
        icon='shopping_cart',
        summary='Find where to buy a commodity or ship near you.',
        build_workspace=workspaces.build_buy_sell_workspace,
        action_label='Find sellers',
        origin_keys=('near', '', ''),
        cli=CliMapping(
            command='buy',
            argv_builder=build_buy_argv,
            positionals=('name',),
        ),
    ),
    ToolSpec(
        tool_id='sell',
        label='Sell',
        group='find',
        icon='sell',
        summary='Find the best place to sell a commodity near you.',
        build_workspace=workspaces.build_buy_sell_workspace,
        action_label='Find buyers',
        origin_keys=('near', '', ''),
        cli=CliMapping(
            command='sell',
            argv_builder=build_sell_argv,
            positionals=('item',),
        ),
    ),
    ToolSpec(
        tool_id='trade',
        label='Direct Trade',
        group='plan',
        icon='swap_horiz',
        summary='Compare trades between two markets, or within one system.',
        build_workspace=workspaces.build_trade_workspace,
        action_label='Compare trades',
        origin_keys=('originSystem', 'originStation', 'origin'),
        cli=CliMapping(
            command='direct',
            argv_builder=build_trade_argv,
            positionals=('origin', 'dest'),
            samples=(
                {'cargoMode': 'fill'},
                {'cargoMode': 'load'},
                {'cargoMode': 'full'},
                {'local': True},
                {'local': False, 'reverse': True},
            ),
        ),
    ),
    ToolSpec(
        tool_id='local',
        label='Local',
        group='find',
        icon='radar',
        summary='List systems and stations around a system.',
        build_workspace=workspaces.build_local_workspace,
        action_label='Search nearby',
        origin_keys=('near', '', ''),
        cli=CliMapping(
            command='local',
            argv_builder=build_local_argv,
            positionals=('near',),
        ),
    ),
    ToolSpec(
        tool_id='market',
        label='Market',
        group='find',
        icon='storefront',
        summary="Show one station's market.",
        build_workspace=workspaces.build_market_workspace,
        action_label='Show market',
        cli=CliMapping(
            command='market',
            argv_builder=build_market_argv,
            positionals=('origin',),
            samples=({'mode': 'buying'}, {'mode': 'selling'}),
        ),
    ),
    ToolSpec(
        tool_id='browse',
        label='Browse',
        group='find',
        icon='travel_explore',
        summary='Look up a station, a system or a commodity.',
        build_workspace=workspaces.build_browse_workspace,
        # Reads the database directly: nothing to run, so no results pane.
        input_only=True,
        executable=False,
    ),
    ToolSpec(
        tool_id='nav',
        label='Nav',
        group='plan',
        icon='explore',
        summary='Plot a jump route between two systems.',
        build_workspace=workspaces.build_nav_workspace,
        action_label='Plot route',
        origin_keys=('starting', '', ''),
        cli=CliMapping(
            command='nav',
            argv_builder=build_nav_argv,
            positionals=('starting', 'ending'),
        ),
    ),
    ToolSpec(
        tool_id='olddata',
        label='Old Data',
        group='data',
        icon='history',
        summary='Find stations whose market data needs refreshing.',
        build_workspace=workspaces.build_olddata_workspace,
        action_label='Find stale data',
        cli=CliMapping(
            command='olddata',
            argv_builder=build_olddata_argv,
        ),
    ),
    ToolSpec(
        tool_id='import',
        label='Import',
        group='data',
        icon='cloud_download',
        summary='Download or import market and galaxy data.',
        # Import owns its whole pane (live progress and log) and is built by
        # the shell itself rather than through a workspace factory.
        build_workspace=None,
        input_only=True,
        cli=CliMapping(
            command='import',
            argv_builder=build_import_argv,
            positionals=('filename',),
            samples=tuple({'source': source} for source in IMPORT_SOURCES),
        ),
    ),
    ToolSpec(
        tool_id='export',
        label='Export',
        group='data',
        icon='file_download',
        summary='Save the database as CSV files.',
        build_workspace=workspaces.build_export_workspace,
        action_label='Export',
        cli=CliMapping(
            command='export',
            argv_builder=build_export_argv,
            hidden=_frozen({
                '--all-tables': 'The GUI names every table it wants.',
            }),
        ),
    ),
    ToolSpec(
        tool_id='maintenance',
        label='Maintenance',
        group='data',
        icon='build',
        summary='Look after the database, and see where your files are.',
        build_workspace=workspaces.build_maintenance_workspace,
        action_label='Start',
        cli=CliMapping(
            command='buildcache',
            argv_builder=build_rebuild_argv,
            hidden=_frozen({
                '--sql': 'Developer option: a different schema file.',
                '--prices': 'Accepted but no longer read by buildcache.',
            }),
        ),
    ),
    ToolSpec(
        tool_id='settings',
        label='Settings',
        group='app',
        icon='settings',
        summary='GUI preferences.',
        build_workspace=workspaces.build_settings_workspace,
        input_only=True,
        executable=False,
    ),
)

# TD CLI commands with no GUI tool yet, and why. The parity test requires
# every CLI command to be either mapped by a tool or listed here.
UNMAPPED_CLI_COMMANDS: Mapping[str, str] = MappingProxyType({
    'trade': "Alias of 'direct'; covered by the Direct Trade tool.",
})


TOOLS: Mapping[str, ToolSpec] = MappingProxyType(
    {tool.tool_id: tool for tool in _TOOLS}
)


def get_tool(tool_id: str | None) -> ToolSpec | None:
    """Return the tool registered under ``tool_id``, if any."""
    if tool_id is None:
        return None
    return TOOLS.get(str(tool_id))


def tool_label(tool_id: str | None, default: str = 'Command') -> str:
    """Display label for a tool id, tolerating unknown or missing ids."""
    if not tool_id:
        return default
    tool = get_tool(tool_id)
    return tool.label if tool is not None else str(tool_id).title()


def tool_options() -> dict[str, str]:
    """``{tool_id: label}`` in registry order, for selectors."""
    return {tool.tool_id: tool.label for tool in _TOOLS}


def tools_in_group(group: ToolGroup) -> tuple[ToolSpec, ...]:
    return tuple(tool for tool in _TOOLS if tool.group == group)


def is_input_only(tool_id: str | None) -> bool:
    tool = get_tool(tool_id)
    return tool is not None and tool.input_only
