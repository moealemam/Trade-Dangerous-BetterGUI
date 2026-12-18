"""Where data can be imported from, and the options each source takes.

One entry per source, read by the Import page, by the argv builder and by the
parity test, so an option can't be on one and missing from another.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal

# The source whose options keep their own names in the saved draft. The others
# are prefixed, because several share a name ("file").
DEFAULT_SOURCE = 'eddblink'


@dataclass(frozen=True, slots=True)
class ImportOption:
    """One field. ``name`` is the plugin option or command-line flag."""

    name: str
    label: str
    help: str
    kind: Literal['flag', 'text', 'number'] = 'flag'
    # Unticked again after each run, because repeating it by accident hurts.
    once: bool = False


@dataclass(frozen=True, slots=True)
class ImportSource:
    source_id: str
    label: str
    summary: str
    plugin: str | None
    options: tuple[ImportOption, ...] = ()
    # Options always passed, and those deliberately not offered (with why).
    fixed: tuple[str, ...] = ()
    hidden: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    # At least one of these must be filled in.
    needs_one_of: tuple[str, ...] = ()
    note: str = ''

    def key(self, option: ImportOption) -> str:
        """The option's name in the saved draft."""
        if self.source_id == DEFAULT_SOURCE:
            return option.name
        return f'{self.source_id}.{option.name}'


_EDDBLINK_ONLY = 'Only update {}, instead of everything. Untick All to use this.'

EDDBLINK_TABLES: tuple[ImportOption, ...] = (
    ImportOption('listings', 'Prices', _EDDBLINK_ONLY.format('market prices')),
    ImportOption('station', 'Stations', _EDDBLINK_ONLY.format('stations')),
    ImportOption('system', 'Systems', _EDDBLINK_ONLY.format('systems')),
    ImportOption('item', 'Commodities', _EDDBLINK_ONLY.format('commodities')),
    ImportOption('ship', 'Ships', _EDDBLINK_ONLY.format('ships')),
    ImportOption(
        'shipvend', 'Shipyards', _EDDBLINK_ONLY.format('which shipyards sell what'),
    ),
    ImportOption(
        'skipvend', 'Skip shipyards',
        "Don't update which shipyards sell what. Saves time if you never look "
        'for ships.',
    ),
)

_SPANSH_HIDDEN = MappingProxyType({
    'progress_compact': 'Terminal progress style; the GUI draws its own.',
    'listener_mode': 'For servers running the EDDN listener.',
    'log_interval': 'For servers running the EDDN listener.',
    'edcd_commodity': 'Developer override of a reference file.',
    'edcd_shipyard': 'Developer override of a reference file.',
    'edcd_rares': 'Developer override of a reference file.',
    'skip_galaxy': 'Developer option: reference files only.',
    'only_system': 'Developer option: still reads the whole dump.',
    'debug_trace': 'Developer option: writes a decision log.',
})

