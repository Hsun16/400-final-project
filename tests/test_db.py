"""Integration tests against a real Postgres. Skipped unless TEST_DB_URL is set, e.g.

    TEST_DB_URL=postgresql://eia:eia@localhost:5432/eia_test pytest tests/test_db.py

WARNING: drops and recreates the pipeline tables in that database. Never point it at real data.
"""

import os

import pytest

TEST_DB_URL = os.environ.get("TEST_DB_URL")
pytestmark = pytest.mark.skipif(not TEST_DB_URL, reason="TEST_DB_URL not set")


def api_row(state="IL", period="2024-01", price="15.5", sales="3000.5"):
    return {
        "period": period, "stateid": state, "stateDescription": state, "sectorid": "RES",
        "sectorName": "residential", "price": price, "price-units": "cents per kilowatt-hour",
        "sales": sales, "sales-units": "million kilowatt hours",
        "revenue": "465.0775", "revenue-units": "million dollars",
        "customers": "5000000", "customers-units": "number of customers",
    }


@pytest.fixture
def conn():
    from pipeline import db
    with db.connect(TEST_DB_URL) as c:
        with c.cursor() as cur:
            cur.execute("DROP TABLE IF EXISTS raw_retail_sales, clean_retail_sales, pipeline_runs")
        db.ensure_schema(c)
        yield c


def count(conn, table):
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {table}")
        return cur.fetchone()[0]


def test_raw_upsert_updates_instead_of_duplicating(conn):
    from pipeline import db
    db.upsert_raw(conn, [api_row(), api_row(state="US")], "2026-01-01T00:00:00Z", "run1")
    db.upsert_raw(conn, [api_row(price="16.0")], "2026-02-01T00:00:00Z", "run2")  # EIA revision
    assert count(conn, "raw_retail_sales") == 2
    with conn.cursor() as cur:
        cur.execute("SELECT price, run_id, payload->>'price' FROM raw_retail_sales WHERE stateid='IL'")
        assert cur.fetchone() == ("16.0", "run2", "16.0")  # stored as text, payload untouched


def test_duplicate_keys_in_one_batch(conn):
    from pipeline import db
    counts = db.upsert_raw(conn, [api_row(price="1"), api_row(price="2")], "2026-01-01T00:00:00Z", "run1")
    assert counts == {"rows_raw_upserted": 1, "duplicates_in_batch": 1}
    assert count(conn, "raw_retail_sales") == 1


def test_clean_round_trip_keeps_nulls(conn):
    from pipeline import db
    from pipeline.clean import clean_rows
    db.upsert_raw(conn, [api_row(), api_row(state="AK", sales=None), api_row(state="US")],
                  "2026-01-01T00:00:00Z", "run1")
    result = clean_rows(db.fetch_raw(conn, "RES", "2015-01", "2025-12"), "2015-01", "2025-12")
    db.upsert_clean(conn, result.records)
    db.upsert_clean(conn, result.records)  # second run: still 2 rows
    rows = {r["state_id"]: r for r in db.fetch_clean(conn, "RES", "2015-01", "2025-12")}
    assert set(rows) == {"AK", "IL"}
    assert rows["AK"]["sales_kwh"] is None
    assert rows["IL"]["sales_kwh"] == 3000500000
