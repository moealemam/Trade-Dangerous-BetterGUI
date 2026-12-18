"""Turn each command's result into tables or route timelines.

Every function below only maps a command's rows onto columns; how they are
drawn, sorted and trimmed is ResultTable's business.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from nicegui import ui

from .data_tools import open_folder, size_text
from .entities import Entity, item_entity, station_entity, system_entity
from .formats import age_days
from .result_table import Column, ResultHost, ResultTable, Shown
from .route_view import entity_link, render_routes

_STATION = Column('station', 'Station', 'entity', 'title', 1)
_SYSTEM = Column('system', 'System', 'entity', 'subtitle', 1)
_AGE = Column(
    'age', 'Data age', 'age', 'key', 1, 'How old the market data is',
)
_STAR_DISTANCE = Column(
    'ls', 'Star (ls)', 'number', 'detail', 2,
    'Light seconds from the arrival star',
)
_PAD = Column('pad', 'Pad', 'text', 'detail', 2, 'Largest landing pad')
_PLACE_FLAGS = (
    Column('planetary', 'Planetary', 'flag', 'detail', 3),
    Column('fleet', 'Carrier', 'flag', 'detail', 3, 'Fleet carrier'),
    Column('settlement', 'Settlement', 'flag', 'detail', 3),
)
_BLACK_MARKET = Column('black_market', 'Black market', 'flag', 'detail', 3)
_SERVICES = (
    Column('market', 'Market', 'flag', 'detail', 2),
    _BLACK_MARKET,
    Column('shipyard', 'Shipyard', 'flag', 'detail', 3),
    Column('outfitting', 'Outfitting', 'flag', 'detail', 3),
    Column('rearm', 'Rearm', 'flag', 'detail', 3),
    Column('refuel', 'Refuel', 'flag', 'detail', 3),
    Column('repair', 'Repair', 'flag', 'detail', 3),
)
_LEGALITY = Column(
    'legality', 'Legality', 'legality', 'subtitle', 1,
    'Whether you may sell it there',
)
_ITEM_COUNT = Column(
    'items', 'Items', 'number', 'detail', 2, 'Commodities traded there',
)

_PADS = {'S': 'Small', 'M': 'Medium', 'L': 'Large', '?': '?'}
_LEVELS = {1: 'Low', 2: 'Med', 3: 'High'}


def render_command_results(
    command: str,
    structured_result: Any,
    raw_output: str,
    host: ResultHost,
) -> None:
    """Show a command's result in the current container."""
    if isinstance(structured_result, dict) and (
        structured_result.get('routes') or structured_result.get('warnings')
    ):
        excluded_note(structured_result, host)
        render_routes(structured_result, host)
        return
    render = _RENDERERS.get(command)
    if render is not None and structured_rows(structured_result):
        render(structured_result, host)
        return
    if raw_output:
        # Guidance, or a result that could not leave the worker as data.
        ui.label(raw_output).classes(
            'font-mono text-sm whitespace-pre-wrap td-selectable'
        )
        return
    ui.label('Nothing was found.').classes('td-empty')


def structured_rows(structured_result: Any) -> list[dict[str, Any]]:
    """The rows of any command's result, or an empty list."""
    if not isinstance(structured_result, dict):
        return []
    return structured_result.get('rows') or []


# -- reading snapshots -------------------------------------------------------

def _summary(result: Mapping[str, Any]) -> Mapping[str, Any]:
    return result.get('summary') or {}


def _name(value: Any) -> str:
    """The name of a snapshotted system, item or ship (or a plain string)."""
    if isinstance(value, Mapping):
        value = value.get('name')
    return str(value or '')


def _units(value: Any) -> Any:
    """Units on sale or wanted; TD uses -1 for "some, but unknown"."""
    if isinstance(value, (int, float)) and value < 0:
        return Shown(None, '?')
    return value