IMPORT_SOURCES: Mapping[str, ImportSource] = MappingProxyType({
    source.source_id: source for source in (
        ImportSource(
            'eddblink', 'Community prices (EDDBlink)',
            'Prices reported by players, refreshed through the day. The usual '
            'choice.',
            'eddblink',
            # The Import page draws the everyday ones itself.
            EDDBLINK_TABLES,
        ),
        ImportSource(
            'legality', 'What stations prohibit (Spansh)',
            'Adds which goods are illegal where, so routes can leave them '
            'out. Your prices stay as they are.',
            'spansh',
            (
                ImportOption(
                    'recent', 'Only changes from the last day',
                    'About 1 GB instead of 4.6 GB. Enough if you did the full '
                    'import within the last day.',
                ),
                ImportOption(
                    'file', 'Local file (optional)',
                    'A galaxy_stations.json.gz you already downloaded.', 'text',
                ),
                ImportOption(
                    'url', 'Other address (optional)',
                    'Download from here instead of Spansh.', 'text',
                ),
            ),
            fixed=('legality',),
            note=(
                'Reads a 4.6 GB download as it arrives, without storing it. '
                'Allow about 10 minutes on a fast connection. Rules change '
                'when a station changes hands, so once a month or so is enough.'
            ),
        ),
        ImportSource(
            'spansh', 'Everything from Spansh',
            'Systems, stations, prices and prohibited goods from one daily '
            'dump.',
            'spansh',
            (
                ImportOption(
                    'maxage', 'Skip data older than (days)',
                    'Leave out station markets and shipyards not updated for '
                    'this many days.', 'number',
                ),
                ImportOption(
                    'force_baseline', 'Replace newer local prices too',
                    "Make every station match the dump, even where your own "
                    'data is newer.', once=True,
                ),
                ImportOption(
                    'no_edcd', 'Skip reference files',
                    "Don't refresh commodity and ship names from EDCD.",
                ),
                ImportOption(
                    'skip_stationitems', "Don't write the price CSV",
                    'Prices still go into the database. The CSV is large and '
                    'only needed to rebuild the database from files.',
                ),
                ImportOption(
                    'file', 'Local file (optional)',
                    'An unpacked galaxy_stations.json you already downloaded.',
                    'text',
                ),
                ImportOption(
                    'url', 'Other address (optional)',
                    'Download from here instead of Spansh.', 'text',
                ),
            ),
            hidden=_SPANSH_HIDDEN,
            note=(
                'Downloads 4.6 GB and unpacks it to about 31 GB in the '
                'temporary folder. Expect it to run for hours.'
            ),
        ),
        ImportSource(
            'journal', "The market you're docked at",
            'Reads the last commodity market you opened in the game.',
            'journal',
            note=(
                'Open the commodity market in the game first. The journal '
                "folder is set in Settings if it isn't found by itself."
            ),
        ),
        ImportSource(
            'edmc_batch', 'EDMC price files',
            'Loads a folder of .prices files saved by E:D Market Connector.',
            'edmc_batch',
            (
                ImportOption(
                    'folder', 'Folder', 'Every .prices file in it is read.', 'text',
                ),
                ImportOption(
                    'files', 'Files',
                    'Full paths, separated by semicolons.', 'text',
                ),
            ),
            needs_one_of=('folder', 'files'),
        ),
        ImportSource(
            'file', 'A .prices file or address',
            "Loads one file in Trade Dangerous's own older format.",
            None,
            (
                ImportOption('filename', 'File', 'Full path to the file.', 'text'),
                ImportOption(
                    '--url', 'Address',
                    'Download the file from here. With File filled in too, it '
                    'is saved there.', 'text',
                ),
                ImportOption(
                    '--download', "Download only, don't import",
                    'Just fetch the file.',
                ),
                ImportOption(
                    '--ignore-unknown', 'Skip names it doesn\'t know',
                    'Otherwise an unknown system, station or item stops the '
                    'import.',
                ),
                ImportOption(
                    '--merge-import', 'Merge with local prices',
                    "Only take prices newer than yours, and keep the rest of "
                    'each station.',
                ),
                ImportOption(
                    '--reset-all', 'Clear all prices first',
                    'Deletes every price in the database before loading the '
                    'file.', once=True,
                ),
            ),
            needs_one_of=('filename', '--url'),
        ),
    )
})


def selected_source(values: Mapping[str, Any]) -> ImportSource:
    return IMPORT_SOURCES.get(
        str(values.get('source') or ''), IMPORT_SOURCES[DEFAULT_SOURCE],
    )


def _filled(source: ImportSource, values: Mapping[str, Any]) -> dict[str, Any]:
    filled = {}
    for option in source.options:
        value = values.get(source.key(option))
        if isinstance(value, str):
            # Explorer's "Copy as path" puts quotes around it.
            value = value.strip().strip('"')
        if value not in (None, '', False):
            filled[option.name] = value
    return filled


def import_problems(values: Mapping[str, Any]) -> list[str]:
    """What has to be fixed before this import can start."""
    source = selected_source(values)
    filled = _filled(source, values)
    problems = []
    if source.needs_one_of and not any(n in filled for n in source.needs_one_of):
        labels = ' or '.join(
            option.label for option in source.options
            if option.name in source.needs_one_of
        )
        problems.append(f'{source.label} needs: {labels}.')
    if '--merge-import' in filled and '--reset-all' in filled:
        problems.append('Choose either merging or clearing first, not both.')
    if '--download' in filled and '--url' not in filled:
        problems.append('Download only needs an address.')
    for name, value in filled.items():
        if name in ('file', 'files', 'folder', 'url') and ',' in str(value):
            # The command line splits plugin options at commas.
            problems.append(f"A path or address with a comma can't be used: {value}")
    return problems


def clear_one_shot_options(values: dict[str, Any]) -> bool:
    """Untick the options that must not be repeated by accident."""
    keys = [
        source.key(option)
        for source in IMPORT_SOURCES.values()
        for option in source.options if option.once
    ]
    # Every key has to go, so don't stop at the first that was set.
    return bool([key for key in keys if values.pop(key, None)])


def source_argv(
    source: ImportSource,
    values: Mapping[str, Any],
    append_option: Callable[[list[str], str, Any], None],
    append_flag: Callable[[list[str], str, Any], None],
) -> list[str]:
    """The command-line arguments after ``import`` for any source."""
    argv: list[str] = []
    filled = _filled(source, values)
    if source.plugin is not None:
        append_option(argv, '-P', source.plugin)
        for name in source.fixed:
            append_option(argv, '-O', name)
        for option in source.options:
            if option.name in filled:
                value = filled[option.name]
                append_option(
                    argv, '-O',
                    option.name if option.kind == 'flag'
                    else f'{option.name}={value}',
                )
        return argv
    for option in source.options:
        if option.name not in filled:
            continue
        if not option.name.startswith('-'):
            argv.append(str(filled[option.name]))
        elif option.kind == 'flag':
            append_flag(argv, option.name, True)
        else:
            append_option(argv, option.name, filled[option.name])
    return argv
