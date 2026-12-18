"""The "Exclude illegal goods" switch shared by Run, Direct and Sell."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui


class LegalitySwitch:
    """On unless switched off, and only usable once there is legality data.

    The draft stores the exception (``allowIllegal``), so a form nobody has
    touched leaves illegal goods out.
    """

    def __init__(
        self,
        values: dict[str, Any],
        *,
        known: bool | None,
        on_changed: Callable[[], None],
        on_get_data: Callable[[], Any],
    ) -> None:
        self._values = values
        self._known = known
        self._on_changed = on_changed
        self._on_get_data = on_get_data
        self._switch: Any = None
        self._strict: Any = None
        self._missing: Any = None
        self._showing = False

    def build(self) -> None:
        with ui.row().classes('w-full items-center gap-x-6 gap-y-1'):
            self._switch = ui.switch(
                'Exclude illegal goods', on_change=self._on_switched,
            ).mark('legal-only').tooltip(
                'Leave out goods that are prohibited at the station where you '
                'would sell them.'
            )
            self._strict = ui.checkbox(
                'Also where the rules are unknown', on_change=self._on_strict,
            ).mark('legal-strict').tooltip(
                'Only sell at stations known to allow the goods.'
            )
            with ui.row().classes('items-center gap-2') as self._missing:
                ui.label("It isn't known yet what stations prohibit.").classes(
                    'text-sm'
                )
                ui.button('Get the data', on_click=self._on_get_data).props(
                    'flat dense no-caps'
                ).mark('get-legality')
        self.refresh(self._known)

    def refresh(self, known: bool | None) -> None:
        """``known`` is None while the database is still being asked."""
        if self._switch is None or self._switch.is_deleted:
            return
        self._known = known
        usable = known is not False
        excluding = usable and not self._values.get('allowIllegal')
        self._showing = True
        try:
            self._switch.value = excluding
            self._strict.value = bool(self._values.get('legalStrict'))
        finally:
            self._showing = False
        self._switch.set_enabled(usable)
        self._strict.set_visibility(excluding)
        self._missing.set_visibility(not usable)

    def _on_switched(self, event: Any) -> None:
        if self._showing:
            return
        if event.value:
            self._values.pop('allowIllegal', None)
        else:
            self._values['allowIllegal'] = True
        self._strict.set_visibility(bool(event.value))
        self._on_changed()

    def _on_strict(self, event: Any) -> None:
        if self._showing:
            return
        if event.value:
            self._values['legalStrict'] = True
        else:
            self._values.pop('legalStrict', None)
        self._on_changed()
