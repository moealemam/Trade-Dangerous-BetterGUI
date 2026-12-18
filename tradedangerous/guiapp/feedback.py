"""Notifications for the GUI: toasts, their history, and friendly failures.

Every message goes through this module so that icons, colours, timing and
position stay consistent. A page that owns a :class:`FeedbackCenter` gets
toasts with action buttons and a history; anywhere else (the detached
checklist window, for instance) falls back to NiceGUI's plain notification.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
import re
from typing import Any, Literal
import weakref

from nicegui import context, ui

Kind = Literal['success', 'info', 'warning', 'error']

ICONS: dict[str, str] = {
    'success': 'check_circle',
    'info': 'info',
    'warning': 'warning',
    'error': 'error',
}
_FALLBACK_COLOURS = {
    'success': 'positive',
    'info': None,
    'warning': 'warning',
    'error': 'negative',
}
TOAST_SECONDS = 5.0
HISTORY_LIMIT = 50


@dataclass(slots=True)
class Action:
    """A button on a toast."""

    label: str
    handler: Callable[[], Any]


@dataclass(slots=True, eq=False)
class Notice:
    """One notification. ``count`` grows when the same one repeats."""

    kind: Kind
    message: str
    detail: str = ''
    actions: tuple[Action, ...] = ()
    count: int = 1
    at: datetime = field(default_factory=datetime.now)
    seen: bool = False


_centers: weakref.WeakKeyDictionary[Any, 'FeedbackCenter'] = (
    weakref.WeakKeyDictionary()
)


class FeedbackCenter:
    """Toast host plus notification history for one browser page."""

    def __init__(self) -> None:
        self.history: list[Notice] = []
        self._cards: dict[int, Any] = {}
        self._host: Any = None
        self._badge: Any = None
        self._list: Any = None

    def build_host(self) -> None:
        """Create the toast area and register this page's center."""
        self._host = ui.column().classes('td-toasts').props(
            'role=status aria-live=polite'
        )
        _centers[context.client] = self

    def build_bell(self) -> None:
        """The header button that opens the notification history."""
        with ui.button(icon='notifications').props(
            'flat round dense aria-label="Notifications"'
        ).classes('td-icon-button').mark('notifications'):
            self._badge = ui.badge('0').props('floating color=negative')
            with ui.menu().classes('td-notices').on('show', self._mark_seen):
                with ui.row().classes('w-full items-center justify-between p-2'):
                    ui.label('Notifications').classes('text-weight-medium')
                    ui.button('Clear', on_click=self.clear).props('flat dense')
                self._list = ui.column().classes('w-full gap-0 p-2')
        self._refresh_history()

    def push(
        self,
        kind: Kind,
        message: str,
        *,
        detail: str = '',
        actions: tuple[Action, ...] = (),
    ) -> Notice:
        latest = self.history[-1] if self.history else None
        if (
            latest is not None
            and (latest.kind, latest.message, latest.detail)
            == (kind, message, detail)
        ):
            # Say it once with a count, rather than stacking copies.
            notice = latest
            notice.count += 1
            notice.at = datetime.now()
            notice.seen = False
            notice.actions = actions
            self._dismiss(notice)
        else:
            notice = Notice(kind, message, detail, actions)
            self.history.append(notice)
            del self.history[:-HISTORY_LIMIT]
        self._show(notice)
        self._refresh_history()
        return notice

    def clear(self) -> None:
        for notice in self.history:
            self._dismiss(notice)
        self.history.clear()
        self._refresh_history()

    # -- internals ---------------------------------------------------------

    def _show(self, notice: Notice) -> None:
        if self._host is None:
            return
        with self._host:
            card = ui.row().classes(
                f'td-toast td-toast-{notice.kind} no-wrap items-start'
            )
            if notice.kind == 'error':
                card.props('role=alert')
            self._cards[id(notice)] = card
            with card:
                ui.icon(ICONS[notice.kind]).classes('td-toast-icon')
                with ui.column().classes('gap-1 min-w-0 flex-1'):
                    text = notice.message
                    if notice.count > 1:
                        text = f'{text} (×{notice.count})'
                    ui.label(text).classes('td-toast-message')
                    if notice.detail:
                        ui.label(notice.detail).classes('td-toast-detail')
                    if notice.actions:
                        with ui.row().classes('gap-2'):
                            for action in notice.actions:
                                ui.button(
                                    action.label,
                                    color=None,
                                    on_click=self._runner(notice, action),
                                ).props('flat dense no-caps')
                ui.button(
                    icon='close',
                    color=None,
                    on_click=lambda: self._dismiss(notice),
                ).props('flat round dense size=sm aria-label="Dismiss"')
                if notice.kind != 'error':
                    # Errors stay until dismissed.
                    ui.timer(
                        TOAST_SECONDS,
                        lambda: self._dismiss(notice),
                        once=True,
                    )

    def _runner(self, notice: Notice, action: Action) -> Callable[[], Any]:
        def run() -> Any:
            # Run first: the handler needs this button's still-live slot.
            result = action.handler()
            self._dismiss(notice)
            return result
        return run

    def _dismiss(self, notice: Notice) -> None:
        card = self._cards.pop(id(notice), None)
        if card is not None and not card.is_deleted:
            card.delete()

    def _mark_seen(self) -> None:
        for notice in self.history:
            notice.seen = True
        self._refresh_badge()

    def _refresh_badge(self) -> None:
        if self._badge is None:
            return
        unseen = sum(1 for notice in self.history if not notice.seen)
        self._badge.text = str(unseen)
        self._badge.set_visibility(unseen > 0)

    def _refresh_history(self) -> None:
        self._refresh_badge()
        if self._list is None:
            return
        self._list.clear()
        with self._list:
            if not self.history:
                ui.label('Nothing yet.').classes('text-sm')
            for notice in reversed(self.history):
                with ui.row().classes('w-full no-wrap items-start gap-2 py-1'):
                    ui.icon(ICONS[notice.kind]).classes(
                        f'td-notice-icon td-notice-{notice.kind}'
                    )
                    with ui.column().classes('gap-0 min-w-0 flex-1'):
                        suffix = (
                            f' (×{notice.count})' if notice.count > 1 else ''
                        )
                        ui.label(notice.message + suffix).classes('text-sm')
                        if notice.detail:
                            ui.label(notice.detail).classes('text-xs')
                        ui.label(f'{notice.at:%H:%M:%S}').classes('text-xs')


