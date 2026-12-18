"""GUI ↔ CLI parity: nothing a player needs should require the CLI.

For every Trade Dangerous command, every CLI option must be one of:

* emitted by the owning GUI tool's argv builder (reachable from the GUI);
* deliberately hidden by that tool, with a reason;
* a tracked gap, naming the roadmap item that will close it;
* a common presentation switch shared by every command.

Adding a CLI option without deciding its GUI story fails this test, and so
does closing a gap without removing it from the registry's gap list.
"""

from __future__ import annotations

from importlib import import_module
import inspect
from pathlib import Path
from collections.abc import Iterator, Mapping
from typing import Any

import pytest

from tradedangerous import commands, plugins
from tradedangerous.commands import parsing
from tradedangerous.guiapp.import_sources import IMPORT_SOURCES
from tradedangerous.guiapp.import_view import IMPORT_OPTION_FIELDS
from tradedangerous.guiapp.td_exec_import import EDDBLINK_OPTION_ORDER
from tradedangerous.guiapp.tools import (
    COMMON_CLI_SWITCHES,
    TOOLS,
    UNMAPPED_CLI_COMMANDS,
    CliMapping,
)
from tradedangerous.plugins import eddblink_plug


MAPPED_TOOLS = [tool for tool in TOOLS.values() if tool.cli is not None]


def _flatten(options: list[Any]) -> Iterator[Any]:
    for option in options:
        if isinstance(option, parsing.MutuallyExclusiveGroup):
            yield from _flatten(option.arguments)
        else:
            yield option


def _cli_surface(command: str) -> tuple[dict[str, str], list[str]]:
    """Return ({alias: canonical flag}, [positional names]) for a command."""
    module = commands.commandIndex[command]
    declared = list(getattr(module, 'arguments', None) or [])
    declared += list(getattr(module, 'switches', None) or [])
    aliases: dict[str, str] = {}
    positionals: list[str] = []
    for option in _flatten(declared):
        names = list(option.args)
        if not names[0].startswith('-'):
            positionals.append(names[0])
            continue
        long_names = [name for name in names if name.startswith('--')]
        canonical = (long_names or names)[0]
        for name in names:
            aliases[name] = canonical
    return aliases, positionals


class _AnyValue(dict):
    """Draft stand-in: every field is filled, unless a sample overrides it."""

    def __init__(self, overrides: Mapping[str, Any]) -> None:
        super().__init__(overrides)

    def get(self, key: str, default: Any = None) -> Any:  # noqa: ARG002
        return self[key] if key in self else 'x'


def _emitted_flags(mapping: CliMapping) -> set[str]:
    """Every option the argv builder can emit, across its samples."""
    seen: set[str] = set()

    def record(argv: list[str], option: str, value: Any) -> None:  # noqa: ARG001
        seen.add(option)

    params = inspect.signature(mapping.argv_builder).parameters
    for sample in ({}, *mapping.samples):
        kwargs: dict[str, Any] = {'resolved': _AnyValue(sample)}
        if 'append_option' in params:
            kwargs['append_option'] = record
        if 'append_flag' in params:
            kwargs['append_flag'] = record
        if 'split_search_terms' in params:
            kwargs['split_search_terms'] = lambda value: ['x']
        if 'effective_capacity' in params:
            kwargs['effective_capacity'] = 1
        argv = mapping.argv_builder(**kwargs)
        seen.update(
            token for token in argv
            if isinstance(token, str) and token.startswith('-')
        )
    return seen


def test_every_cli_command_has_a_gui_story():
    mapped = {tool.cli.command for tool in MAPPED_TOOLS}
    unaccounted = set(commands.commandIndex) - mapped - set(UNMAPPED_CLI_COMMANDS)
    assert not unaccounted, (
        f'CLI commands with no GUI tool and no reason: {sorted(unaccounted)}. '
        'Map them in guiapp/tools/registry.py or list them in '
        'UNMAPPED_CLI_COMMANDS.'
    )
    stale = set(UNMAPPED_CLI_COMMANDS) & mapped
    assert not stale, f'Commands both mapped and listed as unmapped: {stale}'
    unknown = set(UNMAPPED_CLI_COMMANDS) - set(commands.commandIndex)
    assert not unknown, f'UNMAPPED_CLI_COMMANDS names unknown commands: {unknown}'


