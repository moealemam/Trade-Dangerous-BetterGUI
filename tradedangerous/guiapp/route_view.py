"""Planned routes: one timeline per route, with alternatives in tabs."""

from __future__ import annotations

from typing import Any

from nicegui import ui

from .entities import Entity, item_entity, station_entity, system_entity
from .formats import short_credits
from .result_table import ResultHost

# Where the link is, for placing the menu. A keyboard click has no position.
_LINK_JS = """(e) => {
    const r = e.currentTarget.getBoundingClientRect();
    emit({x: r.left, y: r.bottom});
}"""


def entity_link(entity: Entity, host: ResultHost, text: str = '') -> Any:
    """A name in running text that opens its actions."""
    with ui.element('button').props('type=button').classes('td-link') as link:
        ui.label(text or entity.name)
    link.on(
        'click',
        lambda event: host.open_entity_menu([entity], event.args),
        js_handler=_LINK_JS,
    )
    return link


def _plural(number: int, noun: str) -> str:
    return f'{number:,} {noun}' + ('' if number == 1 else 's')


def render_routes(payload: dict[str, Any], host: ResultHost) -> None:
    for warning in payload.get('warnings') or []:
        ui.label(f'⚠ {warning}').classes(
            'text-sm td-cap whitespace-pre-wrap'
        )
    routes = payload.get('routes') or []
    if not routes:
        ui.label('No profitable routes were found.').classes('td-empty')
        return
    # The Summary output option asks for loads only.
    brief = bool(payload.get('summary'))
    if len(routes) == 1:
        _render_route(routes[0], host, brief=brief)
        return

    shown = host.view_state('route', {'index': 0})

    def show(index: int) -> None:
        shown['index'] = index
        body.clear()
        with body:
            _render_route(routes[index], host, brief=brief)

    with ui.tabs(
        value=f'route-{shown["index"]}',
        on_change=lambda event: show(int(str(event.value).rpartition('-')[2])),
    ).props('no-caps dense align=left outside-arrows').classes('w-full'):
        for index, route in enumerate(routes):
            ui.tab(f'route-{index}', label=_tab_label(index, route))
    # Built one at a time: fifty routes of ten hops is a lot of page.
    body = ui.column().classes('w-full')
    show(shown['index'])


def _tab_label(index: int, route: dict[str, Any]) -> str:
    profit = short_credits(int(route.get('total_profit') or 0))
    jumps = _plural(int(route.get('total_jumps') or 0), 'jump')
    return f'#{index + 1}  +{profit} · {jumps}'


def _render_route(
    route: dict[str, Any], host: ResultHost, *, brief: bool,
) -> None:
    with ui.element('article').classes('td-route'):
        _render_heading(route, host)
        with ui.element('ol').classes('td-hops'):
            for stop in route.get('stops') or []:
                _render_stop(stop, host, brief=brief)
        if route.get('capped') and not brief:
            ui.label(
                '⚑ Metals and minerals are capped at 25% of demand to avoid '
                'the bulk-sale tax.'
            ).classes('text-sm td-cap')
        if route.get('arrival_hops') is not None:
            hops = _plural(int(route['arrival_hops']), 'hop')
            ui.label(f'Arrives at the target system after {hops}.').classes(
                'text-sm td-muted'
            )


def _render_heading(route: dict[str, Any], host: ResultHost) -> None:
    profit = int(route.get('total_profit') or 0)
    facts = (
        _plural(int(route.get('hop_count') or 0), 'hop'),
        _plural(int(route.get('total_jumps') or 0), 'jump'),
        f'{route.get("total_ly") or 0:,.1f} ly',
    )
    with ui.row().classes('w-full items-center justify-between gap-2'):
        with ui.column().classes('gap-0 min-w-0'):
            with ui.row().classes('items-baseline gap-2'):
                ui.label(f'+{short_credits(profit)} cr').classes(
                    'text-h6 td-profit'
                ).tooltip(f'{profit:,} cr')
                ui.label(' · '.join(facts))
            ui.label(
                f'{int(route.get("starting_credits") or 0):,} cr → '
                f'{int(route.get("ending_credits") or 0):,} cr'
            ).classes('text-sm td-muted')
        ui.button(
            'Start this route', icon='play_circle',
            on_click=lambda: host.start_route(route),
        ).props('no-caps').mark('start-route').tooltip(
            'Follow it stop by stop in a checklist'
        )


def _render_stop(
    stop: dict[str, Any], host: ResultHost, *, brief: bool,
) -> None:
    station = station_entity(stop.get('station'))
    if station is None:
        return
    with ui.element('li').classes('td-hop'):
        with ui.row().classes('w-full items-baseline justify-between gap-2'):
            entity_link(station, host, station.place).classes('td-hop-station')
            if not brief:
                ui.label(f'{int(stop.get("balance") or 0):,} cr').classes(
                    'text-sm td-muted'
                ).tooltip('Your credits after selling here')
        for line in stop.get('sell') or []:
            _render_cargo('Sell', line, station, host, brief=brief)
        if stop.get('profit') is not None:
            profit = int(stop['profit'])
            tons = sum(
                int(line.get('qty') or 0) for line in stop.get('sell') or []
            )
            text = f'+{profit:,} cr'
            if tons:
                text += f' · {profit / tons:,.0f} cr/t'
            ui.label(text).classes('td-profit')
        for line in stop.get('buy') or []:
            _render_cargo('Buy', line, station, host, brief=brief)
        if not brief and stop.get('leg'):
            _render_leg(stop['leg'], host)


def _render_cargo(
    verb: str,
    line: dict[str, Any],
    station: Entity,
    host: ResultHost,
    *,
    brief: bool,
) -> None:
    item = item_entity(line.get('item'), station.system)
    if item is None:
        return
    with ui.row().classes('items-baseline gap-1'):
        ui.label(f'{verb} {int(line.get("qty") or 0):,} t')
        entity_link(item, host).classes('td-gold')
        if brief:
            return
        if line.get('legality') in ('illegal', 'unknown'):
            illegal = line['legality'] == 'illegal'
            text = 'Legality unknown'
            if illegal:
                text = 'Illegal here' + (
                    ' · has a black market' if line.get('black_market') == 'Y'
                    else ''
                )
            ui.label(text).classes(
                'td-badge td-badge-illegal' if illegal else 'td-badge'
            )
        ui.label(f'@ {int(line.get("price") or 0):,} cr/t')
        if line.get('capped'):
            ui.label('⚑').classes('td-cap')


def _render_leg(leg: dict[str, Any], host: ResultHost) -> None:
    """The flight to the next stop, with each system on the way."""
    distance = f'{leg.get("ly") or 0:,.1f} ly'
    with ui.row().classes('td-leg items-baseline gap-1 text-sm'):
        if leg.get('same_system'):
            ui.label(f'↓ Supercruise · {distance}')
            return
        ui.label(
            f'↓ {_plural(int(leg.get("jumps") or 0), "jump")} · {distance}:'
        )
        for index, step in enumerate(leg.get('systems') or []):
            system = system_entity(step.get('name'))
            if system is None:
                continue
            if index:
                ui.label('→')
            entity_link(system, host)
            ui.label(f'({step.get("ly") or 0:,.1f})')