def _notify(kind: Kind, message: str, **options: Any) -> None:
    try:
        center = _centers.get(context.client)
    except RuntimeError:
        center = None
    if center is not None:
        center.push(kind, message, **options)
        return
    colour = _FALLBACK_COLOURS[kind]
    ui.notify(message, **({'color': colour} if colour else {}))


def success(message: str, **options: Any) -> None:
    _notify('success', message, **options)


def info(message: str, **options: Any) -> None:
    _notify('info', message, **options)


def warning(message: str, **options: Any) -> None:
    _notify('warning', message, **options)


def error(message: str, **options: Any) -> None:
    _notify('error', message, **options)


# ---------------------------------------------------------------------------
# Turning failures into something a player can act on

Fix = Literal['none', 'loosen', 'edit', 'import', 'ship', 'update']


@dataclass(frozen=True, slots=True)
class Failure:
    """A failure in plain words. ``empty`` means "found nothing", not broken."""

    message: str
    detail: str = ''
    fix: Fix = 'none'
    empty: bool = False
    # A name Trade Dangerous could not find, for a "did you mean" lookup.
    unknown_name: str | None = None


_EMPTY_TYPES = {
    'NoProfitableTrades', 'NoReachableRoute', 'NoTowardsProgress',
    'NoLoopRoute', 'NoViaRoute', 'NoUniqueRoute', 'NoRouteError',
    'PlannerResultError',
}
_UNKNOWN_TYPES = {'UnknownSystem', 'UnknownStation', 'UnknownPlace'}
_AMBIGUOUS_TYPES = {
    'AmbiguousSystem', 'AmbiguousStation', 'AmbiguousPlace', 'AmbiguityError',
}
_QUOTED = re.compile(
    r"""["'\u2018\u201c](.+?)["'\u2019\u201d](?=[\s.,;:)]|$)"""
)
_UNKNOWN_TEXT = re.compile(
    r'(unknown|unrecogni[sz]ed|not found|no such|could not find|no match)'
    r'.*(system|station|place|item)|'
    r'(system|station|place|item).*(unknown|unrecogni[sz]ed|not found)',
    re.IGNORECASE,
)


def _first_lines(text: str) -> str:
    """The message itself, without NoDataError's generic footer or a SQL dump."""
    cleaned = re.split(r'\nPossible causes:|\n\[SQL:', text, maxsplit=1)[0]
    cleaned = re.sub(r'^(Error|ERROR):\s*', '', cleaned.strip())
    if len(cleaned) > 300:
        cleaned = cleaned[:297].rstrip() + '...'
    return cleaned


def explain_failure(error_type: str | None, text: str | None) -> Failure:
    """Map a command's failure to a friendly message and, if any, a fix."""
    kind = error_type or ''
    text = str(text or '')
    detail = _first_lines(text)
    lowered = text.lower()

    if kind == 'InvalidForm':
        needs_ship = any(
            name in text
            for name in ('Capacity', 'Credits', 'Jump Range')
        )
        return Failure(
            detail or 'The form needs another look.',
            fix='ship' if needs_ship else 'edit',
        )
    if (
        kind == 'MissingDB'
        or 'no trading data for any station' in lowered
        or 'no such table' in lowered
        or 'unable to open database' in lowered
    ):
        return Failure(
            'There is no market data yet',
            'Run an import to download it, then try again.',
            fix='import',
        )
    if 'only contains trading data for one station' in lowered:
        return Failure('There is too little market data', detail, fix='import')
    if 'database is locked' in lowered or 'databaselocked' in lowered:
        return Failure(
            'The database is busy',
            'Another program is writing to it. Try again in a moment.',
        )
    if kind in _EMPTY_TYPES or kind == 'NoDataError':
        return Failure(
            'Nothing matched your search', detail, fix='loosen', empty=True,
        )
    if kind in _AMBIGUOUS_TYPES:
        return Failure('That name matches more than one place', detail, fix='edit')
    if kind in _UNKNOWN_TYPES or _UNKNOWN_TEXT.search(detail):
        # "unknown system: 'x'" or "Unrecognized item: x"
        quoted = _QUOTED.search(detail) or re.search(r':\s*(\S.*)$', detail)
        return Failure(
            detail or 'That name was not found',
            fix='edit',
            unknown_name=quoted.group(1) if quoted else None,
        )
    if kind in {'GameFolderError', 'JournalException', 'GameException'}:
        return Failure('The game journal could not be read', detail)
    return Failure('The search could not be completed', detail)
