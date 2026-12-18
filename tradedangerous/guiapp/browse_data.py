"""What the Browse pages know: stations, systems and commodities, from the DB.

These read the database directly, with no CLI command behind them. Each
function takes an open session and returns plain data, so the page can run them
on a worker thread and the tests can run them against a fixture database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tradedangerous.db import legality
from tradedangerous.db.orm_models import (
    Category, Item, Station, StationItem, StationLegality, System,
)
from tradedangerous.db.station_types import (
    DISPLAY_NAMES, fleet_carrier_state, settlement_state,
)

Kind = Literal['station', 'system', 'item']
KINDS: dict[str, str] = {
    'station': 'Station', 'system': 'System', 'item': 'Commodity',
}

# Rows kept per table. A galaxy has far more stations than anyone reads.
MAX_ROWS = 300
DEFAULT_RADIUS = 30.0
MAX_RADIUS = 500.0

SERVICES: tuple[tuple[str, str], ...] = (
    ('market', 'Market'), ('blackmarket', 'Black market'),
    ('shipyard', 'Shipyard'), ('outfitting', 'Outfitting'),
    ('rearm', 'Rearm'), ('refuel', 'Refuel'), ('repair', 'Repair'),
)


@dataclass(frozen=True, slots=True)
class Match:
    """One thing a name search found."""

    kind: str
    name: str
    system: str | None = None
    detail: str = ''


@dataclass(frozen=True, slots=True)
class Origin:
    """A system distances are measured from."""

    name: str
    x: float
    y: float
    z: float

    def distance(self, x: float, y: float, z: float) -> float:
        return math.dist((self.x, self.y, self.z), (x, y, z))


@dataclass(slots=True)
class StationPage:
    name: str
    system: str
    type_name: str
    ls_from_star: int | None
    pad: str
    planetary: str
    fleet_carrier: str
    settlement: str
    services: dict[str, str]
    age: float | None
    # Whether we know what the station prohibits, which is not the same as
    # it prohibiting nothing.
    legality_known: bool
    distance: float | None
    market: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class SystemPage:
    name: str
    x: float
    y: float
    z: float
    distance: float | None
    radius: float
    stations: list[dict[str, Any]] = field(default_factory=list)
    nearby: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class ItemPage:
    name: str
    category: str
    average: int | None
    rare_at: str | None
    origin: str | None
    radius: float | None
    buy: list[dict[str, Any]] = field(default_factory=list)
    sell: list[dict[str, Any]] = field(default_factory=list)

    @property
    def best_buy(self) -> int | None:
        return min((row['price'] for row in self.buy), default=None)

    @property
    def best_sell(self) -> int | None:
        return max((row['price'] for row in self.sell), default=None)

    @property
    def spread(self) -> int | None:
        """Most you could make per ton: the best sale less the best purchase.

        Only meaningful when both exist; it can be negative, and it ignores
        how far apart the two places are.
        """
        if self.best_buy is None or self.best_sell is None:
            return None
        return self.best_sell - self.best_buy


Page = StationPage | SystemPage | ItemPage


# -- helpers -----------------------------------------------------------------

def age_in_days(when: Any, now: datetime | None = None) -> float | None:
    """Days since a database timestamp (UTC), or None when there isn't one."""
    if not when:
        return None
    if not isinstance(when, datetime):
        try:
            when = datetime.fromisoformat(str(when))
        except ValueError:
            return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - when).total_seconds() / 86400)


def _like(text: str) -> str:
    escaped = text.replace('\\', '\\\\').replace('%', r'\%').replace('_', r'\_')
    return f'%{escaped}%'


def _origin(session: Session, name: str | None) -> Origin | None:
    if not name:
        return None
    row = session.execute(
        select(System.name, System.pos_x, System.pos_y, System.pos_z)
        .where(System.name == name)
    ).first()
    return None if row is None else Origin(
        str(row.name), row.pos_x, row.pos_y, row.pos_z,
    )


