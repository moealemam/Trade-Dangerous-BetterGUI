"""Remember the native window's size and place, separately for each monitor.

This runs in the native window process, not the server, so it keeps its own
small file beside the GUI state rather than sharing (and racing for) it.
"""

from __future__ import annotations

import ctypes
import json
from pathlib import Path
import sys
from threading import Lock, Timer
from types import SimpleNamespace
from typing import Any

from .profiles import resolve_gui_state_path

WINDOW_FILENAME = 'tradegui_window.json'
MIN_WIDTH, MIN_HEIGHT = 480, 480
LANDSCAPE_SIZE = (1550, 1000)
PORTRAIT_WIDTH = 1080
# Room for the title bar and taskbar.
CHROME_HEIGHT = 80
# Wait for a drag to settle before writing.
SAVE_DELAY = 0.3


def _load() -> tuple[Path, dict[str, Any]]:
    path = resolve_gui_state_path().with_name(WINDOW_FILENAME)
    if not path.exists():
        return path, {}
    return path, json.loads(path.read_text(encoding='utf-8'))


def _screen_key(screen: Any) -> str:
    return f'{screen.width}x{screen.height}@{screen.x},{screen.y}'


def _screen_at(screens: list[Any], x: float, y: float) -> Any | None:
    for screen in screens:
        if (
            screen.x <= x < screen.x + screen.width
            and screen.y <= y < screen.y + screen.height
        ):
            return screen
    return None


def default_size(screen: Any) -> tuple[int, int]:
    """Full height on a portrait screen; the usual size, if it fits, on others."""
    if screen.height > screen.width:
        return (
            min(PORTRAIT_WIDTH, screen.width),
            screen.height - CHROME_HEIGHT,
        )
    return (
        min(LANDSCAPE_SIZE[0], screen.width),
        min(LANDSCAPE_SIZE[1], screen.height - CHROME_HEIGHT),
    )


def choose_geometry(screens: list[Any], saved: dict[str, Any]) -> dict[str, int]:
    """Window arguments for the last monitor used, if it is still there."""
    if not screens:
        return {}
    by_key = {_screen_key(screen): screen for screen in screens}
    screen = by_key.get(saved.get('last'), screens[0])
    place = (saved.get('monitors') or {}).get(_screen_key(screen))
    try:
        geometry = {
            name: int(place[name]) for name in ('x', 'y', 'width', 'height')
        }
    except (KeyError, TypeError, ValueError):
        width, height = default_size(screen)
        return {'width': width, 'height': height}
    geometry['width'] = max(MIN_WIDTH, min(geometry['width'], screen.width))
    geometry['height'] = max(MIN_HEIGHT, min(geometry['height'], screen.height))
    return geometry


def record_geometry(
    screens: list[Any],
    saved: dict[str, Any],
    geometry: dict[str, int],
) -> dict[str, Any] | None:
    """Updated memory, or None for a minimised or off-screen window."""
    if geometry['width'] < MIN_WIDTH or geometry['height'] < MIN_HEIGHT:
        return None
    # The middle of the title bar decides which monitor the window is on.
    screen = _screen_at(
        screens, geometry['x'] + geometry['width'] / 2, geometry['y'] + 10,
    )
    if screen is None:
        return None
    key = _screen_key(screen)
    monitors = {**(saved.get('monitors') or {}), key: geometry}
    return {'last': key, 'monitors': monitors}


def _logical_screens(webview: Any) -> list[SimpleNamespace]:
    """Monitors in the units window positions use.

    pywebview gives window positions divided by the display scale, but
    monitor bounds as Windows reports them, which depends on whether the
    process has declared itself DPI-aware yet.
    """
    scale = 1.0
    if sys.platform == 'win32':
        scale = ctypes.windll.user32.GetDpiForSystem() / 96
    return [
        SimpleNamespace(**{
            name: round(getattr(screen, name) / scale)
            for name in ('x', 'y', 'width', 'height')
        })
        for screen in webview.screens
    ]


def starting_geometry(webview: Any) -> dict[str, int]:
    """Where to open the window. Never fails: {} keeps the caller's defaults."""
    try:
        _path, saved = _load()
        return choose_geometry(_logical_screens(webview), saved)
    except Exception:  # noqa: BLE001 - window memory must never stop the app
        return {}


def remember_window(window: Any, webview: Any) -> None:
    """Save the window's place shortly after each move or resize.

    Deliberately not done while closing: that handler runs on the window's
    own thread, where asking the window for its position stops it closing.
    """
    pending: list[Timer] = []
    lock = Lock()

    def save() -> None:
        try:
            path, saved = _load()
            updated = record_geometry(_logical_screens(webview), saved, {
                'x': int(window.x), 'y': int(window.y),
                'width': int(window.width), 'height': int(window.height),
            })
            if updated is not None and updated != saved:
                path.write_text(json.dumps(updated, indent=2), encoding='utf-8')
        except Exception:  # noqa: BLE001 - a lost position is harmless
            pass

    def changed(*_args: Any) -> None:
        with lock:
            while pending:
                pending.pop().cancel()
            timer = Timer(SAVE_DELAY, save)
            timer.daemon = True
            pending.append(timer)
            timer.start()

    window.events.moved += changed
    window.events.resized += changed