def _stock(units: Any, level: Any) -> Any:
    """Units with their low/medium/high marker, or None when not traded."""
    if not level:
        return None
    if units is None or units < 0:
        return Shown(None, '?')
    suffix = f' {_LEVELS[level]}' if level in _LEVELS else ''
    return Shown(units, f'{units:,}{suffix}')


def _star_distance(text: Any) -> Any:
    try:
        return int(text)
    except (TypeError, ValueError):
        return Shown(None, str(text)) if text else None


def _station_cells(station: Any) -> dict[str, Any]:
    """Everything about a station that any table may show."""
    if not isinstance(station, Mapping):
        return {}
    entity = station_entity(station.get('dbname') or _name(station))
    return {
        'station': entity,
        'system': system_entity(entity.system) if entity else None,
        'ls': _star_distance(station.get('lsText')),
        'pad': _PADS.get(station.get('maxPadSize') or '', ''),
        'market': station.get('market'),
        'black_market': station.get('blackMarket'),
        'shipyard': station.get('shipyard'),
        'outfitting': station.get('outfitting'),
        'rearm': station.get('rearm'),
        'refuel': station.get('refuel'),
        'repair': station.get('repair'),
        'planetary': station.get('planetary'),
        'fleet': station.get('fleet'),
        'settlement': station.get('settlement'),
    }


def _legality(status: Any, black_market: Any) -> str | None:
    """The badge for selling something somewhere; None when it needs none."""
    if status == 'illegal' and black_market == 'Y':
        return 'black market'
    return status if status in ('illegal', 'unknown') else None


def excluded_note(result: Mapping[str, Any], host: ResultHost) -> None:
    """What the legality filter left out, with a way to see it."""
    count = int(result.get('excluded') or _summary(result).get('excluded') or 0)
    if not count:
        return
    with ui.row().classes('items-center gap-2 text-sm'):
        ui.icon('gavel')
        ui.label(
            _count(count, 'trade') + ' left out because '
            + ('it is' if count == 1 else 'they are') + ' illegal.'
        )
        ui.button('Show illegal', on_click=host.show_illegal).props(
            'flat dense no-caps'
        ).mark('show-illegal')


def _intro(host: ResultHost, *parts: str | Entity | None) -> None:
    """A sentence above the table, with any place in it linked."""
    with ui.row().classes('items-baseline gap-1 text-sm'):
        for part in parts:
            if isinstance(part, Entity):
                entity_link(part, host, part.place)
            elif part:
                ui.label(part)


def _count(number: int, noun: str, plural: str | None = None) -> str:
    return f'{number:,} {noun if number == 1 else plural or noun + "s"}'


# -- one function per command ------------------------------------------------

def _render_buy(result: dict[str, Any], host: ResultHost) -> None:
    summary = _summary(result)
    ships = summary.get('mode') == 'Ship'
    rows = []
    for row in result['rows']:
        cells = _station_cells(row.get('station'))
        place = cells.get('system')
        item = item_entity(_name(row.get('item')), place and place.name)
        if ships and item is not None:
            item = Entity('ship', _name(row.get('item')), item.system)
        rows.append({
            **cells,
            'item': item,
            'price': row.get('price'),
            # Shipyards list a ship or they don't; there is no stock figure.
            'units': None if ships else _units(row.get('units')),
            'dist': row.get('dist'),
            'age': age_days(row.get('age')),
        })
    names = [_name(query) for query in (summary.get('queries') or {}).values()]
    _intro(
        host,
        'Where to buy ' + (', '.join(names[:5]) or 'rare goods')
        + (f' and {len(names) - 5:,} more' if len(names) > 5 else ''),
        *_near(summary),
    )
    ResultTable('buy', (
        _STATION, _SYSTEM,
        Column('item', 'Ship' if ships else 'Item', 'entity', 'subtitle', 1),
        Column('price', 'Price', 'credits', 'key', 1, 'Credits per ton'
               if not ships else 'Credits'),
        Column('units', 'Supply', 'number', 'key', 1),
        Column('dist', 'Distance (ly)', 'ly', 'key', 1),
        _AGE, _STAR_DISTANCE, _PAD, _BLACK_MARKET, *_PLACE_FLAGS,
    ), rows, host).build()


