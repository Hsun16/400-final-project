"""Pull monthly electricity retail sales by state from the EIA v2 API into SQLite.

Equivalent raw request (one page):
    https://api.eia.gov/v2/electricity/retail-sales/data/?api_key=YOUR_KEY
        &frequency=monthly&data[0]=customers&data[1]=price&data[2]=revenue&data[3]=sales
        &start=2006-01&sort[0][column]=period&sort[0][direction]=asc
        &sort[1][column]=stateid&sort[1][direction]=asc
        &sort[2][column]=sectorid&sort[2][direction]=asc
        &offset=0&length=5000

The API returns at most 5000 rows per JSON response (with or without `length`),
so we page with `offset` until we've read `response.total` rows.

Usage:
    python src/fetch_retail_sales.py
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from eia_client import DB_PATH, ROOT, fetch_all, to_num

ROUTE = "electricity/retail-sales"
PARAMS = {
    "frequency": "monthly",
    "data[0]": "customers",
    "data[1]": "price",
    "data[2]": "revenue",
    "data[3]": "sales",
    "start": "2006-01",
}
SORT = ["period", "stateid", "sectorid"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS electricity_retail_sales (
    period            TEXT NOT NULL,  -- YYYY-MM
    stateid           TEXT NOT NULL,  -- state, DC, census division (e.g. NEW, PACC), or US
    state_description TEXT,
    sectorid          TEXT NOT NULL,  -- ALL, RES, COM, IND, TRA, OTH
    sector_name       TEXT,
    customers         INTEGER,        -- number of customers
    price             REAL,           -- cents per kWh
    revenue           REAL,           -- million dollars
    sales             REAL,           -- million kWh
    loaded_at         TEXT NOT NULL,  -- UTC timestamp of the pull
    PRIMARY KEY (period, stateid, sectorid)
);
"""

UPSERT = """
INSERT INTO electricity_retail_sales
    (period, stateid, state_description, sectorid, sector_name,
     customers, price, revenue, sales, loaded_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (period, stateid, sectorid) DO UPDATE SET
    state_description = excluded.state_description,
    sector_name       = excluded.sector_name,
    customers         = excluded.customers,
    price             = excluded.price,
    revenue           = excluded.revenue,
    sales             = excluded.sales,
    loaded_at         = excluded.loaded_at;
"""


def save(rows: list[dict], db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    loaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    records = [
        (
            r["period"], r["stateid"], r["stateDescription"], r["sectorid"], r["sectorName"],
            to_num(r["customers"], int), to_num(r["price"]),
            to_num(r["revenue"]), to_num(r["sales"]), loaded_at,
        )
        for r in rows
    ]
    with sqlite3.connect(db_path) as conn:
        conn.execute(SCHEMA)
        conn.executemany(UPSERT, records)


def main() -> None:
    save(fetch_all(ROUTE, PARAMS, SORT))
    with sqlite3.connect(DB_PATH) as conn:
        n, lo, hi = conn.execute(
            "SELECT COUNT(*), MIN(period), MAX(period) FROM electricity_retail_sales"
        ).fetchone()
    print(f"Saved to {DB_PATH.relative_to(ROOT)}: electricity_retail_sales {n} rows, {lo} to {hi}")


if __name__ == "__main__":
    main()
