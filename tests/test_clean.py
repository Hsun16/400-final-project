"""Unit tests for pipeline/clean.py, using small hand-built raw rows."""

from decimal import Decimal

import pytest

from pipeline.clean import UnitError, clean_rows, convert, to_decimal

UNITS = {
    "price_units": "cents per kilowatt-hour",
    "sales_units": "million kilowatt hours",
    "revenue_units": "million dollars",
    "customers_units": "number of customers",
}


def raw(period="2024-01", state="IL", sector="RES", price="15.5", sales="3000.5",
        revenue="465.0775", customers="5000000", retrieved_at="2026-01-01T00:00:00+00:00", **overrides):
    """A raw_retail_sales row as text, like the API returns it."""
    row = {
        "period": period, "stateid": state, "state_description": f"name of {state}", "sectorid": sector,
        "price": price, "sales": sales, "revenue": revenue, "customers": customers,
        "retrieved_at": retrieved_at, **UNITS,
    }
    row.update(overrides)
    return row


def test_converts_text_to_numbers_and_units():
    [rec] = clean_rows([raw()], "2015-01", "2025-12").records
    assert rec["price_cents_per_kwh"] == Decimal("15.5")       # cents/kWh stays cents/kWh
    assert rec["sales_kwh"] == Decimal("3000500000")            # million kWh -> kWh
    assert rec["revenue_usd"] == Decimal("465077500")           # million $ -> $
    assert rec["customers"] == 5_000_000 and isinstance(rec["customers"], int)
    assert set(rec) == {"period", "state_id", "state_name", "sector_id", "price_cents_per_kwh",
                        "sales_kwh", "revenue_usd", "customers", "retrieved_at"}


def test_drops_aggregates_and_other_sectors():
    rows = [raw(state="IL"), raw(state="DC"), raw(state="US"), raw(state="NEW"), raw(state="PACC"),
            raw(state="IL", sector="COM"), raw(state="IL", sector="ALL")]
    result = clean_rows(rows, "2015-01", "2025-12")
    assert sorted(r["state_id"] for r in result.records) == ["DC", "IL"]
    assert result.dropped_aggregates == 3
    assert result.dropped_other_sector == 2


def test_drops_months_outside_scope():
    rows = [raw(period="2014-12"), raw(period="2015-01"), raw(period="2025-12"), raw(period="2026-01")]
    result = clean_rows(rows, "2015-01", "2025-12")
    assert [r["period"] for r in result.records] == ["2015-01", "2025-12"]
    assert result.dropped_out_of_range == 2


def test_no_end_period_keeps_latest_months():
    result = clean_rows([raw(period="2026-09")], "2015-01", None)
    assert len(result.records) == 1


def test_duplicates_keep_most_recent_retrieval():
    old = raw(price="10.0", retrieved_at="2026-01-01T00:00:00+00:00")
    new = raw(price="11.0", retrieved_at="2026-02-01T00:00:00+00:00")
    for rows in ([old, new], [new, old]):  # order must not matter
        result = clean_rows(rows, "2015-01", "2025-12")
        assert len(result.records) == 1
        assert result.records[0]["price_cents_per_kwh"] == Decimal("11.0")
        assert result.duplicates_removed == 1


def test_missing_values_stay_none_not_zero():
    rows = [raw(sales=None, revenue=None, customers=None),              # JSON null
            raw(period="2024-02", price="NA", sales="", revenue="--")]  # text markers
    a, b = clean_rows(rows, "2015-01", "2025-12").records
    assert a["sales_kwh"] is None and a["revenue_usd"] is None and a["customers"] is None
    assert a["price_cents_per_kwh"] == Decimal("15.5")
    assert b["price_cents_per_kwh"] is None and b["sales_kwh"] is None and b["revenue_usd"] is None


def test_zero_is_kept_as_zero():
    [rec] = clean_rows([raw(sales="0")], "2015-01", "2025-12").records
    assert rec["sales_kwh"] == 0


def test_unexpected_unit_fails_loudly():
    with pytest.raises(UnitError):
        clean_rows([raw(sales_units="thousand megawatt hours")], "2015-01", "2025-12")


def test_unit_only_checked_when_value_present():
    assert convert(None, None, "sales") is None


def test_garbage_number_raises():
    with pytest.raises(ValueError):
        to_decimal("12,5x")


def test_bad_period_raises():
    with pytest.raises(ValueError):
        clean_rows([raw(period="2024-13")], "2015-01", "2025-12")