def _render_sell(result: dict[str, Any], host: ResultHost) -> None:
    summary = _summary(result)
    item = _name(summary.get('item'))
    rows = []
    for row in result['rows']:
        cells = _station_cells(row.get('station'))
        rows.append({
            **cells,
            'price': row.get('price'),
            'demand': _units(row.get('demand')),
            'dist': row.get('dist'),
            'age': age_days(row.get('age')),
            'legality': _legality(
                row.get('legality'), cells.get('black_market'),
            ),
        })
    near = _near(summary)
    _intro(
        host, 'Where to sell',
        item_entity(item, near[1].name if near else None), *near,
    )
    excluded_note(result, host)
    ResultTable('sell', (
        _STATION, _SYSTEM, _LEGALITY,
        Column('price', 'Price', 'credits', 'key', 1, 'Credits per ton'),
        Column('demand', 'Demand', 'number', 'key', 1),
        Column('dist', 'Distance (ly)', 'ly', 'key', 1),
        _AGE, _STAR_DISTANCE, _PAD, _BLACK_MARKET, *_PLACE_FLAGS,
    ), rows, host).build()


def _near(summary: Mapping[str, Any]) -> tuple[Any, ...]:
    near = system_entity(_name(summary.get('near')))
    if near is None:
        return ()
    return (f'within {summary.get("ly") or 0:g} ly of', near)


def _render_trade(result: dict[str, Any], host: ResultHost) -> None:
    summary = _summary(result)
    ends = []
    for key, multi in (('fromStation', 'originMulti'), ('toStation', 'destMulti')):
        place = summary.get(key) or {}
        # An end is a whole system or one station. Either way its rows only
        # name the station, so the system comes from here.
        ends.append(
            system_entity(_name(place)) if summary.get(multi)
            else station_entity(place.get('dbname'))
        )
    origin, dest = ends

    def end_station(end: Entity | None, name: Any) -> Entity | None:
        return Entity('station', str(name), end.system) if end and name else None

    space = summary.get('cargo_space') or 1
    rows = []
    for row in result['rows']:
        gain, units = row.get('gain') or 0, row.get('units') or 0
        rows.append({
            'item': item_entity(row.get('item'), origin and origin.system),
            'from': end_station(origin, row.get('from_station')),
            'to': end_station(dest, row.get('to_station')),
            'gain': gain,
            'cost': row.get('sup_price'),
            'price': row.get('dem_price'),
            'supply': _units(row.get('sup_units')),
            'demand': _units(row.get('dem_units')),
            'from_age': age_days(row.get('sup_age')),
            'to_age': age_days(row.get('dem_age')),
            'units': units if space > 1 else None,
            'total': units * gain if space > 1 else None,
            'legality': _legality(
                row.get('legality'), row.get('to_blackmarket'),
            ),
        })
    if summary.get('local'):
        _intro(host, 'Trades within', origin)
    else:
        _intro(host, 'Trades from', origin, 'to', dest)
    if summary.get('autoLimit'):
        ui.label(
            f'Showing the best {summary["autoLimit"]:,}. Set Limit or Best '
            'to choose how many.'
        ).classes('text-sm td-muted')
    excluded_note(result, host)
    ResultTable('direct', (
        Column('item', 'Item', 'entity', 'title', 1),
        Column('from', 'Buy at', 'entity', 'subtitle', 1),
        Column('to', 'Sell at', 'entity', 'subtitle', 1),
        _LEGALITY,
        Column('gain', 'Profit/t', 'credits', 'key', 1),
        Column('cost', 'Cost', 'credits', 'key', 1, 'What you pay per ton'),
        Column('price', 'Sells for', 'credits', 'key', 1, 'Per ton'),
        Column('units', 'Load (t)', 'number', 'key', 1),
        Column('total', 'Load profit', 'credits', 'key', 1),
        Column('supply', 'Supply', 'number', 'detail', 2),
        Column('demand', 'Demand', 'number', 'detail', 2),
        Column('from_age', 'Buy data age', 'age', 'detail', 2),
        Column('to_age', 'Sell data age', 'age', 'detail', 2),
    ), rows, host).build()


