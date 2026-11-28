"""Unit tests for pipeline/validate.py with deliberately broken clean tables."""

from decimal import Decimal

from pipeline.config import STATES_AND_DC
from pipeline.periods import month_range
from pipeline.validate import find_duplicates, find_missing_months, validate_records

START, END = "2024-01", "2024-03"  # 3 months keeps the fixtures small: 51 x 3 = 153 rows


def rec(state, period, price="15", sales_kwh="1000000", revenue_usd="150000", customers=100):
    return {
        "period": period, "state_id": state, "state_name": state, "sector_id": "RES",
        "price_cents_per_kwh": None if price is None else Decimal(price),
        "sales_kwh": None if sales_kwh is None else Decimal(sales_kwh),
        "revenue_usd": None if revenue_usd is None else Decimal(revenue_usd),
        "customers": customers, "retrieved_at": "2026-01-01",
    }


def full_table():
    return [rec(s, p) for s in sorted(STATES_AND_DC) for p in month_range(START, END)]


def test_complete_table_passes():
    report = validate_records(full_table(), START, END)
    assert report["passed"], report["errors"]
    assert report["rows_clean_total"] == report["expected_rows"] == 153


def test_missing_months_are_listed():
    rows = [r for r in full_table() if not (r["state_id"] == "AK" and r["period"] in ("2024-02", "2024-03"))]
    assert find_missing_months(rows, START, END) == [("AK", "2024-02"), ("AK", "2024-03")]
    report = validate_records(rows, START, END)
    assert not report["passed"]
    assert report["missing_months"] == 2
    assert any("AK 2024-02" in e for e in report["errors"])


def test_missing_whole_state():
    rows = [r for r in full_table() if r["state_id"] != "WY"]
    assert len(find_missing_months(rows, START, END)) == 3


def test_duplicates_are_detected():
    rows = full_table() + [rec("IL", "2024-01")]
    assert find_duplicates(rows) == [("2024-01", "IL", "RES")]
    assert not validate_records(rows, START, END)["passed"]


def test_aggregate_row_is_an_error():
    rows = full_table() + [rec("US", "2024-01")]
    assert any("non-state" in e for e in validate_records(rows, START, END)["errors"])


def test_price_out_of_range():
    rows = full_table()
    rows[0] = rec(rows[0]["state_id"], rows[0]["period"], price="1550", revenue_usd="15500000")  # x100 unit bug
    assert any("outside" in e for e in validate_records(rows, START, END)["errors"])


def test_price_must_match_revenue_over_sales():
    rows = full_table()
    rows[5] = rec(rows[5]["state_id"], rows[5]["period"], revenue_usd="300000")  # implies 30 c/kWh, price says 15
    errors = validate_records(rows, START, END)["errors"]
    assert any("revenue/sales" in e for e in errors)


def test_small_rounding_difference_is_fine():
    rows = full_table()
    rows[5] = rec(rows[5]["state_id"], rows[5]["period"], price="15.01")  # 0.07% off, like real EIA rounding
    assert validate_records(rows, START, END)["passed"]


def test_nulls_are_warnings_not_errors():
    rows = full_table()
    rows[0] = rec(rows[0]["state_id"], rows[0]["period"], sales_kwh=None, revenue_usd=None, customers=None)
    report = validate_records(rows, START, END)
    assert report["passed"]
    assert report["null_cells"] == 3
    assert len(report["warnings"]) == 3


def test_negative_value_is_an_error():
    rows = full_table()
    rows[0] = rec(rows[0]["state_id"], rows[0]["period"], customers=-1)
    assert not validate_records(rows, START, END)["passed"]


def test_unexpected_units_fail():
    units = {"price": {"cents per kilowatt-hour"}, "sales": {"thousand megawatt hours"},
             "revenue": {"million dollars"}, "customers": {"number of customers"}}
    report = validate_records(full_table(), START, END, units)
    assert any("sales: unexpected units" in e for e in report["errors"])
