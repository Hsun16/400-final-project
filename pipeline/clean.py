"""Turn raw API rows (all text) into rows of the agreed clean table.

Steps, in order:
  1. keep only the requested sector (RES)
  2. keep only the 50 states + DC (drop US total and census-division aggregates)
  3. keep only months inside [start, end]
  4. de-duplicate on (period, state_id, sector_id), keeping the most recently retrieved row
  5. convert text -> numbers and API units -> unified units, using each row's *-units field

Missing values stay None (NULL in Postgres). Nothing is ever filled with 0.
Pure Python with no database access, so it is easy to unit test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from pipeline.config import EXPECTED_UNITS, STATES_AND_DC, UNIT_FACTORS
from pipeline.periods import check_period

# Strings EIA (and spreadsheets in general) use for "no value". Treated as NULL.
NULL_MARKERS = {"", "NA", "N/A", "(NA)", "--", "-", "W", "*", "NM"}


class UnitError(ValueError):
    """The API reported a unit we don't expect. Fail loudly instead of mis-converting."""


def to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in NULL_MARKERS:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError(f"Cannot parse number from {value!r}") from None


def convert(value, units: str | None, metric: str) -> Decimal | None:
    """Parse one metric and convert it to the clean unit (see config.UNIT_FACTORS)."""
    number = to_decimal(value)
    if number is None:
        return None
    if units != EXPECTED_UNITS[metric]:
        raise UnitError(f"{metric}: expected units {EXPECTED_UNITS[metric]!r}, got {units!r}")
    # normalize() drops trailing zeros, so 4310.46343 million kWh is stored as 4310463430, not 4310463430.00000
    return (number * UNIT_FACTORS[units]).normalize()


@dataclass
class CleanResult:
    records: list[dict] = field(default_factory=list)
    dropped_other_sector: int = 0
    dropped_aggregates: int = 0      # US total, census divisions, ...
    dropped_out_of_range: int = 0
    duplicates_removed: int = 0

    def summary(self) -> dict:
        return {
            "rows_clean": len(self.records),
            "dropped_other_sector": self.dropped_other_sector,
            "dropped_aggregates": self.dropped_aggregates,
            "dropped_out_of_range": self.dropped_out_of_range,
            "duplicates_removed": self.duplicates_removed,
        }


def to_clean_record(raw: dict) -> dict:
    customers = convert(raw["customers"], raw["customers_units"], "customers")
    return {
        "period": check_period(raw["period"]),
        "state_id": raw["stateid"],
        "state_name": raw["state_description"],
        "sector_id": raw["sectorid"],
        "price_cents_per_kwh": convert(raw["price"], raw["price_units"], "price"),
        "sales_kwh": convert(raw["sales"], raw["sales_units"], "sales"),
        "revenue_usd": convert(raw["revenue"], raw["revenue_units"], "revenue"),
        "customers": None if customers is None else int(customers),
        "retrieved_at": raw["retrieved_at"],
    }


def clean_rows(raw_rows: list[dict], start: str, end: str | None, sector_id: str = "RES") -> CleanResult:
    """raw_rows use raw_retail_sales column names (stateid, price_units, ...)."""
    result = CleanResult()
    latest: dict[tuple, dict] = {}
    for row in raw_rows:
        if row["sectorid"] != sector_id:
            result.dropped_other_sector += 1
            continue
        if row["stateid"] not in STATES_AND_DC:
            result.dropped_aggregates += 1
            continue
        period = check_period(row["period"])
        if period < start or (end is not None and period > end):
            result.dropped_out_of_range += 1
            continue
        key = (period, row["stateid"], row["sectorid"])
        if key in latest:
            result.duplicates_removed += 1
            if row["retrieved_at"] < latest[key]["retrieved_at"]:
                continue  # keep the newer copy already stored
        latest[key] = row
    result.records = [to_clean_record(latest[k]) for k in sorted(latest)]
    return result