def _render_market(result: dict[str, Any], host: ResultHost) -> None:
    summary = _summary(result)
    origin = summary.get('origin') or {}
    station = station_entity(origin.get('dbname'))
    buying, selling = summary.get('buying'), summary.get('selling')
    rows = []
    for row in result['rows']:
        cells = {
            'item': item_entity(_name(row.get('item')), station and station.system),
            'age': age_days(row.get('age')),
            # An unknown station gets one line above the table instead.
            'legality': (
                _legality('illegal', origin.get('blackMarket'))
                if row.get('legality') == 'illegal' else None
            ),
        }
        # Zero means "not traded on this side", not "free".
        if not selling:
            cells |= {
                'pays': row.get('buyCr') or None,
                'avg_pays': row.get('avgBuy') or None,
                'demand': _stock(row.get('buyUnits'), row.get('buyLevel')),
            }
        if not buying:
            cells |= {
                'charges': row.get('sellCr') or None,
                'avg_charges': row.get('avgSell') or None,
                'supply': _stock(row.get('sellUnits'), row.get('sellLevel')),
            }
        rows.append(cells)
    side = (
        'What you can sell at' if buying
        else 'What you can buy at' if selling else 'Market at'
    )
    _intro(host, side, station)
    if result['rows'][0].get('legality') == 'unknown':
        ui.label("It isn't known what this station prohibits.").classes(
            'text-sm td-muted'
        )
    ResultTable('market', (
        Column('item', 'Item', 'entity', 'title', 1),
        Column('legality', 'Legality', 'legality', 'subtitle', 1,
               'Goods you may not sell here'),
        Column('pays', 'Station pays', 'credits', 'key', 1,
               'What you get per ton if you sell here'),
        Column('avg_pays', 'Average paid', 'credits', 'detail', 2,
               'Across all stations'),
        Column('demand', 'Demand', 'number', 'key', 1),
        Column('charges', 'Station charges', 'credits', 'key', 1,
               'What you pay per ton if you buy here'),
        Column('avg_charges', 'Average charged', 'credits', 'detail', 2,
               'Across all stations'),
        Column('supply', 'Supply', 'number', 'key', 1),
        Column('age', 'Data age', 'age', 'detail', 2),
    ), rows, host).build()


def _station_rows(
    systems: Iterable[Mapping[str, Any]],
    extra: Callable[[Mapping[str, Any]], dict[str, Any]],
    *,
    keep_empty: bool,
) -> list[dict[str, Any]]:
    """One row per station, from results grouped by system."""
    rows = []
    for row in systems:
        common = {'system': system_entity(_name(row.get('system'))), **extra(row)}
        stations = row.get('stations') or []
        for entry in stations:
            rows.append({
                **_station_cells(entry.get('station')),
                **common,
                'age': age_days(entry.get('age')),
                'items': entry.get('item_count') or None,
            })
        if not stations and keep_empty:
            rows.append({**common, 'station': Shown(None, 'No stations')})
    return rows


def _render_local(result: dict[str, Any], host: ResultHost) -> None:
    summary = _summary(result)
    systems = result['rows']
    _intro(
        host,
        f'{_count(len(systems), "system")} and '
        f'{_count(int(summary.get("stations") or 0), "station")}',
        *_near(summary),
    )
    ResultTable('local', (
        _STATION, _SYSTEM,
        Column('dist', 'Distance (ly)', 'ly', 'key', 1),
        _AGE, _STAR_DISTANCE, _PAD, _ITEM_COUNT, *_SERVICES, *_PLACE_FLAGS,
    ), _station_rows(
        systems, lambda row: {'dist': row.get('dist')}, keep_empty=True,
    ), host).build()


