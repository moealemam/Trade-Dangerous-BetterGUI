"""Commander and ship-profile pane (the shell's left pane)."""
# ruff: noqa: SLF001
# This module is an extracted part of AppShell; it builds the shell's widgets
# and wires them to the shell's own (private) event handlers.


from __future__ import annotations

from typing import TYPE_CHECKING

from nicegui import ui

if TYPE_CHECKING:
    from tradedangerous.guiapp.shell import AppShell


def build_context_pane(shell: 'AppShell') -> None:
    with ui.column().classes('w-full gap-3 pr-2 box-border').style(
        'min-width: 23rem;'
    ):
        with ui.row().classes('w-full'):
            ui.button(
                'Import from Journal',
                on_click=shell._on_import_from_journal,
            ).classes('w-full').tooltip(
                'Read your commander and current ship from the Elite '
                'Dangerous journal and fill the fields below. If the '
                'journal cannot be found, set its folder in Settings.'
            )
        ui.label('Commander Details')
        shell.commander_name_input = ui.input(
            'Commander Name',
            on_change=shell._on_global_changed,
        ).classes('w-full').tooltip(
            'Commander Name (Remembered between sessions)'
        )
        shell.credits_input = ui.input(
            'Credits',
            on_change=shell._on_global_changed,
        ).classes('w-full').tooltip(
            'Credits (Remembered between sessions)'
        )
        shell.max_data_age_input = ui.input(
            'Max data age (days)',
            on_change=shell._on_global_changed,
        ).classes('w-full').tooltip(
            'Default age of data to use in queries. '
            '(Remembered between sessions)'
        )

        ui.separator()
        ui.label('Ship Profile')
        shell.profile_select = ui.select(
            shell._profile_options(),
            value=shell.session.selected_profile_id,
            label='Ship Profile',
            on_change=shell._on_profile_changed,
        ).classes('w-full').tooltip(
            'Select the active ship profile.'
        )
        shell.ship_name_input = ui.input(
            'Ship Name',
            on_change=shell._on_ship_changed,
        ).classes('w-full').tooltip(
            'Display name for the selected ship profile.'
        )
        with ui.row().classes('w-full gap-3 no-wrap'):
            shell.capacity_input = ui.input(
                'Capacity',
                on_change=shell._on_ship_changed,
            ).classes('min-w-0 flex-1').tooltip(
                'Maximum cargo space of selected ship.'
            )
            shell.reserved_capacity_input = ui.input(
                'Reserved Capacity',
                on_change=shell._on_ship_changed,
            ).classes('min-w-0 flex-1').tooltip(
                'Cargo capacity to keep in reserve. Effective Capacity '
                'is Capacity minus Reserved Capacity.'
            )
        shell.effective_capacity_label = ui.label('Effective Capacity:')
        shell.insurance_input = ui.input(
            'Insurance',
            on_change=shell._on_ship_changed,
        ).classes('w-full').tooltip(
            'Credits to keep in reserve for ship insurance rebuy.'
        )
        shell.jump_range_full_input = ui.input(
            'Jump Range (Full)',
            on_change=shell._on_ship_changed,
        ).classes('w-full').tooltip(
            'Stored laden jump-range baseline for the selected '
            'ship profile.'
        )
        shell.jump_range_empty_input = ui.input(
            'Jump Range (Empty)',
            on_change=shell._on_ship_changed,
        ).classes('w-full').tooltip(
            'Stored empty jump-range baseline for the selected '
            'ship profile.'
        )

        ui.separator()
        with ui.row().classes('w-full gap-2'):
            ui.button('New', on_click=shell._on_new_profile)
            ui.button('Save', on_click=shell._on_save_profile)
            ui.button('Revert', on_click=shell._on_revert_profile)
            ui.button(
                'Delete',
                on_click=shell._on_delete_profile,
            ).props('outline color=primary text-color=negative').style(
                'background: #000000;'
            )
