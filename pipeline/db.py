"""PostgreSQL access: schema setup and idempotent upserts.

Every write is INSERT ... ON CONFLICT (primary key) DO UPDATE, so re-pulling a month
overwrites the old values (EIA revises recent months) instead of adding duplicate rows.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import psycopg2
import psycopg2.extras

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "sql" / "schema.sql"
METRICS = ("price", "sales", "revenue", "customers")


@contextmanager
def connect(db_url: str):
    """Open a connection; commit on success, roll back on error, always close."""
    conn = psycopg2.connect(db_url)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(SCHEMA_PATH.read_text())


def latest_raw_period(conn, sector_id: str) -> str | None:
    with conn.cursor() as cur:
        cur.execute("SELECT max(period) FROM raw_retail_sales WHERE sectorid = %s", (sector_id,))
        return cur.fetchone()[0]


# ---------- raw layer ----------

RAW_UPSERT = """
INSERT INTO raw_retail_sales (
    period, stateid, state_description, sectorid, sector_name,
    price, price_units, sales, sales_units, revenue, revenue_units,
    customers, customers_units, payload, retrieved_at, run_id
) VALUES %s
ON CONFLICT (period, stateid, sectorid) DO UPDATE SET
    state_description = EXCLUDED.state_description,
    sector_name       = EXCLUDED.sector_name,
    price             = EXCLUDED.price,
    price_units       = EXCLUDED.price_units,
    sales             = EXCLUDED.sales,
    sales_units       = EXCLUDED.sales_units,
    revenue           = EXCLUDED.revenue,
    revenue_units     = EXCLUDED.revenue_units,
    customers         = EXCLUDED.customers,
    customers_units   = EXCLUDED.customers_units,
    payload           = EXCLUDED.payload,
    retrieved_at      = EXCLUDED.retrieved_at,
    run_id            = EXCLUDED.run_id
"""


def _text(value):
    # Keep the API's value as text; JSON null stays NULL.
    return None if value is None else str(value)


def upsert_raw(conn, api_rows: list[dict], retrieved_at: str, run_id: str) -> dict:
    """Write API records to raw_retail_sales. Returns row counts.

    Postgres refuses to update the same key twice in one statement, so duplicate keys
    inside one batch are collapsed first (the later record wins) and counted.
    """
    by_key = {}
    for r in api_rows:
        by_key[(r["period"], r["stateid"], r["sectorid"])] = r
    values = [
        (
            r["period"], r["stateid"], r.get("stateDescription"), r["sectorid"], r.get("sectorName"),
            *[x for m in METRICS for x in (_text(r.get(m)), r.get(f"{m}-units"))],
            json.dumps(r), retrieved_at, run_id,
        )
        for r in by_key.values()
    ]
    with conn.cursor() as cur:
        psycopg2.extras.execute_values(cur, RAW_UPSERT, values, page_size=1000)
    return {"rows_raw_upserted": len(values), "duplicates_in_batch": len(api_rows) - len(values)}


def fetch_raw(conn, sector_id: str, start: str, end: str | None) -> list[dict]:
    sql = """
        SELECT period, stateid, state_description, sectorid,
               price, price_units, sales, sales_units, revenue, revenue_units,
               customers, customers_units, retrieved_at
        FROM raw_retail_sales
        WHERE sectorid = %s AND period >= %s AND (%s::text IS NULL OR period <= %s)
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, (sector_id, start, end, end))
        return [dict(r) for r in cur.fetchall()]


# ---------- clean layer ----------

CLEAN_COLUMNS = (
    "period", "state_id", "state_name", "sector_id",
    "price_cents_per_kwh", "sales_kwh", "revenue_usd", "customers", "retrieved_at",
)
CLEAN_UPSERT = f"""
INSERT INTO clean_retail_sales ({", ".join(CLEAN_COLUMNS)}) VALUES %s
ON CONFLICT (period, state_id, sector_id) DO UPDATE SET
    state_name          = EXCLUDED.state_name,
    price_cents_per_kwh = EXCLUDED.price_cents_per_kwh,
    sales_kwh           = EXCLUDED.sales_kwh,
    revenue_usd         = EXCLUDED.revenue_usd,
    customers           = EXCLUDED.customers,
    retrieved_at        = EXCLUDED.retrieved_at
"""


def upsert_clean(conn, records: list[dict]) -> int:
    values = [tuple(r[c] for c in CLEAN_COLUMNS) for r in records]
    with conn.cursor() as cur:
        psycopg2.extras.execute_values(cur, CLEAN_UPSERT, values, page_size=1000)
    return len(values)


def fetch_clean(conn, sector_id: str, start: str, end: str | None) -> list[dict]:
    sql = f"""
        SELECT {", ".join(CLEAN_COLUMNS)} FROM clean_retail_sales
        WHERE sector_id = %s AND period >= %s AND (%s::text IS NULL OR period <= %s)
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, (sector_id, start, end, end))
        return [dict(r) for r in cur.fetchall()]


def raw_units_in_scope(conn, sector_id: str, start: str, end: str | None) -> dict[str, set]:
    """Distinct non-null unit strings per metric, for the unit check in validate."""
    units = {}
    with conn.cursor() as cur:
        for m in METRICS:
            cur.execute(
                f"SELECT DISTINCT {m}_units FROM raw_retail_sales "
                "WHERE sectorid = %s AND period >= %s AND (%s::text IS NULL OR period <= %s) "
                f"AND {m}_units IS NOT NULL",
                (sector_id, start, end, end),
            )
            units[m] = {row[0] for row in cur.fetchall()}
    return units


# ---------- run log ----------

RUN_UPSERT = """
INSERT INTO pipeline_runs (
    run_id, dag_id, status, failed_task, started_at, finished_at, duration_seconds,
    start_period, end_period, rows_extracted, rows_raw_upserted, rows_clean_upserted,
    rows_clean_total, missing_months, null_cells, task_seconds, errors, warnings
) VALUES (
    %(run_id)s, %(dag_id)s, %(status)s, %(failed_task)s, %(started_at)s, %(finished_at)s,
    %(duration_seconds)s, %(start_period)s, %(end_period)s, %(rows_extracted)s,
    %(rows_raw_upserted)s, %(rows_clean_upserted)s, %(rows_clean_total)s,
    %(missing_months)s, %(null_cells)s, %(task_seconds)s, %(errors)s, %(warnings)s
)
ON CONFLICT (run_id) DO UPDATE SET
    status = EXCLUDED.status, failed_task = EXCLUDED.failed_task,
    finished_at = EXCLUDED.finished_at, duration_seconds = EXCLUDED.duration_seconds,
    start_period = EXCLUDED.start_period, end_period = EXCLUDED.end_period,
    rows_extracted = EXCLUDED.rows_extracted, rows_raw_upserted = EXCLUDED.rows_raw_upserted,
    rows_clean_upserted = EXCLUDED.rows_clean_upserted, rows_clean_total = EXCLUDED.rows_clean_total,
    missing_months = EXCLUDED.missing_months, null_cells = EXCLUDED.null_cells,
    task_seconds = EXCLUDED.task_seconds, errors = EXCLUDED.errors, warnings = EXCLUDED.warnings,
    logged_at = now()
"""


def upsert_run(conn, run: dict) -> None:
    row = dict(run)
    for key in ("task_seconds", "errors", "warnings"):
        row[key] = json.dumps(row.get(key))
    with conn.cursor() as cur:
        cur.execute(RUN_UPSERT, row)
