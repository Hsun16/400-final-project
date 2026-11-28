"""Data-quality checks on the clean table.

errors   -> the run fails (bad data must not pass silently)
warnings -> logged in pipeline_runs, the run still succeeds

NULL metric values are warnings, not errors: EIA sometimes never publishes a value
(e.g. Alaska 2016 sales/revenue/customers) and we keep those as NULL by design.
Pure Python with no database access, so it is easy to unit test.
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal

from pipeline.config import EXPECTED_UNITS, STATES_AND_DC
from pipeline.periods import month_range

PRICE_MIN = Decimal("1")    # cents/kWh. Observed 2015-2025 range is ~7.9 (LA) to ~45.6 (HI).
PRICE_MAX = Decimal("100")
RATIO_TOLERANCE = Decimal("0.01")  # price vs revenue/sales may differ by EIA rounding, ~0.06% observed
METRIC_COLUMNS = ("price_cents_per_kwh", "sales_kwh", "revenue_usd", "customers")
MAX_EXAMPLES = 10  # keep log rows short


class ValidationError(Exception):
    def __init__(self, report: dict):
        super().__init__("; ".join(report["errors"]))
        self.report = report


def _label(r: dict) -> str:
    return f"{r['state_id']} {r['period']}"


def find_missing_months(records: list[dict], start: str, end: str, states=STATES_AND_DC) -> list[tuple[str, str]]:
    have = {(r["state_id"], r["period"]) for r in records}
    return [(s, p) for s in sorted(states) for p in month_range(start, end) if (s, p) not in have]


def find_duplicates(records: list[dict]) -> list[tuple]:
    counts = Counter((r["period"], r["state_id"], r["sector_id"]) for r in records)
    return [key for key, n in counts.items() if n > 1]


def price_out_of_range(records: list[dict]) -> list[dict]:
    return [
        r for r in records
        if r["price_cents_per_kwh"] is not None and not PRICE_MIN <= r["price_cents_per_kwh"] <= PRICE_MAX
    ]


def negative_values(records: list[dict]) -> list[dict]:
    return [r for r in records if any(r[c] is not None and r[c] < 0 for c in METRIC_COLUMNS)]


def price_revenue_mismatch(records: list[dict], tolerance: Decimal = RATIO_TOLERANCE) -> list[dict]:
    """Rows where price differs from revenue / sales by more than `tolerance` (relative).

    In clean units: revenue_usd / sales_kwh is $/kWh, x100 gives cents/kWh.
    """
    bad = []
    for r in records:
        price, revenue, sales = r["price_cents_per_kwh"], r["revenue_usd"], r["sales_kwh"]
        if None in (price, revenue, sales) or sales == 0 or price == 0:
            continue
        implied = Decimal(revenue) / Decimal(sales) * 100
        if abs(implied - price) / price > tolerance:
            bad.append({**r, "implied_price": implied})
    return bad


def null_cells(records: list[dict]) -> dict[str, list[str]]:
    return {c: [_label(r) for r in records if r[c] is None] for c in METRIC_COLUMNS}


def check_units(units_seen: dict[str, set]) -> list[str]:
    """units_seen: metric -> set of unit strings found in the raw table."""
    problems = []
    for metric, expected in EXPECTED_UNITS.items():
        unexpected = units_seen.get(metric, set()) - {expected}
        if unexpected:
            problems.append(f"{metric}: unexpected units {sorted(unexpected)} (expected {expected!r})")
    return problems


def _examples(items) -> str:
    items = list(items)
    more = f" ... (+{len(items) - MAX_EXAMPLES} more)" if len(items) > MAX_EXAMPLES else ""
    return ", ".join(items[:MAX_EXAMPLES]) + more


def validate_records(records: list[dict], start: str, end: str, units_seen: dict[str, set] | None = None) -> dict:
    """Run every check and return a JSON-serialisable report."""
    errors, warnings = [], []
    expected_rows = len(STATES_AND_DC) * len(month_range(start, end))

    if len(records) != expected_rows:
        errors.append(f"row count {len(records)} != expected {expected_rows} (51 x {len(month_range(start, end))} months)")

    missing = find_missing_months(records, start, end)
    if missing:
        errors.append(f"{len(missing)} missing (state, month): " + _examples(f"{s} {p}" for s, p in missing))

    extra_states = sorted({r["state_id"] for r in records} - STATES_AND_DC)
    if extra_states:
        errors.append(f"non-state ids in clean table: {extra_states}")

    dups = find_duplicates(records)
    if dups:
        errors.append(f"{len(dups)} duplicate keys: " + _examples(f"{k[1]} {k[0]} {k[2]}" for k in dups))

    bad_price = price_out_of_range(records)
    if bad_price:
        errors.append(
            f"{len(bad_price)} prices outside {PRICE_MIN}-{PRICE_MAX} cents/kWh: "
            + _examples(f"{_label(r)}={r['price_cents_per_kwh']}" for r in bad_price)
        )

    negatives = negative_values(records)
    if negatives:
        errors.append(f"{len(negatives)} rows with negative values: " + _examples(_label(r) for r in negatives))

    mismatch = price_revenue_mismatch(records)
    if mismatch:
        errors.append(
            f"{len(mismatch)} rows where price differs from revenue/sales by >{RATIO_TOLERANCE:.0%}: "
            + _examples(f"{_label(r)} price={r['price_cents_per_kwh']} implied={r['implied_price']:.3f}" for r in mismatch)
        )

    if units_seen is not None:
        errors.extend(check_units(units_seen))

    nulls = null_cells(records)
    for column, labels in nulls.items():
        if labels:
            warnings.append(f"{len(labels)} NULL {column} (kept as NULL): " + _examples(labels))

    return {
        "start_period": start,
        "end_period": end,
        "rows_clean_total": len(records),
        "expected_rows": expected_rows,
        "missing_months": len(missing),
        "null_cells": sum(len(v) for v in nulls.values()),
        "errors": errors,
        "warnings": warnings,
        "passed": not errors,
    }
