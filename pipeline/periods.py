"""Helpers for monthly periods written as 'YYYY-MM' strings.

'YYYY-MM' strings sort correctly as text, so plain < / max() comparisons work.
"""

from __future__ import annotations

import re

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def check_period(period: str) -> str:
    if not isinstance(period, str) or not _PERIOD_RE.match(period):
        raise ValueError(f"Bad period {period!r}; expected YYYY-MM")
    return period


def add_months(period: str, n: int) -> str:
    """add_months('2025-02', -3) == '2024-11'"""
    year, month = map(int, check_period(period).split("-"))
    index = year * 12 + (month - 1) + n
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def month_range(start: str, end: str) -> list[str]:
    """All months from start to end, inclusive."""
    months, current = [], check_period(start)
    while current <= check_period(end):
        months.append(current)
        current = add_months(current, 1)
    return months