def _clean_radius(radius: float | None, default: float) -> float:
    try:
        value = float(radius) if radius is not None else default
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value) or value <= 0:
        return default
    return min(value, MAX_RADIUS)


def _box(origin: Origin, radius: float) -> list[Any]:
    """A cube around the origin, which an index can use before the exact test."""
    return [
        System.pos_x.between(origin.x - radius, origin.x + radius),
        System.pos_y.between(origin.y - radius, origin.y + radius),
        System.pos_z.between(origin.z - radius, origin.z + radius),
    ]


def _station_flags(station: Station) -> dict[str, str]:
    return {
        'planetary': station.planetary,
        'fleet': fleet_carrier_state(station.type_id),
        'settlement': settlement_state(station.type_id),
    }


# -- finding by name ---------------------------------------------------------

def find_names(
    session: Session, kind: str, text: str, limit: int = 12,
) -> list[Match]:
    """Things whose name contains the text, those that start with it first."""
    text = (text or '').strip()
    if not text or kind not in KINDS:
        return []
    pattern = _like(text)
    if kind == 'system':
        column = System.name
        query = select(System.name).where(column.like(pattern, escape='\\'))
    elif kind == 'item':
        column = Item.name
        query = select(Item.name).where(column.like(pattern, escape='\\'))
    else:
        column = Station.name
        query = (
            select(Station.name, System.name.label('system'))
            .join(System, System.system_id == Station.system_id)
            .where(column.like(pattern, escape='\\'))
        )
    starts = func.lower(column).like(
        _like(text.lower())[1:], escape='\\',
    )
    rows = session.execute(
        query.order_by(starts.desc(), func.length(column), column).limit(limit)
    ).all()
    if kind == 'station':
        return [Match(kind, row.name, row.system, row.system) for row in rows]
    return [Match(kind, row.name) for row in rows]


# -- pages -------------------------------------------------------------------

def load_page(
    session: Session,
    kind: str,
    name: str,
    *,
    system: str | None = None,
    origin: str | None = None,
    radius: float | None = None,
) -> Page | None:
    """The page for a thing, or None when the database has nothing by that name.

    ``origin`` is the system distances are measured from (usually where the
    player is). ``radius`` limits nearby systems, and for a commodity the
    markets considered.
    """
    if kind == 'station':
        return station_page(session, name, system, origin)
    if kind == 'system':
        return system_page(session, name, origin, radius)
    if kind == 'item':
        return item_page(session, name, origin, radius)
    return None


def station_page(
    session: Session, name: str, system: str | None, origin: str | None,
) -> StationPage | None:
    query = (
        select(Station, System.name.label('system_name'),
               System.pos_x, System.pos_y, System.pos_z)
        .join(System, System.system_id == Station.system_id)
        .where(Station.name == name)
        .order_by(System.name)
    )
    if system:
        query = query.where(System.name == system)
    row = session.execute(query).first()
    if row is None:
        return None
    station: Station = row.Station
    start = _origin(session, origin)
    flags = _station_flags(station)
    market = _market_rows(session, station)
    page = StationPage(
        name=station.name,
        system=row.system_name,
        type_name=DISPLAY_NAMES.get(station.type_id, 'Unknown'),
        ls_from_star=station.ls_from_star or None,
        pad=station.max_pad_size,
        planetary=flags['planetary'],
        fleet_carrier=flags['fleet'],
        settlement=flags['settlement'],
        services={
            key: getattr(station, key) for key, _label in SERVICES
        },
        age=min(
            (row['age'] for row in market if row['age'] is not None),
            default=None,
        ),
        legality_known=_legality_known(session, station.station_id),
        distance=(
            None if start is None
            else start.distance(row.pos_x, row.pos_y, row.pos_z)
        ),
        market=market,
    )
    return page


