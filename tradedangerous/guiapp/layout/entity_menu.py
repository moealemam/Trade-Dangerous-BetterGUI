"""The menu behind every system, station and commodity in a result."""
# ruff: noqa: SLF001
# This module is an extracted part of AppShell; it builds the shell's widgets
# and wires them to the shell's own (private) event handlers.

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from nicegui import ui

from tradedangerous.guiapp.entities import ICONS, Entity
from tradedangerous.guiapp.tools import tool_label

if TYPE_CHECKING:
    from tradedangerous.guiapp.shell import AppShell


@dataclass(frozen=True, slots=True)
class MenuAction:
    label: str
    icon: str
    handler: Callable[[], Any]


def entity_actions(shell: 'AppShell', entity: Entity) -> list[MenuAction]:
    """What can be done with an entity, most useful first."""
    if entity.kind in ('item', 'ship'):
        return _goods_actions(shell, entity)
    return _place_actions(shell, entity)


def _goods_actions(shell: 'AppShell', entity: Entity) -> list[MenuAction]:
    near = entity.system or shell.store.location_system
    around = f' near {near}' if near else ''

    def search(tool_id: str) -> Any:
        # These narrow a search to other goods than the one just picked.
        values = {'search': entity.name, 'rare': None, 'oneStop': None}
        if near:
            values['near'] = near
        return shell.open_tool_with(tool_id, values, run=True)

    actions = []
    if entity.kind == 'item':
        actions.append(_page_action(shell, entity))
    actions.append(MenuAction(
        f'Where to buy{around}', 'shopping_cart', lambda: search('buy'),
    ))
    if entity.kind == 'item':
        actions += [
            MenuAction(f'Where to sell{around}', 'sell', lambda: search('sell')),
            MenuAction(
                'Avoid in routes', 'block',
                lambda: shell.add_to_route_list('run', 'avoid', entity.name),
            ),
        ]
    return [*actions, _copy_action(shell, 'Copy name', entity.name)]


def _place_actions(shell: 'AppShell', entity: Entity) -> list[MenuAction]:
    system = entity.system or entity.name
    station = entity.name if entity.kind == 'station' else None
    place = entity.place

    def market(mode: str | None) -> Any:
        return shell.open_tool_with('market', {
            'marketSystem': system, 'marketStation': station,
            'origin': place, 'mode': mode,
        }, run=True)

    def goods_near(tool_id: str) -> Any:
        draft = shell.store.get_or_create_draft(tool_id)
        # Run it if it's clear what to look for; otherwise ask.
        return shell.open_tool_with(
            tool_id, {'near': system}, run=bool(draft.main_values.get('search')),
        )

    def route(end: str) -> Any:
        values = {
            f'{end}System': system, f'{end}Station': station,
            'starting' if end == 'start' else 'ending': place,
        }
        if end == 'end':
            # Run takes a destination or a direction, not both.
            values['goalSystem'] = None
        return shell.open_tool_with('run', values)

    actions = [_page_action(shell, entity)]
    if station:
        actions += [
            MenuAction('Show market', 'storefront', lambda: market(None)),
            MenuAction(
                'What can I buy here?', 'shopping_cart',
                lambda: market('selling'),
            ),
            MenuAction(
                'What can I sell here?', 'sell', lambda: market('buying'),
            ),
        ]
    else:
        actions += [
            MenuAction(
                'Find goods to buy near here', 'shopping_cart',
                lambda: goods_near('buy'),
            ),
            MenuAction(
                'Find buyers near here', 'sell', lambda: goods_near('sell'),
            ),
        ]
    # Tools with a list of their own use it; from anywhere else it's Run's.
    current = shell.session.selected_command
    planner = 'nav' if current == 'nav' else 'run'
    avoider = current if current in ('nav', 'buy', 'sell') else 'run'
    actions += [
        MenuAction(
            f'What is near {system}?', 'radar',
            lambda: shell.open_tool_with('local', {'near': system}, run=True),
        ),
        MenuAction('Plan a route from here', 'trip_origin', lambda: route('start')),
        MenuAction('Plan a route to here', 'flag', lambda: route('end')),
        MenuAction(
            f'Add to via ({tool_label(planner)} list)', 'add_location',
            lambda: shell.add_to_route_list(planner, 'via', place),
        ),
        MenuAction(
            f'Add to avoid ({tool_label(avoider)} list)', 'block',
            lambda: shell.add_to_route_list(avoider, 'avoid', place),
        ),
        MenuAction(
            'Set as my location', 'place',
            lambda: shell.move_to(system, station),
        ),
        _copy_action(shell, 'Copy system name', system),
    ]
    if station:
        actions.append(_copy_action(shell, 'Copy station name', station))
    return actions


def _page_action(shell: 'AppShell', entity: Entity) -> MenuAction:
    """Open the entity's own page in Browse."""
    what = {'station': 'station', 'system': 'system', 'item': 'commodity'}
    return MenuAction(
        f'Open {what[entity.kind]} page',
        'travel_explore',
        lambda: shell.browse_entity(entity),
    )


def _copy_action(shell: 'AppShell', label: str, text: str) -> MenuAction:
    return MenuAction(
        label, 'content_copy',
        lambda: shell._copy_text_to_clipboard(text, text),
    )


class EntityMenu:
    """One menu for the page, filled and placed for whatever was clicked."""

    def __init__(self, shell: 'AppShell') -> None:
        self._shell = shell
        self._anchor: Any = None
        self._menu: Any = None

    def build(self) -> None:
        # Quasar places a menu beside its parent, so the parent is moved to
        # the click first.
        with ui.element('div').classes('td-menu-anchor') as self._anchor:
            self._menu = ui.menu().props('no-parent-event').classes(
                'td-entity-menu'
            ).mark('entity-menu')

    def open(
        self,
        entities: Sequence[Entity],
        position: Mapping[str, Any],
        row_text: str | None = None,
    ) -> None:
        """Offer an entity's actions, or a choice of the row's entities."""
        left, top = int(position.get('x') or 0), int(position.get('y') or 0)
        self._anchor.style(f'left: {left}px; top: {top}px')
        if len(entities) == 1 and row_text is None:
            self._show_actions(entities[0])
        else:
            self._show_row(entities, row_text)
        self._menu.open()

    def _show_actions(self, entity: Entity) -> None:
        self._menu.clear()
        with self._menu:
            ui.label(entity.name).classes('td-menu-title')
            for action in entity_actions(self._shell, entity):
                self._item(action.label, action.icon, action.handler)

    def _show_row(
        self, entities: Sequence[Entity], row_text: str | None,
    ) -> None:
        self._menu.clear()
        with self._menu:
            for entity in entities:
                self._item(
                    entity.name, ICONS[entity.kind],
                    lambda entity=entity: self._show_actions(entity),
                    more=True,
                )
            if row_text is not None:
                self._item(
                    'Copy row', 'content_copy',
                    lambda: self._shell._copy_text_to_clipboard(row_text, 'Row'),
                )

    @staticmethod
    def _item(
        label: str, icon: str, handler: Callable[[], Any], *, more: bool = False,
    ) -> None:
        with ui.menu_item(
            on_click=handler, auto_close=not more,
        ).classes('items-center gap-3'):
            ui.icon(icon).classes('text-lg')
            ui.label(label).classes('flex-1')
            if more:
                ui.icon('chevron_right')
