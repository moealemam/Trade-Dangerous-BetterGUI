"""The Browse page: look up a station, a system or a commodity.

Everything here is read straight from the database, so it works without any
command having been run. Names in the tables are entity links, so you can keep
walking: from a station to its system, from a system to a neighbour.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial
from typing import Any

from nicegui import ui

from . import browse_data as data
from .entities import Entity, item_entity, station_entity, system_entity
from .formats import age_text, table_credits
from .gui_search import GuiSearchDatabaseError
from .result_table import Column, ResultTable, Shown
from .route_view import entity_link

_LEVELS = {1: 'Low', 2: 'Med', 3: 'High'}
_PADS = {'S': 'Small', 'M': 'Medium', 'L': 'Large', '?': '?'}
_PLACE = Column('station', 'Station', 'entity', 'title', 1)
_SYSTEM = Column('system', 'System', 'entity', 'subtitle', 1)
_AGE = Column('age', 'Data age', 'age', 'key', 1, 'How old the market data is')
_STAR = Column(
    'ls', 'Star (ls)', 'number', 'detail', 2, 'Light seconds from the arrival star',
)
_PAD = Column('pad', 'Pad', 'text', 'detail', 2, 'Largest landing pad')
_LEGALITY = Column(
    'legality', 'Legality', 'legality', 'subtitle', 1,
    'Whether you may sell it there',
)
_DISTANCE = Column(
    'distance', 'Distance (ly)', 'ly', 'key', 1, 'From the system you chose',
)


def _stock(units: Any, level: Any) -> Any:
    """Units with their low/medium/high marker; None when not traded."""
    if units is None or units == 0:
        return None
    if units < 0:
        return Shown(None, '?')
    suffix = f' {_LEVELS[level]}' if level in _LEVELS else ''
    return Shown(units, f'{units:,}{suffix}')


def _legality(status: Any, black_market: Any = None) -> str | None:
    if status == 'illegal' and black_market == 'Y':
        return 'black market'
    return status if status in ('illegal', 'unknown') else None


class BrowseWorkspace:
    """The picker and whichever page it has found."""

    def __init__(self, shell: Any) -> None:
        self.shell = shell
        self.values: dict[str, Any] = shell.store.get_or_create_draft(
            'browse'
        ).main_values
        self._body: Any = None
        self._matches: Any = None
        self._suggest_task: asyncio.Task[Any] | None = None

    # -- state -------------------------------------------------------------

    @property
    def kind(self) -> str:
        kind = self.values.get('kind')
        return kind if kind in data.KINDS else 'station'

    @property
    def name(self) -> str:
        return str(self.values.get('name') or '')

    @property
    def radius(self) -> float | None:
        try:
            return float(self.values['radius'])
        except (KeyError, TypeError, ValueError):
            return None

    @property
    def origin(self) -> str | None:
        return self.shell.store.location_system or None

    # -- widgets -----------------------------------------------------------

    def build(self) -> None:
        with ui.column().classes('w-full gap-3').mark('browse'):
            self._picker()
            self._body = ui.column().classes('w-full gap-3').mark('browse-page')
            if self.name:
                with self._body:
                    ui.label('Looking it up...').classes('td-muted')
                ui.timer(0, self._load, once=True)
            else:
                with self._body:
                    self._empty()

    def _picker(self) -> None:
        shell = self.shell
        with ui.card().classes('w-full gap-2'):
            with ui.row().classes('w-full items-center gap-3 no-wrap'):
                back = ui.button(
                    icon='arrow_back', on_click=shell.browse_back,
                ).props('flat round dense aria-label="Back"').mark('browse-back')
                back.set_enabled(bool(shell.browse_trail))
                back.tooltip('Back to the previous page')
                ui.toggle(
                    data.KINDS, value=self.kind,
                    on_change=lambda event: shell.show_in_browser(
                        event.value, '', None,
                    ),
                ).props('no-caps dense').mark('browse-kind')
            with ui.row().classes('w-full items-center gap-3'):
                box = ui.input(
                    'Name', value=self.name,
                    placeholder=self._placeholder(),
                    on_change=self._on_typing,
                ).props('clearable outlined dense').classes('flex-1').mark(
                    'browse-name'
                )
                box.on('keydown.enter', lambda: self._pick_first(box.value))
                if self.kind in ('system', 'item'):
                    self._radius_input()
            self._matches = ui.column().classes('w-full gap-0').mark(
                'browse-matches'
            )

    def _radius_input(self) -> None:
        near = self.origin
        label = 'Within (ly)' if self.kind == 'system' else (
            f'Markets within (ly) of {near}' if near else 'Markets within (ly)'
        )
        default = 30 if self.kind == 'system' else 50
        field = ui.number(
            label, value=self.radius or default, min=1, max=data.MAX_RADIUS,
            step=5, format='%.0f',
            on_change=lambda event: self._set_radius(event.value),
        ).props('outlined dense').classes('w-56').mark('browse-radius')
        if self.kind == 'item' and not near:
            field.set_enabled(False)
            field.tooltip(
                'Set your location to see only markets near you.'
            )

    def _placeholder(self) -> str:
        return {
            'station': 'Daedalus', 'system': 'Sol', 'item': 'Gold',
        }[self.kind]

    def _empty(self) -> None:
        ui.label(
            'Search for a station, a system or a commodity. You can also '
            'click any name in a result and choose "Open page".'
        ).classes('td-muted').mark('browse-empty')

    # -- picking -----------------------------------------------------------

    def _set_radius(self, value: Any) -> None:
        if value in (None, ''):
            return
        self.values['radius'] = value
        self.shell.save_browse_state()
        if self.name:
            self._reload()

    def _reload(self) -> None:
        self._body.clear()
        with self._body:
            ui.label('Looking it up...').classes('td-muted')
        ui.timer(0, self._load, once=True)

    async def _on_typing(self, event: Any) -> None:
        text = (event.value or '').strip()
        if self._suggest_task is not None:
            self._suggest_task.cancel()
        if not text or text == self.name:
            self._matches.clear()
            return
        self._suggest_task = asyncio.create_task(self._suggest(text))

    async def _suggest(self, text: str) -> None:
        await asyncio.sleep(0.25)
        found = await self._run(partial(data.find_names, kind=self.kind, text=text))
        if self._matches.is_deleted or not isinstance(found, list):
            return
        self._matches.clear()
        with self._matches:
            if not found:
                ui.label(f'Nothing is called "{text}".').classes(
                    'text-sm td-muted'
                )
            for match in found:
                self._match_row(match)

    def _match_row(self, match: data.Match) -> None:
        label = match.name if match.kind != 'station' else (
            f'{match.name} · {match.system}'
        )
        ui.button(
            label, on_click=lambda: self.shell.show_in_browser(
                match.kind, match.name, match.system,
            ),
        ).props('flat no-caps align=left dense').classes('w-full').mark(
            'browse-match'
        )

    async def _pick_first(self, text: str | None) -> None:
        text = (text or '').strip()
        if not text:
            return
        found = await self._run(partial(data.find_names, kind=self.kind, text=text))
        if isinstance(found, list) and found:
            match = found[0]
            await self.shell.show_in_browser(match.kind, match.name, match.system)

    async def _run(self, work: Callable[..., Any]) -> Any:
        """Run a lookup on a worker thread; None if the database is unreachable."""
        browse = getattr(self.shell.search_service, 'browse', None)
        if browse is None:
            return None
        try:
            return await asyncio.to_thread(browse, work)
        except GuiSearchDatabaseError:
            return None

    # -- the page ----------------------------------------------------------

    async def _load(self) -> None:
        page = await self._run(partial(
            data.load_page, kind=self.kind, name=self.name,
            system=self.values.get('system'), origin=self.origin,
            radius=self.radius,
        ))
        if self._body.is_deleted:
            return
        self._body.clear()
        with self._body:
            if isinstance(page, data.StationPage):
                self._station(page)
            elif isinstance(page, data.SystemPage):
                self._system(page)
            elif isinstance(page, data.ItemPage):
                self._item(page)
            else:
                self._missing()

    def _missing(self) -> None:
        with ui.card().classes('w-full gap-1').mark('browse-missing'):
            ui.label(f'{self.name} was not found.')
            ui.label(
                'It may be spelled differently, or missing from your data.'
            ).classes('text-sm td-muted')

    def _facts(self, facts: list[tuple[str, Any]]) -> None:
        with ui.element('dl').classes('td-facts'):
            for label, value in facts:
                if value in (None, ''):
                    continue
                with ui.element('div'):
                    with ui.element('dt'):
                        ui.label(label)
                    with ui.element('dd'):
                        if isinstance(value, Entity):
                            entity_link(value, self.shell)
                        else:
                            ui.label(str(value))

    def _heading(self, entity: Entity, subtitle: str = '') -> None:
        with ui.row().classes('items-baseline gap-3'):
            ui.label(entity.name).classes('text-xl').mark('browse-title')
            if subtitle:
                ui.label(subtitle).classes('td-muted')

    @staticmethod
    def _title(text: str, note: str = '') -> None:
        with ui.row().classes('items-baseline gap-2'):
            ui.label(text).classes('text-lg')
            if note:
                ui.label(note).classes('text-sm td-muted')

    def _age_fact(self, days: float | None) -> str | None:
        return None if days is None else age_text(days)

    # -- station -----------------------------------------------------------

    def _station(self, page: data.StationPage) -> None:
        entity = station_entity(f'{page.system}/{page.name}')
        with ui.card().classes('w-full gap-2').mark('browse-station'):
            self._heading(entity, page.type_name)
            self._facts([
                ('System', system_entity(page.system)),
                ('Distance from star', (
                    f'{page.ls_from_star:,} ls' if page.ls_from_star else None
                )),
                ('Largest pad', _PADS.get(page.pad, page.pad)),
                ('Planetary', _yes(page.planetary)),
                ('Fleet carrier', _yes(page.fleet_carrier)),
                ('Settlement', _yes(page.settlement)),
                ('Market data', self._age_fact(page.age)),
                ('From your location', (
                    f'{page.distance:,.1f} ly' if page.distance is not None
                    else None
                )),
            ])
            with ui.row().classes('gap-1').mark('browse-services'):
                for key, label in data.SERVICES:
                    state = page.services.get(key)
                    if state == 'Y':
                        ui.chip(label, icon='check').props('dense outline')
                    elif state == '?':
                        ui.chip(label + ' ?', icon='help_outline').props(
                            'dense outline'
                        ).tooltip('Not known')
            if not page.legality_known:
                ui.label("It isn't known what this station prohibits.").classes(
                    'text-sm td-muted'
                )
        self._market(page, entity)

    def _market(self, page: data.StationPage, station: Entity) -> None:
        if not page.market:
            ui.label('No prices are known for this station.').classes(
                'td-empty'
            ).mark('browse-no-market')
            return
        rows = [
            {
                'item': item_entity(row['item'], page.system),
                'category': row['category'],
                'legality': _legality(row['legality']),
                'pays': row['pays'],
                'demand': _stock(row['demand_units'], row['demand_level'])
                if row['pays'] else None,
                'charges': row['charges'],
                'supply': _stock(row['supply_units'], row['supply_level'])
                if row['charges'] else None,
                'average': row['average'],
                'age': row['age'],
            }
            for row in page.market
        ]
        self._title('Market', f'{len(rows):,} commodities')
        ResultTable('browse-market', (
            Column('item', 'Item', 'entity', 'title', 1),
            Column('category', 'Category', 'text', 'subtitle', 2),
            _LEGALITY,
            Column('pays', 'Station pays', 'credits', 'key', 1,
                   'What you get per ton if you sell here'),
            Column('demand', 'Demand', 'number', 'key', 1),
            Column('charges', 'Station charges', 'credits', 'key', 1,
                   'What you pay per ton if you buy here'),
            Column('supply', 'Supply', 'number', 'key', 1),
            Column('average', 'Galaxy average', 'credits', 'detail', 2),
            Column('age', 'Data age', 'age', 'detail', 2),
        ), rows, self.shell).build()

    # -- system ------------------------------------------------------------

    def _system(self, page: data.SystemPage) -> None:
        entity = system_entity(page.name)
        with ui.card().classes('w-full gap-2').mark('browse-system'):
            self._heading(entity)
            self._facts([
                ('Coordinates', f'{page.x:,.2f}, {page.y:,.2f}, {page.z:,.2f}'),
                ('Stations', f'{len(page.stations):,}'),
                ('From your location', (
                    f'{page.distance:,.1f} ly' if page.distance is not None
                    else None
                )),
            ])
        self._title('Stations')
        if page.stations:
            rows = [
                {
                    **row,
                    'station': station_entity(f'{page.name}/{row["station"]}'),
                    'pad': _PADS.get(row['pad'], row['pad']),
                }
                for row in page.stations
            ]
            ResultTable('browse-stations', (
                _PLACE,
                Column('type', 'Type', 'text', 'subtitle', 2),
                _AGE, _STAR, _PAD,
                Column('items', 'Items', 'number', 'detail', 2,
                       'Commodities traded there'),
                Column('market', 'Market', 'flag', 'detail', 2),
                Column('blackmarket', 'Black market', 'flag', 'detail', 3),
                Column('shipyard', 'Shipyard', 'flag', 'detail', 3),
                Column('outfitting', 'Outfitting', 'flag', 'detail', 3),
                Column('rearm', 'Rearm', 'flag', 'detail', 3),
                Column('refuel', 'Refuel', 'flag', 'detail', 3),
                Column('repair', 'Repair', 'flag', 'detail', 3),
                Column('planetary', 'Planetary', 'flag', 'detail', 3),
                Column('fleet', 'Carrier', 'flag', 'detail', 3),
                Column('settlement', 'Settlement', 'flag', 'detail', 3),
            ), rows, self.shell).build()
        else:
            ui.label('No stations are known in this system.').classes(
                'td-empty'
            ).mark('browse-no-stations')
        self._title(
            'Nearby systems', f'within {page.radius:,.0f} ly'
            + (' (nearest first)' if page.nearby else ''),
        )
        if page.nearby:
            ResultTable('browse-nearby', (
                _SYSTEM_TITLE, _DISTANCE_NEAR,
                Column('stations', 'Stations', 'number', 'key', 1),
            ), [
                {
                    'system': system_entity(row['system']),
                    'distance': row['distance'],
                    'stations': row['stations'],
                }
                for row in page.nearby
            ], self.shell).build()
        else:
            ui.label('No other systems are that close.').classes('td-empty')

    # -- commodity ---------------------------------------------------------

    def _item(self, page: data.ItemPage) -> None:
        with ui.card().classes('w-full gap-2').mark('browse-item'):
            self._heading(item_entity(page.name), page.category)
            self._facts([
                ('Galaxy average', (
                    f'{table_credits(page.average)} cr' if page.average
                    else None
                )),
                ('Best price to buy', _credits(page.best_buy)),
                ('Best price to sell', _credits(page.best_sell)),
                ('Spread', _credits(page.spread, signed=True)),
                ('Rare goods', (
                    f'only at {page.rare_at}' if page.rare_at else None
                )),
            ])
            where = (
                f'within {page.radius:,.0f} ly of {page.origin}'
                if page.origin else 'anywhere in the galaxy'
            )
            ui.label(f'Showing markets {where}.').classes(
                'text-sm td-muted'
            ).mark('browse-scope')
            if page.spread is not None:
                ui.label(
                    'The spread is the best selling price less the best buying '
                    'price. It ignores how far apart those two markets are.'
                ).classes('text-sm td-muted')
        for side, rows, title, note in (
            ('buy', page.buy, 'Where to buy', 'cheapest first'),
            ('sell', page.sell, 'Where to sell', 'best price first'),
        ):
            self._title(title, note)
            if not rows:
                ui.label(
                    f'Nobody {"sells" if side == "buy" else "buys"} it '
                    f'{where}.'
                ).classes('td-empty').mark(f'browse-no-{side}')
                continue
            self._prices(side, rows, page.origin is not None)

    def _prices(self, side: str, rows: list[dict[str, Any]], measured: bool) -> None:
        shown = [
            {
                'station': station_entity(f'{row["system"]}/{row["station"]}'),
                'system': system_entity(row['system']),
                'price': row['price'],
                'stock': _stock(row['units'], row['level']),
                'distance': row['distance'],
                'ls': row['ls'],
                'pad': _PADS.get(row['pad'], row['pad']),
                'age': row['age'],
                'legality': _legality(row['legality'], row['black_market']),
            }
            for row in rows
        ]
        ResultTable(f'browse-{side}', (
            _PLACE, _SYSTEM,
            Column('price', 'Price' if side == 'buy' else 'Pays', 'credits',
                   'key', 1, 'Per ton'),
            Column('stock', 'Supply' if side == 'buy' else 'Demand', 'number',
                   'key', 1),
            *((_DISTANCE,) if measured else ()),
            # Only sales have a legality; for buying the column is empty and drops out.
            _LEGALITY,
            _AGE, _STAR, _PAD,
        ), shown, self.shell).build()


_SYSTEM_TITLE = Column('system', 'System', 'entity', 'title', 1)
_DISTANCE_NEAR = Column('distance', 'Distance (ly)', 'ly', 'key', 1)


def _yes(state: str | None) -> str | None:
    return {'Y': 'Yes', 'N': 'No'}.get(state or '')


def _credits(amount: int | None, *, signed: bool = False) -> str | None:
    if amount is None:
        return None
    return f'{amount:+,} cr' if signed else f'{table_credits(amount)} cr'