def _legality_known(session: Session, station_id: int) -> bool:
    if not legality.has_tables(session):
        return False
    return session.scalar(
        select(StationLegality.station_id)
        .where(StationLegality.station_id == station_id)
    ) is not None


def _market_rows(session: Session, station: Station) -> list[dict[str, Any]]:
    rows = session.execute(
        select(StationItem, Item.name, Item.item_id, Item.avg_price,
               Category.name.label('category'))
        .join(Item, Item.item_id == StationItem.item_id)
        .join(Category, Category.category_id == Item.category_id)
        .where(StationItem.station_id == station.station_id)
        .order_by(Category.name, Item.ui_order, Item.name)
    ).all()
    status = legality.statuses(
        session, [(station.station_id, int(row.item_id)) for row in rows],
    )
    now = datetime.now(timezone.utc)
    return [
        {
            'item': row.name,
            'category': row.category,
            # What the station pays you for it, and what it charges. Zero
            # means that side isn't traded.
            'pays': row.StationItem.demand_price or None,
            'demand_units': row.StationItem.demand_units,
            'demand_level': row.StationItem.demand_level,
            'charges': row.StationItem.supply_price or None,
            'supply_units': row.StationItem.supply_units,
            'supply_level': row.StationItem.supply_level,
            'average': row.avg_price or None,
            'age': age_in_days(row.StationItem.modified, now),
            'legality': status.get(
                (station.station_id, int(row.item_id)), 'unknown',
            ),
        }
        for row in rows
    ]


def system_page(
    session: Session, name: str, origin: str | None, radius: float | None,
) -> SystemPage | None:
    system = session.execute(
        select(System).where(System.name == name)
    ).scalars().first()
    if system is None:
        return None
    radius = _clean_radius(radius, DEFAULT_RADIUS)
    start = _origin(session, origin)
    here = Origin(system.name, system.pos_x, system.pos_y, system.pos_z)
    page = SystemPage(
        name=system.name, x=system.pos_x, y=system.pos_y, z=system.pos_z,
        distance=(
            None if start is None
            else start.distance(system.pos_x, system.pos_y, system.pos_z)
        ),
        radius=radius,
    )
    stations = session.execute(
        select(Station).where(Station.system_id == system.system_id)
        # Stations whose distance is unknown (0) go last, not first.
        .order_by(Station.ls_from_star == 0, Station.ls_from_star, Station.name)
    ).scalars().all()
    stamps = dict(session.execute(
        select(StationItem.station_id, func.min(StationItem.modified))
        .where(StationItem.station_id.in_([s.station_id for s in stations]))
        .group_by(StationItem.station_id)
    ).all()) if stations else {}
    counts = dict(session.execute(
        select(StationItem.station_id, func.count())
        .where(StationItem.station_id.in_([s.station_id for s in stations]))
        .group_by(StationItem.station_id)
    ).all()) if stations else {}
    now = datetime.now(timezone.utc)
    for station in stations:
        page.stations.append({
            'station': station.name,
            'type': DISPLAY_NAMES.get(station.type_id, 'Unknown'),
            'ls': station.ls_from_star or None,
            'pad': station.max_pad_size,
            'items': counts.get(station.station_id) or None,
            'age': age_in_days(stamps.get(station.station_id), now),
            **{key: getattr(station, key) for key, _label in SERVICES},
            **_station_flags(station),
        })
    page.nearby = _nearby_systems(session, system, here, radius)
    return page


def _nearby_systems(
    session: Session, system: System, here: Origin, radius: float,
) -> list[dict[str, Any]]:
    stations = (
        select(Station.system_id, func.count().label('stations'))
        .group_by(Station.system_id).subquery()
    )
    rows = session.execute(
        select(System.name, System.pos_x, System.pos_y, System.pos_z,
               func.coalesce(stations.c.stations, 0).label('stations'))
        .outerjoin(stations, stations.c.system_id == System.system_id)
        .where(System.system_id != system.system_id, *_box(here, radius))
    ).all()
    found = []
    for row in rows:
        distance = here.distance(row.pos_x, row.pos_y, row.pos_z)
        if distance <= radius:
            found.append({
                'system': row.name,
                'distance': distance,
                'stations': row.stations or None,
            })
    found.sort(key=lambda row: (row['distance'], row['system']))
    return found[:MAX_ROWS]