@pytest.mark.parametrize('tool', MAPPED_TOOLS, ids=lambda tool: tool.tool_id)
def test_tool_covers_every_cli_option(tool):
    mapping = tool.cli
    aliases, positionals = _cli_surface(mapping.command)
    canonical_flags = set(aliases.values())

    emitted = {aliases.get(flag, flag) for flag in _emitted_flags(mapping)}
    hidden, gaps = set(mapping.hidden), set(mapping.gaps)

    unknown_emitted = emitted - canonical_flags - set(COMMON_CLI_SWITCHES)
    assert not unknown_emitted, (
        f'{tool.tool_id} emits options {mapping.command!r} does not accept: '
        f'{sorted(unknown_emitted)}'
    )

    # Declared positionals must match the CLI exactly (and are reachable).
    declared_positionals = set(mapping.positionals) | (gaps & set(positionals))
    assert declared_positionals == set(positionals), (
        f'{tool.tool_id}: CLI positionals {positionals} vs GUI '
        f'{sorted(declared_positionals)}'
    )

    uncovered = canonical_flags - emitted - hidden - gaps
    assert not uncovered, (
        f'{tool.tool_id}: CLI options with no GUI field, hidden reason or '
        f'tracked gap: {sorted(uncovered)}'
    )

    closed_gaps = (gaps - set(positionals)) & emitted
    assert not closed_gaps, (
        f'{tool.tool_id}: gaps now emitted by the GUI; remove them from '
        f'the gap list: {sorted(closed_gaps)}'
    )
    hidden_but_emitted = hidden & emitted
    assert not hidden_but_emitted, (
        f'{tool.tool_id}: options marked hidden are emitted: '
        f'{sorted(hidden_but_emitted)}'
    )
    stale = (hidden | gaps) - canonical_flags - set(positionals)
    assert not stale, (
        f'{tool.tool_id}: hidden/gap entries the CLI no longer has: '
        f'{sorted(stale)}'
    )


def test_every_hidden_option_and_gap_has_a_reason():
    for tool in MAPPED_TOOLS:
        for option, reason in {**tool.cli.hidden, **tool.cli.gaps}.items():
            assert reason.strip(), f'{tool.tool_id}: {option} has no reason'


def test_import_forwards_only_real_eddblink_options():
    # An unknown -O value makes eddblink reject the whole import.
    assert set(EDDBLINK_OPTION_ORDER) == set(
        eddblink_plug.ImportPlugin.pluginOptions
    )


IMPORT_PLUGINS = sorted(
    path.stem.removesuffix('_plug')
    for path in Path(plugins.__path__[0]).glob('*_plug.py')
)


@pytest.mark.parametrize('plugin', IMPORT_PLUGINS)
def test_every_import_plugin_and_option_is_on_the_import_page(plugin):
    sources = [s for s in IMPORT_SOURCES.values() if s.plugin == plugin]
    assert sources, f'No Import source uses the {plugin} plugin.'
    module = import_module(f'tradedangerous.plugins.{plugin}_plug')
    accepted = set(module.ImportPlugin.pluginOptions)

    offered = {o.name for s in sources for o in s.options}
    offered |= {name for s in sources for name in s.fixed}
    hidden = {name: why for s in sources for name, why in s.hidden.items()}
    if plugin == 'eddblink':
        offered |= {option for _label, option in IMPORT_OPTION_FIELDS}

    assert offered <= accepted, f'Not {plugin} options: {sorted(offered - accepted)}'
    uncovered = accepted - offered - set(hidden)
    assert not uncovered, (
        f'{plugin} options with no Import field or reason: {sorted(uncovered)}'
    )
    assert not offered & set(hidden)
    assert set(hidden) <= accepted
    assert all(why.strip() for why in hidden.values())


def test_no_gaps_are_left():
    assert {tool.tool_id: dict(tool.cli.gaps) for tool in MAPPED_TOOLS
            if tool.cli.gaps} == {}
