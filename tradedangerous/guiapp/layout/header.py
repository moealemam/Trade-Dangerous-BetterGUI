"""Header: the current ship, where the commander is, and notifications."""
# ruff: noqa: SLF001
# This module is an extracted part of AppShell; it builds the shell's widgets
# and wires them to the shell's own (private) event handlers.

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from nicegui import ui

from tradedangerous.guiapp.autocomplete import (
    AutocompleteInput,
    build_system_autocomplete_input,
)
from tradedangerous.guiapp.tools.search_adapters import (
    safe_resolve_system,
    safe_suggest_stations,
    safe_suggest_systems,
)
from .context_pane import build_context_pane

if TYPE_CHECKING:
    from tradedangerous.guiapp.shell import AppShell


def build_header(shell: 'AppShell') -> None:
    _build_ship_sheet(shell)
    _build_location_sheet(shell)
    with ui.element('header').classes('td-header'):
        ui.label('Trade Dangerous').classes('td-brand')
        shell.ship_chip = ui.button(
            icon='rocket_launch', on_click=shell.ship_sheet.open,
        ).props('outline no-caps').classes('td-chip').mark('ship-chip')
        shell.ship_chip.tooltip('Your ship and commander details')
        shell.location_chip = ui.button(
            icon='place', on_click=shell.open_location_sheet,
        ).props('outline no-caps').classes('td-chip').mark('location-chip')
        shell.location_chip.tooltip('Where you are now')
        ui.element('div').classes('td-spacer')
        shell.feedback.build_bell()


def _build_ship_sheet(shell: 'AppShell') -> None:
    shell.ship_sheet = ui.dialog().classes('td-sheet')
    with shell.ship_sheet, ui.card().classes('td-sheet-card'):
        with ui.row().classes('w-full items-center justify-between no-wrap'):
            ui.label('Ship and commander').classes('text-lg')
            ui.button(icon='close', on_click=shell.ship_sheet.close).props(
                'flat round dense aria-label="Close"'
            )
        build_context_pane(shell)


def _build_location_sheet(shell: 'AppShell') -> None:
    shell.location_sheet = ui.dialog().classes('td-sheet')
    with shell.location_sheet:
        shell.location_body = ui.card().classes(
            'td-sheet-card td-location-card'
        )


def fill_location_sheet(shell: 'AppShell') -> None:
    """(Re)build the location editor from the saved location."""
    chosen = {
        'system': shell.store.location_system or '',
        'station': shell.store.location_station or '',
    }
    stations: list[AutocompleteInput] = []

    def set_system(value: str) -> None:
        if value.strip().casefold() != chosen['system'].strip().casefold():
            chosen['station'] = ''
            stations[0].clear()
        chosen['system'] = value

    def suggest_stations(text: str) -> list[object]:
        system = safe_resolve_system(shell, chosen['system'])
        system_id = getattr(system, 'system_id', None)
        if system_id is None:
            return []
        return safe_suggest_stations(shell, text, system_id=system_id)

    def save() -> None:
        shell.set_location(chosen['system'], chosen['station'])
        shell.location_sheet.close()

    def clear() -> None:
        shell.set_location(None, None)
        shell.location_sheet.close()

    shell.location_body.clear()
    with shell.location_body:
        ui.label('Where are you?').classes('text-lg')
        ui.label(
            'Setting this fills empty starting points in Run, Direct, Nav, '
            'Buy, Sell and Local. You can still change them in each form.'
        ).classes('text-sm text-gray-600')
        build_system_autocomplete_input(
            label='Current system',
            value=chosen['system'],
            on_text_changed=set_system,
            tooltip='The system you are in.',
            suggest_systems=partial(safe_suggest_systems, shell),
            input_classes='w-full',
        )
        station = AutocompleteInput(
            label='Current station (optional)',
            value=chosen['station'],
            fetch_suggestions=suggest_stations,
            on_text_changed=lambda value: chosen.update(station=value),
            selection_text=lambda suggestion: str(
                getattr(suggestion, 'station_name', suggestion.value)
            ),
            tooltip='The station you are docked at.',
            input_classes='w-full',
        )
        stations.append(station)
        station.build()
        with ui.row().classes('w-full justify-end gap-2'):
            ui.button('Clear', on_click=clear).props('flat')
            ui.button('Save location', on_click=save)
