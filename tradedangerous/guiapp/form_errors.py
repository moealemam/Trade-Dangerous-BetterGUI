"""Show validation problems on the form fields that caused them."""

from __future__ import annotations

import re
from typing import Any

from nicegui import ui
from nicegui.element import Element

# Validator messages name CLI-side concepts; these are the labels on screen.
_LABELS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r'requires an origin', ('Origin System',)),
    (r'requires a destination', ('Destination System',)),
    (r'To and Towards', ('To System', 'Towards')),
    (r'requires Near', ('Near',)),
    (r'requires Station', ('System', 'Station')),
    (r'requires Start', ('Start',)),
    (r'requires End', ('End',)),
    (r'(requires|accepts).*Search|search term', ('Item search',)),
    (r'--gt .*--lt', ('GT', 'LT')),
    (r'^supply\b', ('Min supply',)),
    (r'^demand\b', ('Min demand',)),
    (r'^(ly|distance)\b', ('Distance (ly)',)),
    (r'^lyPer\b', ('Max jump (ly)',)),
    (r'^minAge\b', ('Minimum age (days)',)),
    (r'^limit\b', ('Limit',)),
    (r'^(lsMax|maxLs)\b', ('LS max',)),
)


def _fields(host: Any) -> list[Element]:
    if host is None:
        return []
    return [
        element for element in host.descendants() if 'label' in element.props
    ]


def clear_form_errors(host: Any) -> None:
    for field in _fields(host):
        if 'td-invalid' in field.classes:
            field.classes(remove='td-invalid')
            field.props(remove='error error-message')


def show_form_errors(host: Any, problems: list[str]) -> list[str]:
    """Mark each problem's field. Returns the problems with no field here."""
    clear_form_errors(host)
    fields = _fields(host)
    unplaced = []
    first: Element | None = None
    for problem in problems:
        labels = next(
            (names for pattern, names in _LABELS if re.search(pattern, problem)),
            (),
        )
        matched = [field for field in fields if field.props['label'] in labels]
        if not matched:
            unplaced.append(problem)
            continue
        for field in matched:
            field.classes(add='td-invalid')
            field.props['error'] = True
            field.props['error-message'] = problem
            field.update()
        first = first or matched[0]
    if first is not None:
        ui.run_javascript(
            f'getHtmlElement({first.id})'
            '?.scrollIntoView({behavior: "smooth", block: "center"})'
        )
    return unplaced
