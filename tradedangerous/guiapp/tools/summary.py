"""One-line summaries: what a form will search for, and what it found."""

from __future__ import annotations

from typing import Any

from tradedangerous.guiapp.formats import short_credits
from tradedangerous.guiapp.results_view import structured_rows
from .registry import tool_label


def _text(values: dict[str, Any], key: str) -> str:
    return str(values.get(key) or '').strip()


def _count(number: int, noun: str) -> str:
    return f'{number:,} {noun}' + ('' if number == 1 else 's')


def form_summary(tool_id: str, values: dict[str, Any]) -> str:
    """The form in one line, for the bar shown while the form is collapsed."""
    parts = [tool_label(tool_id)]
    if tool_id == 'run':
        start, end = _text(values, 'starting'), _text(values, 'ending')
        parts.append(f'from {start}' if start else 'from anywhere')
        if end:
            parts.append(f'to {end}')
        elif _text(values, 'goalSystem'):
            parts.append(f'towards {_text(values, "goalSystem")}')
        if values.get('loop'):
            parts.append('loop')
        if values.get('hops'):
            parts.append(_count(int(values['hops']), 'hop'))
    elif tool_id == 'trade':
        if values.get('local'):
            parts.append(f'within {_text(values, "originSystem") or "?"}')
        else:
            parts.append(
                f'{_text(values, "origin") or "?"} → '
                f'{_text(values, "dest") or "?"}'
            )
    elif tool_id == 'nav':
        parts.append(
            f'{_text(values, "starting") or "?"} → '
            f'{_text(values, "ending") or "?"}'
        )
    elif tool_id == 'export':
        tables = values.get('tables')
        if tables is not None:
            parts.append(_count(len([t for t in tables.split(',') if t]), 'table'))
        parts.append(f'to {_text(values, "path") or "the data folder"}')
    elif tool_id == 'maintenance':
        parts.append(
            'rebuild' if values.get('action') == 'rebuild' else 'optimise'
        )
    elif tool_id == 'market':
        parts.append(_text(values, 'origin') or 'no station chosen')
    else:
        search = ', '.join(_text(values, 'search').splitlines())
        if search:
            parts.append(search)
        near = _text(values, 'near')
        if near:
            parts.append(f'near {near}')
        distance = values.get('distance') or values.get('ly')
        if distance:
            parts.append(f'within {distance:g} ly')
    if values.get('allowIllegal') and tool_id in ('run', 'trade', 'sell'):
        parts.append('illegal goods too')
    for key, label in (('supply', 'supply'), ('demand', 'demand')):
        if values.get(key):
            parts.append(f'{label} ≥ {int(values[key]):,}')
    return ' · '.join(parts)


def result_summary(tool_id: str, structured: Any) -> str | None:
    """What a finished search found, or None when it found nothing."""
    if tool_id == 'run' and isinstance(structured, dict):
        routes = structured.get('routes') or []
        if not routes:
            return None
        best = max(int(route.get('total_profit') or 0) for route in routes)
        return f'{_count(len(routes), "route")} found · best +{short_credits(best)} cr'
    rows = structured_rows(structured)
    if not rows:
        return None
    if tool_id == 'export':
        return f'{_count(len(rows), "file")} saved'
    if tool_id == 'maintenance':
        return 'done'
    noun = {
        'trade': 'trade', 'local': 'system', 'nav': 'stop',
        'market': 'commodity',
    }.get(tool_id, 'station')
    if tool_id in ('buy', 'sell'):
        noun = 'result'
    text = _count(len(rows), noun).replace('commoditys', 'commodities')
    return f'{text} found'
