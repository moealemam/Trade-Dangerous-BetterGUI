"""Database-search adapters that degrade gracefully when the DB is unusable.

Every workspace autocomplete goes through these wrappers. A search failure
caused by a missing or broken database is reported once on the shell's
warning banner and the caller gets an empty fallback instead of an exception;
the banner clears itself on the next successful search.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from tradedangerous.guiapp.gui_search import GuiSearchDatabaseError

if TYPE_CHECKING:
    from tradedangerous.guiapp.shell import AppShell


SEARCH_DATABASE_ERROR_MESSAGES: dict[str | None, str] = {
    'crowdsourced': (
        'Trade Dangerous cannot currently use its database. Open Import to '
        'initialise or rebuild the crowdsourced data before using '
        'database-backed commands.'
    ),
    'solo': (
        'Trade Dangerous cannot currently use the solo database. Open Import '
        'and use Solo to initialise or rebuild the required database '
        'structure, then check your solo data source if necessary. EDMC + '
        'UpdateTD is the recommended and supported solo workflow.'
    ),
    None: (
        'Trade Dangerous cannot currently use its database. Complete the '
        'initial Import setup before using database-backed commands.'
    ),
}


def notify_search_database_state_changed(shell: 'AppShell') -> None:
    listener = getattr(shell, 'search_database_state_listener', None)
    if listener is not None:
        listener()


def safe_gui_search(
    shell: 'AppShell',
    search: Callable[..., Any],
    fallback: Any,
    *args: Any,
    **kwargs: Any,
) -> Any:
    try:
        result = search(*args, **kwargs)
    except GuiSearchDatabaseError as exc:
        if shell.search_database_error is None:
            shell.search_database_error = exc
            label = getattr(shell, 'search_database_error_label', None)
            if label is not None:
                label.text = SEARCH_DATABASE_ERROR_MESSAGES.get(
                    shell.store.data_mode,
                    SEARCH_DATABASE_ERROR_MESSAGES[None],
                )
                label.set_visibility(True)
            notify_search_database_state_changed(shell)
        return fallback
    if shell.search_database_error is not None:
        shell.search_database_error = None
        label = getattr(shell, 'search_database_error_label', None)
        if label is not None:
            label.set_visibility(False)
        notify_search_database_state_changed(shell)
    return result


def safe_suggest_systems(
    shell: 'AppShell',
    text: str,
    limit: int = 10,
) -> list[Any]:
    return safe_gui_search(
        shell,
        shell.search_service.suggest_systems,
        [],
        text,
        limit=limit,
    )


def safe_resolve_system(shell: 'AppShell', text: str) -> Any | None:
    return safe_gui_search(
        shell,
        shell.search_service.resolve_system,
        None,
        text,
    )


def safe_suggest_items(
    shell: 'AppShell',
    text: str,
    limit: int = 10,
) -> list[Any]:
    return safe_gui_search(
        shell,
        shell.search_service.suggest_items,
        [],
        text,
        limit=limit,
    )


def safe_suggest_buy_search(
    shell: 'AppShell',
    text: str,
    limit: int = 10,
) -> list[Any]:
    return safe_gui_search(
        shell,
        shell.search_service.suggest_buy_search,
        [],
        text,
        limit=limit,
    )


def safe_suggest_run_avoid(
    shell: 'AppShell',
    text: str,
    limit: int = 10,
) -> list[Any]:
    return safe_gui_search(
        shell,
        shell.search_service.suggest_run_avoid,
        [],
        text,
        limit=limit,
    )


def safe_suggest_stations(
    shell: 'AppShell',
    text: str,
    system_id: int | None = None,
    limit: int = 10,
) -> list[Any]:
    return safe_gui_search(
        shell,
        shell.search_service.suggest_stations,
        [],
        text,
        limit=limit,
        system_id=system_id,
    )
