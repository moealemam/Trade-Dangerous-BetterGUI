"""Which goods a station prohibits, and whether we know.

The faction controlling a station decides what may be sold there, so legality
belongs to a station and a commodity together. Two tables hold it:

* ``StationProhibited``: one row per (station, commodity) that is illegal.
* ``StationLegality``: one row per station whose list we have, and its age.

The second is what separates "nothing is prohibited here" from "we don't
know": a station without a row there is unknown, never assumed legal.

Databases made before these tables existed have neither. Importers add them
(``ensure_schema``); anything that only reads treats them as "unknown".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, NamedTuple

from sqlalchemy import delete, func, insert, inspect, literal, select, tuple_
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tradedangerous import corrections
from .paths import resolve_data_dir
from .orm_models import Base, Item, Station, StationLegality, StationProhibited

# 'known' leaves out goods known to be illegal at the buyer. 'strict' also
# leaves out buyers whose legality is unknown.
Mode = Literal['known', 'strict']
Status = Literal['legal', 'illegal', 'unknown']

BACKUP_NAME = 'legality-backup.csv'
_TABLES = (StationLegality.__table__, StationProhibited.__table__)
# Keeps IN lists under SQLite's bound-variable limit.
_CHUNK = 400


class StationRules(NamedTuple):
    """One station's list, as reported at ``modified``."""

    station_id: int
    modified: datetime
    item_ids: tuple[int, ...]


def _chunks(values: Sequence[Any], size: int = _CHUNK) -> Iterator[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start:start + size]


# -- schema ------------------------------------------------------------------

def ensure_schema(engine: Engine) -> None:
    """Add the tables to a database that predates them."""
    Base.metadata.create_all(engine, tables=list(_TABLES), checkfirst=True)


def has_tables(session: Session) -> bool:
    names = inspect(session.connection()).get_table_names()
    # MariaDB may fold table names to lower case.
    present = {name.lower() for name in names}
    return all(table.name.lower() in present for table in _TABLES)


def has_data(session: Session) -> bool:
    """Whether any station's legality is known at all."""
    return has_tables(session) and session.execute(
        select(StationLegality.station_id).limit(1)
    ).first() is not None


class Coverage(NamedTuple):
    stations: int
    newest: datetime | None


def coverage(session: Session) -> Coverage:
    if not has_tables(session):
        return Coverage(0, None)
    count, newest = session.execute(
        select(func.count(), func.max(StationLegality.modified))
    ).one()
    return Coverage(int(count or 0), newest)


# -- filtering ---------------------------------------------------------------

def sale_filters(mode: Mode | None, station_column: Any, item_column: Any) -> list[Any]:
    """Conditions that keep only goods that may be sold at the station."""
    if mode is None:
        return []
    filters = [~is_prohibited(station_column, item_column)]
    if mode == 'strict':
        filters.append(is_known(station_column))
    return filters


def is_prohibited(station_column: Any, item_column: Any) -> Any:
    return select(literal(1)).where(
        StationProhibited.station_id == station_column,
        StationProhibited.item_id == item_column,
    ).exists()


def is_known(station_column: Any) -> Any:
    return select(literal(1)).where(
        StationLegality.station_id == station_column,
    ).exists()


def sale_filters_sql(mode: Mode | None, alias: str) -> list[str]:
    """``sale_filters`` as text, for hand-written SQL over StationItem."""
    if mode is None:
        return []
    clauses = [
        f'NOT EXISTS (SELECT 1 FROM {StationProhibited.__table__.name} lp '
        f'WHERE lp.station_id = {alias}.station_id '
        f'AND lp.item_id = {alias}.item_id)'
    ]
    if mode == 'strict':
        clauses.append(
            f'EXISTS (SELECT 1 FROM {StationLegality.__table__.name} ll '
            f'WHERE ll.station_id = {alias}.station_id)'
        )
    return clauses


def statuses(
    session: Session, pairs: Iterable[tuple[int, int]],
) -> dict[tuple[int, int], Status]:
    """The legality of selling each commodity at each (station, item) pair."""
    wanted = sorted(set(pairs))
    if not wanted or not has_tables(session):
        return dict.fromkeys(wanted, 'unknown')
    known: set[int] = set()
    for ids in _chunks(sorted({station for station, _item in wanted})):
        known.update(session.scalars(
            select(StationLegality.station_id)
            .where(StationLegality.station_id.in_(ids))
        ))
    illegal: set[tuple[int, int]] = set()
    for chunk in _chunks(wanted):
        illegal.update(
            (int(station), int(item)) for station, item in session.execute(
                select(StationProhibited.station_id, StationProhibited.item_id)
                .where(tuple_(
                    StationProhibited.station_id, StationProhibited.item_id,
                ).in_(chunk))
            )
        )
    return {
        pair: (
            'illegal' if pair in illegal
            else 'legal' if pair[0] in known else 'unknown'
        )
        for pair in wanted
    }


# -- storing -----------------------------------------------------------------

