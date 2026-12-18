"""The systems, stations, commodities and ships that results mention."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

EntityKind = Literal['system', 'station', 'item', 'ship']

ICONS: dict[str, str] = {
    'system': 'star',
    'station': 'store',
    'item': 'inventory_2',
    'ship': 'rocket_launch',
}


@dataclass(frozen=True, slots=True)
class Entity:
    """Something a player can act on from any result.

    ``system`` is where it is. Commodities and ships carry the system of the
    row they came from, so "where to sell this" can search around it.
    """

    kind: EntityKind
    name: str
    system: str | None = None

    @property
    def place(self) -> str:
        """The name Trade Dangerous looks up: 'System/Station' or 'System'."""
        if self.kind == 'station' and self.system:
            return f'{self.system}/{self.name}'
        return self.name


def system_entity(name: str | None) -> Entity | None:
    return Entity('system', name, name) if name else None


def station_entity(dbname: str | None) -> Entity | None:
    """From 'System/Station'; a bare system name gives the system."""
    system, _, station = str(dbname or '').partition('/')
    if not station:
        return system_entity(system)
    return Entity('station', station, system)


def item_entity(name: str | None, system: str | None = None) -> Entity | None:
    """A commodity, dropping the category Direct puts before it."""
    cleaned = str(name or '').rpartition('/')[2]
    return Entity('item', cleaned, system) if cleaned else None
