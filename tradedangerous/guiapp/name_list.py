"""A short list of names, added through autocomplete and removed by chip."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui

from .autocomplete import AutocompleteInput


def split_names(value: Any) -> list[str]:
    """Names as drafts store them: one per line, or separated by commas."""
    return [
        name.strip()
        for name in str(value or '').replace(',', '\n').splitlines()
        if name.strip()
    ]


class NameList:
    def __init__(
        self,
        label: str,
        values: dict[str, Any],
        key: str,
        *,
        suggest: Callable[[str], list[Any]],
        on_changed: Callable[[], None],
        tooltip: str,
    ) -> None:
        self._label = label
        self._values = values
        self._key = key
        self._suggest = suggest
        self._on_changed = on_changed
        self._tooltip = tooltip
        self._typed = ''
        self._input: AutocompleteInput | None = None
        self._chips: Any = None

    def build(self) -> None:
        with ui.column().classes('w-full gap-2'):
            with ui.row().classes('w-full items-end gap-3 no-wrap'):
                self._input = AutocompleteInput(
                    label=self._label,
                    fetch_suggestions=self._suggest,
                    on_text_changed=self._on_typed,
                    on_selected=lambda _suggestion: self.add(self._typed),
                    tooltip=self._tooltip,
                    input_classes='min-w-0 flex-1',
                )
                self._input.build()
                ui.button('Add', on_click=lambda: self.add(self._typed))
            self._chips = ui.row().classes('w-full gap-1')
        self._show()

    def _on_typed(self, text: str) -> None:
        self._typed = text

    def add(self, name: str) -> None:
        name = name.strip()
        names = split_names(self._values.get(self._key))
        if name and name.casefold() not in (held.casefold() for held in names):
            self._save([*names, name])
        self._typed = ''
        self._input.clear()

    def remove(self, name: str) -> None:
        names = split_names(self._values.get(self._key))
        self._save([held for held in names if held != name])

    def _save(self, names: list[str]) -> None:
        if names:
            self._values[self._key] = '\n'.join(names)
        else:
            self._values.pop(self._key, None)
        self._show()
        self._on_changed()

    def _show(self) -> None:
        self._chips.clear()
        with self._chips:
            for name in split_names(self._values.get(self._key)):
                ui.button(
                    name, icon='close',
                    on_click=lambda name=name: self.remove(name),
                ).props('outline dense no-caps size=sm').tooltip('Remove')