class ItemNames:
    """Match the commodity names other sources use to our item ids."""

    def __init__(self, session: Session) -> None:
        self._ids: dict[str, int] = {}
        self.unmatched: Counter[str] = Counter()
        self.learn(session.execute(select(Item.name, Item.item_id)))

    def learn(self, named_ids: Iterable[tuple[str, int]]) -> None:
        for name, item_id in named_ids:
            self._ids[corrections.normalize_str(str(name))] = int(item_id)

    def match(self, names: Iterable[Any]) -> tuple[int, ...]:
        found = set()
        for name in names:
            text = str(name)
            item_id = self._ids.get(corrections.normalize_str(text))
            if item_id is None:
                corrected = str(corrections.correctItem(text))
                item_id = self._ids.get(corrections.normalize_str(corrected))
            if item_id is None:
                self.unmatched[text] += 1
            else:
                found.add(item_id)
        return tuple(sorted(found))

    def unmatched_text(self) -> str:
        """The names nothing matched, for the import log; '' if none."""
        return ', '.join(
            f'{name} (×{count})' for name, count in self.unmatched.most_common()
        )


def _utc(when: datetime) -> datetime:
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def store(session: Session, rules: Iterable[StationRules]) -> int:
    """Replace each station's list, unless ours is newer. Returns how many.

    Stations must already be in the database. The caller commits.
    """
    latest: dict[int, StationRules] = {}
    for rule in rules:
        held = latest.get(rule.station_id)
        if held is None or _utc(rule.modified) >= _utc(held.modified):
            latest[rule.station_id] = rule
    written = 0
    for ids in _chunks(sorted(latest)):
        ours = {
            int(station): _utc(modified)
            for station, modified in session.execute(
                select(StationLegality.station_id, StationLegality.modified)
                .where(StationLegality.station_id.in_(ids))
            )
        }
        fresh = [
            latest[station] for station in ids
            if station not in ours
            or _utc(latest[station].modified) > ours[station]
        ]
        if not fresh:
            continue
        fresh_ids = [rule.station_id for rule in fresh]
        for model in (StationProhibited, StationLegality):
            session.execute(delete(model).where(model.station_id.in_(fresh_ids)))
        session.execute(insert(StationLegality), [
            {'station_id': rule.station_id, 'modified': _utc(rule.modified)}
            for rule in fresh
        ])
        pairs = [
            {'station_id': rule.station_id, 'item_id': item_id}
            for rule in fresh for item_id in rule.item_ids
        ]
        if pairs:
            session.execute(insert(StationProhibited), pairs)
        written += len(fresh)
    return written


# -- surviving a rebuild -----------------------------------------------------
# No other source can restore this data, so a reset must not lose it. It goes
# to a file beside the database and comes back once the stations have. The
# file also covers a rebuild that dies half way: whichever import next gets
# the stations loaded picks it up.

def _backup_path(engine: Engine) -> Path:
    """Beside an SQLite file; in the data folder for a database server."""
    if engine.dialect.name == 'sqlite' and engine.url.database:
        return Path(engine.url.database).resolve().parent / BACKUP_NAME
    return resolve_data_dir() / BACKUP_NAME


def backup(engine: Engine) -> int:
    """Save everything before a reset. Returns the stations saved."""
    try:
        with Session(engine) as session:
            if not has_data(session):
                return 0  # and leave any earlier, unrestored backup alone
            items: dict[int, list[str]] = {}
            for station, item in session.execute(
                select(StationProhibited.station_id, StationProhibited.item_id)
            ):
                items.setdefault(int(station), []).append(str(item))
            target = _backup_path(engine)
            partial = target.with_suffix('.tmp')
            count = 0
            with partial.open('w', encoding='utf-8', newline='') as stream:
                writer = csv.writer(stream)
                for station, modified in session.execute(
                    select(StationLegality.station_id, StationLegality.modified)
                ):
                    writer.writerow([
                        station, _utc(modified).isoformat(),
                        ' '.join(items.get(int(station), ())),
                    ])
                    count += 1
            partial.replace(target)
            return count
    finally:
        # Windows can't move a database file that is still open.
        engine.dispose()


def restore(session: Session) -> int:
    """Bring back a backup, for stations and goods that still exist."""
    engine = session.get_bind()
    source = _backup_path(engine)
    if not source.exists():
        return 0
    # An open SQLite transaction would not see tables added by another one.
    session.commit()
    ensure_schema(engine)
    stations = set(session.scalars(select(Station.station_id)))
    if not stations:
        return 0  # the rebuild has not got that far; keep the backup
    item_ids = set(session.scalars(select(Item.item_id)))
    with source.open('r', encoding='utf-8', newline='') as stream:
        rules = [
            StationRules(
                int(station), datetime.fromisoformat(modified),
                tuple(
                    item for item in map(int, items.split()) if item in item_ids
                ),
            )
            for station, modified, items in csv.reader(stream)
            if int(station) in stations
        ]
    written = store(session, rules)
    session.commit()
    source.unlink()
    return written