def _render_nav(result: dict[str, Any], host: ResultHost) -> None:
    summary = _summary(result)
    hops = result['rows']
    _intro(
        host, 'Route from', system_entity(_name(summary.get('fromSys'))),
        'to', system_entity(_name(summary.get('toSys'))),
        f'at up to {summary.get("maxLy") or 0:g} ly per jump',
    )
    ResultTable('nav', (
        Column('system', 'System', 'entity', 'title', 1),
        Column('action', 'Step', 'text', 'subtitle', 1),
        Column('jump', 'Jump (ly)', 'ly', 'key', 1),
        Column('total', 'Flown (ly)', 'ly', 'key', 1),
        Column('left', 'To go (ly)', 'ly', 'key', 1, 'In a straight line'),
        Column('stations', 'Stations', 'number', 'detail', 1),
    ), [{
        'system': system_entity(_name(row.get('system'))),
        'action': row.get('action'),
        'jump': row.get('jumpLy'),
        'total': row.get('totalLy'),
        'left': row.get('dirLy'),
        'stations': len(row.get('stations') or []),
    } for row in hops], host).build()

    stations = _station_rows(
        hops, lambda row: {'total': row.get('totalLy')}, keep_empty=False,
    )
    if stations:
        ui.label('Stations along the way').classes('text-weight-medium')
        ResultTable('nav-stations', (
            _STATION, _SYSTEM,
            Column('total', 'Flown (ly)', 'ly', 'key', 1),
            _AGE, _STAR_DISTANCE, _PAD, _ITEM_COUNT, *_SERVICES, *_PLACE_FLAGS,
        ), stations, host).build()


def _render_olddata(result: dict[str, Any], host: ResultHost) -> None:
    near = system_entity(str(result.get('near') or '').strip())
    _intro(host, 'Stations with old market data', 'near' if near else '', near)
    ResultTable('olddata', (
        _STATION, _SYSTEM, _AGE,
        Column('dist', 'Distance (ly)', 'ly', 'key', 1),
        _STAR_DISTANCE, _PAD, *_PLACE_FLAGS,
    ), [{
        **_station_cells(row.get('station')),
        'age': age_days(row.get('age')),
        # Without a Near system TD reports every distance as zero.
        'dist': row.get('dist') if near else None,
    } for row in result['rows']], host).build()


def _render_export(result: dict[str, Any], host: ResultHost) -> None:
    folder = Path(str(result.get('folder') or ''))
    with ui.row().classes('items-center gap-2'):
        ui.label(f'Saved in {folder}').classes('td-selectable')
        ui.button(
            'Open folder', icon='folder_open',
            on_click=lambda: open_folder(folder),
        ).props('flat dense no-caps')
    ResultTable('export', (
        Column('table', 'Contents', 'text', 'title', 1),
        Column('file', 'File', 'text', 'subtitle', 1),
        Column('size', 'Size', 'number', 'key', 1),
    ), [
        {**row, 'size': Shown(row['size'], size_text(row['size']))}
        for row in result['rows']
    ], host).build()


def _render_maintenance(result: dict[str, Any], _host: ResultHost) -> None:
    with ui.card().classes('w-full'), ui.element('dl').classes('td-facts'):
        for row in result['rows']:
            with ui.element('div'):
                with ui.element('dt'):
                    ui.label(row['step'])
                with ui.element('dd'):
                    ui.label(row['result'])


_RENDERERS: dict[str, Callable[[dict[str, Any], ResultHost], None]] = {
    'buy': _render_buy,
    'sell': _render_sell,
    'trade': _render_trade,
    'market': _render_market,
    'local': _render_local,
    'nav': _render_nav,
    'olddata': _render_olddata,
    'export': _render_export,
    'maintenance': _render_maintenance,
}
