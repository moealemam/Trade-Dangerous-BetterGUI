"""How the GUI writes numbers, credits and data ages."""

from __future__ import annotations

import re

_AGE_TEXT = re.compile(r'(\d+(?:\.\d+)?)\s*(min|hr|d)?$')
_AGE_DAYS = {'min': 1 / 1440, 'hr': 1 / 24, 'd': 1.0, None: 1.0}


def short_credits(amount: float) -> str:
    """1,240,000 as '1.24M'."""
    for size, suffix in ((1e9, 'B'), (1e6, 'M'), (1e3, 'K')):
        if abs(amount) >= size:
            return f'{amount / size:.2f}{suffix}'
    return f'{amount:,.0f}'


def table_credits(amount: float) -> str:
    """Exact up to a million, where every credit matters; short above that."""
    return short_credits(amount) if abs(amount) >= 1e6 else f'{amount:,.0f}'


def age_days(value: object) -> float | None:
    """An age in days from a number or any of TD's own spellings.

    Commands report ages as plain days ('  35.65') or, for Direct, with a
    unit ('12.0min', '3.9hr', '1,204d'). Unknown ages ('-') are None.
    """
    if isinstance(value, (int, float)):
        return float(value)
    match = _AGE_TEXT.match(str(value or '').strip().replace(',', ''))
    if match is None:
        return None
    return float(match[1]) * _AGE_DAYS[match[2]]


def age_text(days: float) -> str:
    if days * 24 < 1:
        return '<1h'
    if days < 2:
        return f'{days * 24:.0f}h'
    return f'{days:,.0f}d'


def age_level(days: float) -> str:
    """How far to trust a price this old; names a colour in themes.css."""
    if days < 1:
        return 'fresh'
    if days < 7:
        return 'recent'
    return 'old' if days < 30 else 'stale'
