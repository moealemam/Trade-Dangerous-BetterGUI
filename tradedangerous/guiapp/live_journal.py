"""Follow the Elite Dangerous journal while the game runs.

The game appends one JSON event per line to the newest ``Journal.*.log`` and
rewrites ``Status.json`` and ``Cargo.json`` as things change. This reads only
what is new each time it is asked, so it can be asked every couple of seconds.
Nothing here writes to the game's folder.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
import json
from pathlib import Path
import re
import time
from typing import Any

_NAME = re.compile(r'Journal\.(\d{4}-\d{2}-\d{2}T\d{6})\.(\d+)\.log$')
# Lines that mention none of these are never parsed: a busy session writes
# tens of thousands of events we have no use for.
_WANTED = re.compile(
    rb'"event"\s*:\s*"(?:Commander|LoadGame|Loadout|Location|FSDJump|'
    rb'CarrierJump|Docked|Undocked|MarketSell|MarketBuy)"'
)


@dataclass(slots=True)
class LiveState:
    """What is known about the commander right now."""

    commander: str | None = None
    ship_name: str | None = None
    credits: int | None = None
    cargo_capacity: int | None = None
    insurance: int | None = None
    system: str | None = None
    station: str | None = None
    docked: bool = False
    cargo: dict[str, int] = field(default_factory=dict)
    journal: str | None = None
    # When the journal file last changed (seconds since 1970).
    active: float | None = None

    @property
    def cargo_used(self) -> int:
        return sum(self.cargo.values())

    @property
    def game_running(self) -> bool:
        """Whether the game wrote anything lately."""
        return self.active is not None and time.time() - self.active < 120

    def facts(self) -> tuple[Any, ...]:
        """Everything but the clock, for telling whether anything changed."""
        return tuple(
            tuple(sorted(value.items())) if isinstance(value, dict) else value
            for item in fields(self)
            if item.name != 'active'
            for value in (getattr(self, item.name),)
        )


def newest_journal(folder: Path) -> Path | None:
    found = []
    for path in folder.glob('Journal.*.log'):
        match = _NAME.match(path.name)
        if match:
            found.append((match[1], int(match[2]), path))
    return max(found)[2] if found else None


def _load(path: Path) -> dict[str, Any] | None:
    """A JSON file the game rewrites in place; None if it can't be read now."""
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ''
    return text or None


def _number(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class JournalTail:
    """Reads a journal folder, keeping up with it."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.state = LiveState()
        self._path: Path | None = None
        self._offset = 0
        self._seen: dict[str, float] = {}

    def poll(self) -> bool:
        """Read what's new. True if anything the GUI shows has changed."""
        before = self.state.facts()
        newest = newest_journal(self.folder)
        if newest is None:
            return False
        if newest != self._path:
            self._path, self._offset = newest, 0
            self.state.journal = newest.name
        self._read_events(newest)
        self._read_status()
        self._read_cargo()
        return self.state.facts() != before

    # -- the journal ---------------------------------------------------------

    def _read_events(self, path: Path) -> None:
        try:
            stat = path.stat()
            if stat.st_size < self._offset:
                self._offset = 0  # started over
            self.state.active = stat.st_mtime
            if stat.st_size == self._offset:
                return
            with path.open('rb') as stream:
                stream.seek(self._offset)
                chunk = stream.read()
        except OSError:
            return
        # The game may be half way through a line.
        end = chunk.rfind(b'\n') + 1
        self._offset += end
        for line in chunk[:end].splitlines():
            if _WANTED.search(line):
                try:
                    self._apply(json.loads(line))
                except ValueError:
                    continue

    def _apply(self, event: dict[str, Any]) -> None:
        state = self.state
        match event.get('event'):
            case 'Commander':
                state.commander = _text(event.get('Name')) or state.commander
            case 'LoadGame':
                state.commander = _text(event.get('Commander')) or state.commander
                state.ship_name = (
                    _text(event.get('ShipName')) or _text(event.get('ShipIdent'))
                    or _text(event.get('Ship_Localised')) or state.ship_name
                )
                credits = _number(event.get('Credits'))
                state.credits = state.credits if credits is None else credits
            case 'Loadout':
                state.cargo_capacity = _number(event.get('CargoCapacity'))
                state.insurance = _number(event.get('Rebuy'))
                state.ship_name = (
                    _text(event.get('ShipName')) or _text(event.get('ShipIdent'))
                    or state.ship_name
                )
            case 'Location' | 'FSDJump' | 'CarrierJump':
                state.system = _text(event.get('StarSystem')) or state.system
                state.docked = bool(event.get('Docked'))
                state.station = (
                    _text(event.get('StationName')) if state.docked else None
                )
            case 'Docked':
                state.system = _text(event.get('StarSystem')) or state.system
                state.docked = True
                state.station = _text(event.get('StationName'))
            case 'Undocked':
                state.docked, state.station = False, None
            case 'MarketSell' if state.credits is not None:
                state.credits += _number(event.get('TotalSale')) or 0
            case 'MarketBuy' if state.credits is not None:
                state.credits -= _number(event.get('TotalCost')) or 0

    # -- the files the game rewrites ----------------------------------------

    def _changed(self, name: str) -> Path | None:
        path = self.folder / name
        try:
            modified = path.stat().st_mtime
        except OSError:
            return None
        if self._seen.get(name) == modified:
            return None
        self._seen[name] = modified
        return path

    def _read_status(self) -> None:
        path = self._changed('Status.json')
        data = path and _load(path)
        # Truer than adding up trades: it also counts bounties, missions...
        balance = _number(data.get('Balance')) if data else None
        if balance is not None:
            self.state.credits = balance

    def _read_cargo(self) -> None:
        path = self._changed('Cargo.json')
        data = path and _load(path)
        if not data or data.get('Vessel') != 'Ship':
            return
        cargo: dict[str, int] = {}
        for entry in data.get('Inventory') or []:
            name = _text(entry.get('Name_Localised')) or _text(
                str(entry.get('Name') or '').title()
            )
            count = _number(entry.get('Count')) or 0
            if name and count > 0:
                cargo[name] = cargo.get(name, 0) + count
        self.state.cargo = cargo
