"""The Export and Maintenance pages, and the work only they do."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from nicegui import ui
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tradedangerous.db import legality
from tradedangerous.db.orm_models import Station, System
from tradedangerous.db.paths import resolve_data_dir, resolve_tmp_dir

from . import feedback
from .profiles import CommandDraft
from .shared_draft_helpers import DraftValueHelper

# Table, what it's called on the page, and what it holds.
EXPORT_TABLES: tuple[tuple[str, str, str], ...] = (
    ('System', 'Systems', 'Names and coordinates.'),
    ('Station', 'Stations', 'Services, pad size and distance from the star.'),
    ('StationItem', 'Prices', 'Every market. By far the largest file.'),
    ('Item', 'Commodities', 'Names and categories.'),
    ('Category', 'Categories', 'Commodity categories.'),
    ('Ship', 'Ships', 'Names and prices.'),
    ('ShipVendor', 'Shipyards', 'Which stations sell which ships.'),
    ('StationProhibited', 'Prohibited goods', 'What is illegal at each station.'),
    ('StationLegality', 'Legality dates', 'When each station\'s rules were read.'),
    ('FDevShipyard', 'Ship codes', "The game's internal ship names."),
)

MAINTENANCE_ACTIONS: dict[str, str] = {
    'optimize': 'Optimise the database',
    'rebuild': 'Rebuild the database from CSV files',
}


def open_folder(path: Path) -> None:
    """Show a folder in the system's file manager."""
    if not path.is_dir():
        feedback.warning(f'That folder does not exist: {path}')
        return
    try:
        if sys.platform == 'win32':
            os.startfile(path)  # noqa: S606 - a folder, checked above
        else:
            opener = 'open' if sys.platform == 'darwin' else 'xdg-open'
            subprocess.Popen([opener, str(path)])  # noqa: S603
    except OSError as exc:
        feedback.error('The folder could not be opened', detail=str(exc))


def size_text(size: int) -> str:
    for unit, scale in (('GB', 1 << 30), ('MB', 1 << 20), ('KB', 1 << 10)):
        if size >= scale:
            return f'{size / scale:,.1f} {unit}'
    return f'{size:,} bytes'


def export_folder(values: dict[str, Any]) -> Path:
    """Where an export goes; the CLI's default is the data folder."""
    chosen = str(values.get('path') or '').strip().strip('"')
    return Path(chosen) if chosen else resolve_data_dir()


# -- what the worker runs ----------------------------------------------------

def optimize_database(engine: Engine) -> list[dict[str, str]]:
    """Give unused space back and refresh the query planner's statistics."""
    if engine.dialect.name != 'sqlite':
        raise NotImplementedError(
            'Optimising from here is only for SQLite. A database server has '
            'its own tools for this.'
        )
    path = Path(str(engine.url.database))
    before = path.stat().st_size
    # VACUUM refuses to run inside a transaction.
    with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as db:
        db.execute(text('VACUUM'))
        db.execute(text('ANALYZE'))
        db.execute(text('PRAGMA wal_checkpoint(TRUNCATE)'))
    after = path.stat().st_size
    return [
        {'step': 'Size before', 'result': size_text(before)},
        {'step': 'Size after', 'result': size_text(after)},
    ]


def exported_files(values: dict[str, Any]) -> list[dict[str, Any]]:
    """The files an export just wrote."""
    folder = export_folder(values)
    chosen = set(export_tables(values))
    return [
        {
            'table': label, 'file': path.name, 'size': path.stat().st_size,
        }
        for name, label, _help in EXPORT_TABLES
        if name in chosen and (path := folder / f'{name}.csv').exists()
    ]


def export_tables(values: dict[str, Any]) -> list[str]:
    """The tables ticked; all but the huge price table to begin with."""
    chosen = values.get('tables')
    if chosen is None:
        return [name for name, _, _ in EXPORT_TABLES if name != 'StationItem']
    wanted = set(str(chosen).split(','))
    return [name for name, _, _ in EXPORT_TABLES if name in wanted]


# -- pages -------------------------------------------------------------------

class ExportWorkspace(DraftValueHelper):
    def __init__(
        self, draft: CommandDraft, *, on_changed: Callable[[], None],
    ) -> None:
        self.draft = draft
        self.on_changed = on_changed

    def build(self) -> None:
        values = self.draft.main_values
        with ui.card().classes('w-full gap-3'):
            ui.label('Export to CSV')
            ui.label(
                'Writes one file per table, for a spreadsheet or for another '
                'program.'
            ).classes('text-sm text-gray-600')
            with ui.row().classes('w-full gap-x-6 gap-y-1'):
                chosen = export_tables(values)
                for name, label, help_text in EXPORT_TABLES:
                    ui.checkbox(
                        label, value=name in chosen,
                        on_change=lambda event, name=name: self._choose(
                            name, event.value,
                        ),
                    ).classes('w-40').tooltip(help_text)
        with ui.card().classes('w-full gap-3'):
            ui.label('Save to')
            ui.input(
                'Folder', value=self._text_value(values, 'path'),
                placeholder=str(resolve_data_dir()),
                on_change=lambda event: self._set_text(values, 'path', event.value),
            ).classes('w-full').tooltip('Full path to a folder that exists.')
            ui.label(
                'Left empty, files go to the data folder and replace the CSV '
                'files there. Those are what "Rebuild" on the Maintenance '
                'page reads.'
            ).classes('text-sm text-gray-600')
            with ui.row().classes('w-full items-center gap-4'):
                ui.checkbox(
                    "Don't keep empty files",
                    value=self._bool_value(values, 'deleteEmpty'),
                    on_change=lambda event: self._set_bool(
                        values, 'deleteEmpty', event.value,
                    ),
                )
                ui.button(
                    'Open folder', icon='folder_open',
                    on_click=lambda: open_folder(export_folder(values)),
                ).props('flat no-caps')

    def _choose(self, name: str, wanted: bool) -> None:
        chosen = set(export_tables(self.draft.main_values))
        (chosen.add if wanted else chosen.discard)(name)
        self.draft.main_values['tables'] = ','.join(
            table for table, _, _ in EXPORT_TABLES if table in chosen
        )
        self.on_changed()


