"""Command-line help for the GUI: the equivalent command, and what options mean.

Both come from the CLI itself, so they can't drift from it. The option text is
the argparse help each command already declares, and which options a tool's form
reaches is found by running the tool's own argv builder, the same way the parity
test does.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
import inspect
import re
from typing import Any

from tradedangerous import commands
from tradedangerous.commands import parsing

from .tools.registry import CliMapping, get_tool

PROGRAM = 'trade'
_PLAIN = re.compile(r'[\w@%+=:,./\\-]+')


@dataclass(frozen=True, slots=True)
class OptionHelp:
    """One command-line option a form can set."""

    flag: str
    aliases: tuple[str, ...]
    help: str
    metavar: str = ''

    @property
    def usage(self) -> str:
        names = ', '.join((self.flag, *self.aliases))
        return f'{names} {self.metavar}'.strip()


def quote(argument: str) -> str:
    """One argument as a shell would need it, for cmd, PowerShell and sh alike."""
    if argument and _PLAIN.fullmatch(argument):
        return argument
    return '"' + argument.replace('"', '\\"') + '"'


def command_text(argv: Sequence[str]) -> str:
    """The CLI line for an argv the GUI built, which starts with a script name."""
    return ' '.join([PROGRAM, *(quote(str(part)) for part in argv[1:])])


# -- what a form reaches ----------------------------------------------------

class _AnyValue(dict):
    """A draft stand-in: every field is filled, unless a sample says otherwise."""

    def __init__(self, overrides: Mapping[str, Any]) -> None:
        super().__init__(overrides)

    def get(self, key: str, default: Any = None) -> Any:  # noqa: ARG002
        return self[key] if key in self else 'x'


def emitted_flags(mapping: CliMapping) -> set[str]:
    """Every option the tool's argv builder can produce, across its samples."""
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
            kwargs['split_search_terms'] = lambda value: ['x']  # noqa: ARG005
        if 'effective_capacity' in params:
            kwargs['effective_capacity'] = 1
        argv = mapping.argv_builder(**kwargs)
        seen.update(
            token for token in argv
            if isinstance(token, str) and token.startswith('-')
        )
    return seen


def _flatten(options: Sequence[Any]) -> Iterator[Any]:
    for option in options:
        if isinstance(option, parsing.MutuallyExclusiveGroup):
            yield from _flatten(option.arguments)
        else:
            yield option


def _declared(command: str) -> list[Any]:
    module = commands.commandIndex[command]
    options = list(getattr(module, 'arguments', None) or [])
    options += list(getattr(module, 'switches', None) or [])
    return list(_flatten(options))


@lru_cache(maxsize=None)
def option_help(tool_id: str) -> tuple[OptionHelp, ...]:
    """Help for each option the tool's form can set, in the CLI's own order."""
    tool = get_tool(tool_id)
    if tool is None or tool.cli is None:
        return ()
    reachable = emitted_flags(tool.cli)
    found = []
    for option in _declared(tool.cli.command):
        names = [str(name) for name in option.args]
        if not names[0].startswith('-'):
            continue
        long_names = [name for name in names if name.startswith('--')]
        flag = (long_names or names)[0]
        if not {flag, *names} & reachable:
            continue
        text = ' '.join(str(option.kwargs.get('help') or '').split())
        if not text:
            continue
        found.append(OptionHelp(
            flag=flag,
            aliases=tuple(name for name in names if name != flag),
            help=text,
            metavar=str(option.kwargs.get('metavar') or ''),
        ))
    return tuple(found)
