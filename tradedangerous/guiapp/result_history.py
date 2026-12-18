"""Each tool's recent searches, with what they found."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .profiles import CommandDraft
from .session import ExecutionState
from .td_exec import GuiCommandRequest

MAX_SEARCHES = 10
# A single Local search can return tens of thousands of stations, so a count
# of searches alone would not bound the memory used.
MAX_ROWS = 60_000


def _row_count(result: Any) -> int:
    """Rows in a result, counting the stations nested inside them."""
    if not isinstance(result, dict):
        return 0
    return sum(
        1 + len(row.get('stations') or ()) if isinstance(row, dict) else 1
        for row in result.get('rows') or result.get('routes') or ()
    )


def _filled(values: dict[str, Any]) -> dict[str, Any]:
    # Forms write blanks and unticked boxes back as they are drawn.
    return {
        key: value for key, value in values.items()
        if value not in (None, '') and value is not False
    }


@dataclass(slots=True, eq=False)
class PastSearch:
    """One finished search: what was asked, and what came back."""

    params: CommandDraft
    execution: ExecutionState
    at: datetime = field(default_factory=datetime.now)
    # How its results are sorted, filtered and so on.
    views: dict[str, Any] = field(default_factory=dict)
    rows: int = 0
    # Which search this was, of all those made; the clock can tie.
    serial: int = 0

    def matches(self, draft: CommandDraft) -> bool:
        """Whether a form asks for the same thing."""
        return all(
            _filled(getattr(self.params, name)) == _filled(getattr(draft, name))
            for name in ('main_values', 'advanced_values', 'context_overrides')
        )


class ResultHistory:
    """The last few successful searches of every tool, oldest first."""

    def __init__(self) -> None:
        self._searches: dict[str, list[PastSearch]] = {}
        self._made = 0

    def add(
        self, request: GuiCommandRequest, execution: ExecutionState,
    ) -> None:
        searches = self._searches.setdefault(request.command, [])
        searches.append(PastSearch(
            CommandDraft(
                dict(request.main_values),
                dict(request.advanced_values),
                dict(request.context_overrides),
            ),
            execution,
            rows=_row_count(execution.structured_result),
            serial=self._made,
        ))
        self._made += 1
        while len(searches) > 1 and (
            len(searches) > MAX_SEARCHES
            or sum(search.rows for search in searches) > MAX_ROWS
        ):
            del searches[0]

    def recent(self, limit: int) -> list[tuple[str, PastSearch]]:
        """The latest searches of any tool, newest first."""
        everything = [
            (command, search)
            for command, searches in self._searches.items()
            for search in searches
        ]
        everything.sort(key=lambda entry: entry[1].serial, reverse=True)
        return everything[:limit]

    def searches(self, command: str) -> list[PastSearch]:
        return self._searches.get(command, [])

    def index_of(
        self, command: str, execution: ExecutionState | None,
    ) -> int | None:
        """Where a result on screen is, or None if it isn't kept (a failure)."""
        for index, search in enumerate(self.searches(command)):
            if search.execution is execution:
                return index
        return None