@dataclass(frozen=True, slots=True)
class Fact:
    label: str
    value: str
    folder: Path | None = None


def database_facts(engine: Engine) -> list[Fact]:
    """What the Maintenance page says about the database. May take a moment."""
    url = engine.url
    facts = []
    if engine.dialect.name == 'sqlite':
        path = Path(str(url.database)).resolve()
        size = size_text(path.stat().st_size) if path.exists() else 'not created yet'
        facts += [
            Fact('Database', f'SQLite, {size}'),
            Fact('File', str(path), path.parent),
        ]
    else:
        facts += [
            Fact('Database', f'{engine.dialect.name} {url.host or ""}'.strip()),
            Fact('Name', str(url.database)),
        ]
    try:
        with Session(engine) as session:
            systems = session.scalar(select(func.count()).select_from(System))
            stations = session.scalar(select(func.count()).select_from(Station))
            known = legality.coverage(session)
        facts.append(Fact('Contents', f'{systems:,} systems, {stations:,} stations'))
        facts.append(Fact('Legality', coverage_text(known)))
    except SQLAlchemyError:
        facts.append(Fact('Contents', 'Nothing yet. Run an import first.'))
    data, temporary = resolve_data_dir(), resolve_tmp_dir()
    facts += [
        Fact('Data folder', str(data), data),
        Fact('Temporary files', str(temporary), temporary),
    ]
    logs = data.parent / 'logs'
    if logs.is_dir():
        facts.append(Fact('Logs', str(logs), logs))
    return facts


def coverage_text(known: legality.Coverage) -> str:
    if not known.stations or known.newest is None:
        return 'Not known for any station'
    return (
        f'Known for {known.stations:,} stations, newest {known.newest:%d %b %Y}'
    )


class MaintenanceWorkspace(DraftValueHelper):
    def __init__(
        self,
        draft: CommandDraft,
        *,
        engine: Engine | None,
        on_changed: Callable[[], None],
    ) -> None:
        self.draft = draft
        self.engine = engine
        self.on_changed = on_changed
        self._facts: Any = None

    def build(self) -> None:
        values = self.draft.main_values
        with ui.card().classes('w-full gap-2'):
            ui.label('Your data')
            self._facts = ui.element('dl').classes('td-facts')
            with self._facts:
                ui.label('Reading...').classes('text-sm')
        with ui.card().classes('w-full gap-2'):
            ui.label('Maintenance')
            ui.radio(
                MAINTENANCE_ACTIONS,
                value=values.get('action') or 'optimize',
                on_change=lambda event: self._set_text(
                    values, 'action', event.value,
                ),
            )
            ui.label(
                'Optimise gives back unused disk space and speeds up '
                'searches. It needs as much free space as the database '
                'itself, and takes a few minutes.'
            ).classes('text-sm text-gray-600')
            ui.label(
                'Rebuild starts the database again from the CSV files in the '
                'data folder. Anything not in them is lost, which usually '
                'includes all prices. Only needed if the database is damaged.'
            ).classes('text-sm text-gray-600')
            ui.checkbox(
                "Rebuild: skip names it doesn't know",
                value=self._bool_value(values, 'ignoreUnknown'),
                on_change=lambda event: self._set_bool(
                    values, 'ignoreUnknown', event.value,
                ),
            ).tooltip('Otherwise a bad line in a CSV file stops the rebuild.')
        ui.timer(0.05, self._load_facts, once=True)

    async def _load_facts(self) -> None:
        if not isinstance(self.engine, Engine):
            facts = [Fact('Database', 'Not available')]
        else:
            facts = await asyncio.to_thread(database_facts, self.engine)
        if self._facts.is_deleted:
            return
        self._facts.clear()
        with self._facts:
            for fact in facts:
                with ui.element('div'):
                    with ui.element('dt'):
                        ui.label(fact.label)
                    with ui.element('dd'):
                        ui.label(fact.value).classes('td-selectable')
                        if fact.folder is not None:
                            ui.button(
                                icon='folder_open',
                                on_click=lambda folder=fact.folder: (
                                    open_folder(folder)
                                ),
                            ).props(
                                'flat round dense size=sm '
                                'aria-label="Open folder"'
                            )
