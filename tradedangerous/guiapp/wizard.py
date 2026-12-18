"""The first-run guide: where data comes from, your journal, your ship, a route.

It asks only what is needed to get a first route, and every answer can be
changed later in the places it ends up (Import, Settings, the ship profile).
The guide is shown once. Its last step waits for the first import to finish,
because a route can't be planned before there are prices.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from nicegui import ui

from .import_sources import IMPORT_SOURCES
from .profiles import GuiStore

# The two sources that give a working database. The rest add to one.
FIRST_SOURCES = ('eddblink', 'spansh')


def needs_guide(store: GuiStore) -> bool:
    """Whether to offer the guide: a first run that hasn't been through it."""
    return store.data_mode is None and not store.layout.get('wizard_done')


def needs_route_step(store: GuiStore) -> bool:
    """Whether the guide is waiting for data to offer a first route."""
    return (
        store.data_mode is not None
        and bool(store.layout.get('wizard_route_pending'))
    )


def finish(store: GuiStore, *, route_next: bool) -> None:
    store.layout['wizard_done'] = True
    store.layout['wizard_route_pending'] = route_next


def restart(store: GuiStore) -> None:
    """Let the guide appear again (Settings offers this)."""
    store.layout.pop('wizard_done', None)
    store.layout.pop('wizard_route_pending', None)


@dataclass(slots=True)
class GuideAnswers:
    source: str = 'eddblink'
    journal_dir: str | None = None
    follow_game: bool = False
    ship_name: str | None = None
    capacity: int | None = None
    jump_range: float | None = None


def _number(value: Any, kind: type) -> Any:
    try:
        number = kind(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


class GuideDialog:
    """Four short steps in one dialog; ``ask`` returns the answers or None."""

    def __init__(self, *, journal_dir: str | None, ship_name: str | None) -> None:
        self.answers = GuideAnswers(
            journal_dir=journal_dir, ship_name=ship_name,
        )
        self._dialog: Any = None
        self._stepper: Any = None

    async def ask(self) -> GuideAnswers | None:
        answers = self.answers
        self._dialog = ui.dialog().props('persistent')
        with self._dialog, ui.card().style(
            'width: min(40rem, 94vw); max-width: 94vw;'
        ).mark('guide'):
            ui.label('Welcome to Trade Dangerous').classes('text-xl')
            ui.label(
                'Four quick questions to get you to your first route. You can '
                'change any of them later.'
            ).classes('text-sm td-muted')
            with ui.stepper().props('flat vertical animated').classes(
                'w-full'
            ) as self._stepper:
                with ui.step('Where should prices come from?'):
                    self._source_step(answers)
                    self._nav(first=True)
                with ui.step('Your game journal'):
                    self._journal_step(answers)
                    self._nav()
                with ui.step('Your ship'):
                    self._ship_step(answers)
                    self._nav(last=True)
        return await self._dialog

    def _nav(self, *, first: bool = False, last: bool = False) -> None:
        with ui.stepper_navigation():
            if last:
                ui.button(
                    'Get my data', icon='cloud_download',
                    on_click=lambda: self._dialog.submit(self.answers),
                ).props('no-caps').mark('guide-finish')
            else:
                ui.button('Next', on_click=self._stepper.next).props(
                    'no-caps'
                ).mark('guide-next')
            if not first:
                ui.button('Back', on_click=self._stepper.previous).props(
                    'flat no-caps'
                )
            ui.button(
                'Skip the guide', on_click=lambda: self._dialog.submit(None),
            ).props('flat no-caps').mark('guide-skip')

    def _source_step(self, answers: GuideAnswers) -> None:
        options = {
            key: f'{IMPORT_SOURCES[key].label}: {IMPORT_SOURCES[key].summary}'
            for key in FIRST_SOURCES
        }
        ui.radio(
            options, value=answers.source,
            on_change=lambda event: setattr(answers, 'source', event.value),
        ).mark('guide-source')

    def _journal_step(self, answers: GuideAnswers) -> None:
        ui.label(
            'Trade Dangerous can read your journal to know where you are, how '
            'much you have and what you are carrying. Leave the folder blank '
            'to find it automatically.'
        ).classes('text-sm')
        ui.input(
            'Journal folder', value=answers.journal_dir or '',
            placeholder='Find it automatically',
            on_change=lambda event: setattr(
                answers, 'journal_dir', (event.value or '').strip() or None,
            ),
        ).props('outlined dense clearable').classes('w-full').mark(
            'guide-journal'
        )
        ui.switch(
            'Follow the game while I play',
            value=answers.follow_game,
            on_change=lambda event: setattr(answers, 'follow_game', event.value),
        ).mark('guide-follow')

    def _ship_step(self, answers: GuideAnswers) -> None:
        ui.label(
            'Routes depend on how much you can carry and how far you can jump. '
            'Your ship\'s outfitting screen shows both.'
        ).classes('text-sm')
        ui.input(
            'Ship name', value=answers.ship_name or '',
            on_change=lambda event: setattr(
                answers, 'ship_name', (event.value or '').strip() or None,
            ),
        ).props('outlined dense').classes('w-full').mark('guide-ship')
        with ui.row().classes('w-full gap-3'):
            ui.number(
                'Cargo capacity (t)', value=answers.capacity, min=1, step=1,
                format='%.0f',
                on_change=lambda event: setattr(
                    answers, 'capacity', _number(event.value, int),
                ),
            ).props('outlined dense').classes('w-48').mark('guide-capacity')
            ui.number(
                'Jump range, laden (ly)', value=answers.jump_range, min=0.1,
                step=0.1,
                on_change=lambda event: setattr(
                    answers, 'jump_range', _number(event.value, float),
                ),
            ).props('outlined dense').classes('w-56').mark('guide-jump')


class FirstRouteDialog:
    """The guide's last step: pick where to start and, if you like, where to."""

    def __init__(self, *, start: str | None) -> None:
        self.start = start
        self.end: str | None = None

    async def ask(self) -> tuple[str, str | None] | None:
        dialog = ui.dialog()
        with dialog, ui.card().style('width: min(30rem, 94vw);').mark(
            'first-route'
        ):
            ui.label('Plan your first route').classes('text-xl')
            ui.label(
                'Your prices are in. Where are you, and is there somewhere '
                'you want to end up?'
            ).classes('text-sm td-muted')
            ui.input(
                'Starting system', value=self.start or '',
                on_change=lambda event: setattr(
                    self, 'start', (event.value or '').strip() or None,
                ),
            ).props('outlined dense autofocus').classes('w-full').mark(
                'first-start'
            )
            ui.input(
                'Destination system (optional)',
                on_change=lambda event: setattr(
                    self, 'end', (event.value or '').strip() or None,
                ),
            ).props('outlined dense').classes('w-full').mark('first-end')
            with ui.row().classes('w-full justify-end gap-2'):
                ui.button(
                    'Not now', on_click=lambda: dialog.submit(None),
                ).props('flat no-caps').mark('first-route-skip')
                ui.button(
                    'Find a route',
                    on_click=lambda: dialog.submit(
                        (self.start, self.end) if self.start else False
                    ),
                ).props('no-caps').mark('first-route-go')
        result = await dialog
        if result is False:
            ui.notify('Enter a starting system.', type='warning')
            return await self.ask()
        return result
