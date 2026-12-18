"""The Home page: where you are, what to do next, and what you did last."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from nicegui import ui

from .live_journal import LiveState

# Cargo shown as quick actions; any more would just be noise.
MAX_CARGO_ACTIONS = 4


def ago(when: datetime) -> str:
    seconds = max(0, int((datetime.now() - when).total_seconds()))
    if seconds < 90:
        return 'just now'
    if seconds < 5400:
        return f'{round(seconds / 60)} min ago'
    if seconds < 172800:
        return f'{round(seconds / 3600)} h ago'
    return f'{round(seconds / 86400)} days ago'


class HomeWorkspace:
    """Everything here is a read of the shell, drawn again when it changes."""

    def __init__(self, shell: Any) -> None:
        self.shell = shell

    def build(self) -> None:
        with ui.column().classes('w-full gap-3').mark('home'):
            self._freshness()
            self._whereabouts()
            self._actions()
            self._recent()

    # -- pieces --------------------------------------------------------------

    def _freshness(self) -> None:
        shell = self.shell
        with ui.card().classes('w-full gap-1'):
            ui.label('Market data')
            with ui.row().classes('items-center gap-3'):
                ui.label(shell.price_age_text or 'Checking...').classes(
                    'td-data-age td-stale' if shell.price_age_stale
                    else 'td-data-age'
                ).mark('home-data-age')
                ui.button(
                    'Update', icon='cloud_download', on_click=shell.open_import,
                ).props('no-caps').mark('home-update')

    def _whereabouts(self) -> None:
        shell = self.shell
        state = shell.live_state
        store = shell.store
        with ui.card().classes('w-full gap-2'):
            ui.label('You')
            facts = []
            place = ' / '.join(
                part for part in (store.location_system, store.location_station)
                if part
            )
            facts.append(('Location', place or 'Not set'))
            ship = shell.session.ship_state
            facts.append(('Ship', ship.ship_name or 'Not set'))
            credits = shell.session.global_state.credits
            facts.append((
                'Credits', 'Not set' if credits is None else f'{credits:,} cr',
            ))
            if state is not None and state.cargo_capacity:
                facts.append((
                    'Cargo',
                    f'{state.cargo_used:,} of {state.cargo_capacity:,} t',
                ))
            with ui.element('dl').classes('td-facts'):
                for label, value in facts:
                    with ui.element('div'):
                        with ui.element('dt'):
                            ui.label(label)
                        with ui.element('dd'):
                            ui.label(value)
            with ui.row().classes('w-full items-center gap-3'):
                ui.switch(
                    'Follow the game',
                    value=shell.pref('live_journal', False),
                    on_change=lambda event: shell.set_pref(
                        'live_journal', event.value,
                    ),
                ).mark('live-journal').tooltip(
                    'Keep your location, credits and cargo up to date from '
                    'the Elite Dangerous journal while you play.'
                )
                ui.label(shell.live_status_text()).classes(
                    'text-sm td-muted'
                ).mark('live-status')

    def _actions(self) -> None:
        shell = self.shell
        state = shell.live_state
        here = shell.store.location_system
        with ui.card().classes('w-full gap-2'):
            ui.label('Do something')
            with ui.row().classes('w-full gap-2'):
                self._action(
                    'Best route from here', 'route', 'best-route',
                    shell.route_from_here,
                    enabled=bool(here),
                    why='Set your location first.',
                )
                self._action(
                    "What's near me", 'radar', 'near-me', shell.whats_near_me,
                    enabled=bool(here), why='Set your location first.',
                )
            cargo = sorted(
                (state.cargo if state else {}).items(), key=lambda kv: -kv[1],
            )[:MAX_CARGO_ACTIONS]
            if cargo:
                ui.label('Sell what you are carrying').classes('text-sm')
                with ui.row().classes('w-full gap-2'):
                    for name, count in cargo:
                        self._action(
                            f'{name} · {count:,} t', 'sell', 'sell-cargo',
                            lambda name=name: shell.sell_cargo(name),
                            enabled=bool(here), why='Set your location first.',
                        )
            elif shell.pref('live_journal', False):
                ui.label('Nothing in your hold.').classes('text-sm td-muted')

    @staticmethod
    def _action(
        label: str, icon: str, marker: str, handler: Callable[[], Any],
        *, enabled: bool, why: str,
    ) -> None:
        button = ui.button(label, icon=icon, on_click=handler).props(
            'no-caps'
        ).mark(marker)
        button.set_enabled(enabled)
        if not enabled:
            button.tooltip(why)

    def _recent(self) -> None:
        shell = self.shell
        # Imported here: the tool registry imports this module.
        from .tools import tool_label
        from .tools.summary import form_summary

        recent = shell.history.recent(8)
        with ui.card().classes('w-full gap-1'):
            ui.label('Recent searches')
            if not recent:
                ui.label('Searches you make appear here.').classes(
                    'text-sm td-muted'
                )
            for command, search in recent:
                ui.button(
                    f'{form_summary(command, search.params.main_values)}',
                    icon='history',
                    on_click=lambda command=command, search=search: (
                        shell.open_past_search(command, search)
                    ),
                ).props('flat no-caps align=left').classes('w-full').mark(
                    'recent-search'
                ).tooltip(f'{tool_label(command)} · {ago(search.at)}')


def live_status_text(
    *, enabled: bool, state: LiveState | None, problem: str | None,
) -> str:
    """One line on whether following the game is working."""
    if not enabled:
        return 'Off'
    if problem:
        return problem
    if state is None or state.journal is None:
        return 'Looking for the journal...'
    if state.game_running:
        return 'Following the game'
    return 'Waiting for the game'