def item_page(
    session: Session, name: str, origin: str | None, radius: float | None,
) -> ItemPage | None:
    row = session.execute(
        select(Item.item_id, Item.name, Item.avg_price, Item.rare_station_id,
               Category.name.label('category'))
        .join(Category, Category.category_id == Item.category_id)
        .where(Item.name == name)
    ).first()
    if row is None:
        return None
    start = _origin(session, origin)
    radius = _clean_radius(radius, 50.0) if start is not None else None
    rare_at = None
    if row.rare_station_id is not None:
        rare = session.execute(
            select(Station.name, System.name.label('system'))
            .join(System, System.system_id == Station.system_id)
            .where(Station.station_id == row.rare_station_id)
        ).first()
        rare_at = None if rare is None else f'{rare.system}/{rare.name}'
    page = ItemPage(
        name=row.name, category=row.category, average=row.avg_price or None,
        rare_at=rare_at, origin=start.name if start else None, radius=radius,
    )
    page.buy = _price_rows(session, row.item_id, 'buy', start, radius)
    page.sell = _price_rows(session, row.item_id, 'sell', start, radius)
    return page


def _price_rows(
    session: Session, item_id: int, side: Literal['buy', 'sell'],
    start: Origin | None, radius: float | None,
) -> list[dict[str, Any]]:
    """The best places to buy (cheapest) or sell (dearest) a commodity."""
    if side == 'buy':
        price, units, level = (
            StationItem.supply_price, StationItem.supply_units,
            StationItem.supply_level,
        )
        order = price.asc()
    else:
        price, units, level = (
            StationItem.demand_price, StationItem.demand_units,
            StationItem.demand_level,
        )
        order = price.desc()
    query = (
        select(StationItem.station_id, StationItem.modified,
               price.label('price'), units.label('units'),
               level.label('level'),
               Station.name.label('station'), Station.ls_from_star,
               Station.max_pad_size, Station.blackmarket,
               System.name.label('system'),
               System.pos_x, System.pos_y, System.pos_z)
        .join(Station, Station.station_id == StationItem.station_id)
        .join(System, System.system_id == Station.system_id)
        # Units of -1 mean "some, but unknown"; zero means none.
        .where(StationItem.item_id == item_id, price > 0, units != 0)
    )
    if start is not None and radius is not None:
        query = query.where(*_box(start, radius))
    # Without an origin there's no distance to cut by, so the cap is the cut.
    # With one, the exact radius is checked below, and the cap must not hide
    # a nearby station behind cheaper ones far outside it.
    fetch = MAX_ROWS if start is None else MAX_ROWS * 20
    rows = session.execute(query.order_by(order).limit(fetch)).all()
    status = (
        legality.statuses(session, [(r.station_id, item_id) for r in rows])
        if side == 'sell' else {}
    )
    now = datetime.now(timezone.utc)
    found = []
    for row in rows:
        distance = (
            None if start is None
            else start.distance(row.pos_x, row.pos_y, row.pos_z)
        )
        if distance is not None and radius is not None and distance > radius:
            continue
        found.append({
            'station': row.station,
            'system': row.system,
            'price': row.price,
            'units': row.units,
            'level': row.level,
            'distance': distance,
            'ls': row.ls_from_star or None,
            'pad': row.max_pad_size,
            'black_market': row.blackmarket,
            'age': age_in_days(row.modified, now),
            'legality': status.get((row.station_id, item_id)),
        })
    return found[:MAX_ROWS]
