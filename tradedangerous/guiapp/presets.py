"""Saved presets: a tool's whole form, kept under a name.

A preset is a snapshot of the form's fields, such as "Big hauler loop" for Run.
Nothing about the ship or commander is in it, so one preset works with any ship
profile, and loading it never changes who you are.
"""

from __future__ import annotations

from typing import Any

from .profiles import CommandDraft, GuiStore

MAX_NAME = 60
# Left out because they are about this moment, not about what to search for.
_TRANSIENT = frozenset({'all', 'clean', 'optimize', 'force'})


def clean_name(name: str | None) -> str:
    """A name as it will be stored: one line, no stray spaces, not too long."""
    return ' '.join(str(name or '').split())[:MAX_NAME]


def names(store: GuiStore, tool_id: str) -> list[str]:
    return sorted(store.presets.get(tool_id, {}), key=str.casefold)


def find(store: GuiStore, tool_id: str, name: str) -> str | None:
    """The stored spelling of a name, ignoring case; None if there is none."""
    wanted = clean_name(name).casefold()
    for stored in store.presets.get(tool_id, {}):
        if stored.casefold() == wanted:
            return stored
    return None


def save(store: GuiStore, tool_id: str, name: str, draft: CommandDraft) -> str:
    """Keep the form under a name, replacing a preset of that name.

    Returns the name it was stored under. A name that only differs by case
    replaces the existing one instead of sitting beside it.
    """
    name = clean_name(name)
    if not name:
        raise ValueError('A preset needs a name.')
    name = find(store, tool_id, name) or name
    snapshot = draft.to_dict()
    snapshot['main_values'] = {
        key: value for key, value in snapshot['main_values'].items()
        if key not in _TRANSIENT and value not in (None, '')
    }
    snapshot['advanced_values'] = {
        key: value for key, value in snapshot['advanced_values'].items()
        if value not in (None, '')
    }
    store.presets.setdefault(tool_id, {})[name] = snapshot
    return name


def load(store: GuiStore, tool_id: str, name: str) -> CommandDraft | None:
    saved = store.presets.get(tool_id, {}).get(name)
    return None if saved is None else CommandDraft.from_dict(saved)


def apply(store: GuiStore, tool_id: str, name: str) -> bool:
    """Replace the tool's form with a preset. False if there isn't one."""
    preset = load(store, tool_id, name)
    if preset is None:
        return False
    draft = store.get_or_create_draft(tool_id)
    draft.main_values = preset.main_values
    draft.advanced_values = preset.advanced_values
    draft.context_overrides = preset.context_overrides
    return True


def delete(store: GuiStore, tool_id: str, name: str) -> bool:
    named = store.presets.get(tool_id, {})
    if name not in named:
        return False
    del named[name]
    if not named:
        store.presets.pop(tool_id, None)
    return True


def summary(store: GuiStore, tool_id: str, name: str) -> str:
    """What a preset holds, in a line, for its menu entry's tooltip."""
    preset = load(store, tool_id, name)
    if preset is None:
        return ''
    from .tools.summary import form_summary
    values: dict[str, Any] = preset.main_values
    return form_summary(tool_id, values)
