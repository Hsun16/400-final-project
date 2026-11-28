"""Pull natural gas prices from the EIA v2 API into SQLite.

Two tables, same shape (one row per series per period):
  natural_gas_prices          monthly, natural-gas/pri/sum, 2006-01 onward
  natural_gas_futures_weekly  weekly,  natural-gas/pri/fut, 2006-01-01 onward

Equivalent raw requests (one page each):
    https://api.eia.gov/v2/natural-gas/pri/sum/data/?api_key=YOUR_KEY&frequency=monthly
        &data[0]=value&start=2006-01&sort[0][column]=period&sort[0][direction]=asc
        &sort[1][column]=series&sort[1][direction]=asc&offset=0&length=5000
    https://api.eia.gov/v2/natural-gas/pri/fut/data/?api_key=YOUR_KEY&frequency=weekly
        &data[0]=value&start=2006-01-01&sort[0][column]=period&sort[0][direction]=asc
        &sort[1][column]=series&sort[1][direction]=asc&offset=0&length=5000

No `end` param, so each run pulls through the latest period EIA has published.

Usage:
    python src/fetch_natural_gas.py
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from eia_client import DB_PATH, ROOT, fetch_all, to_num

DATASETS = [
    # (table, route, params)
    ("natural_gas_prices", "natural-gas/pri/sum",
     {"frequency": "monthly", "data[0]": "value", "start": "2006-01"}),
    ("natural_gas_futures_weekly", "natural-gas/pri/fut",
     {"frequency": "weekly", "data[0]": "value", "start": "2006-01-01"}),
]
SORT = ["period", "series"]

# natural_gas_prices:
#   duoarea  S + state code (SIL = Illinois), or NUS / NUS-Z00 for the U.S.
#   process  PRS residential, PCS commercial, PIN industrial, PEU electric power,
#            PG1 citygate: these are by state, in $/MCF.
#            FWA wellhead and PM0/PML/PRP/PEX/PNG/PNP imports/exports are U.S. only.
#            VFA/VFC/VRX are percentages of deliveries covered by the price, not prices.
# natural_gas_futures_weekly:
#   period   week-ending date (Friday), YYYY-MM-DD
#   series   RNGWHHD Henry Hub spot (continues to today);
#            RNGC1-RNGC4 NYMEX futures contracts 1-4 (EIA stopped these after 2024-04-05).
#   units    $/MMBTU
SCHEMA = """
CREATE TABLE IF NOT EXISTS {table} (
    period             TEXT NOT NULL,
    series             TEXT NOT NULL,  -- EIA series id, e.g. N3010IL3, RNGWHHD
    duoarea            TEXT NOT NULL,
    area_name          TEXT,
    process            TEXT NOT NULL,
    process_name       TEXT,
    series_description TEXT,
    value              REAL,
    units              TEXT,
    loaded_at          TEXT NOT NULL,  -- UTC timestamp of the pull
    PRIMARY KEY (period, series)
);
"""

UPSERT = """
INSERT INTO {table}
    (period, series, duoarea, area_name, process, process_name,
     series_description, value, units, loaded_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (period, series) DO UPDATE SET
    duoarea            = excluded.duoarea,
    area_name          = excluded.area_name,
    process            = excluded.process,
    process_name       = excluded.process_name,
    series_description = excluded.series_description,
    value              = excluded.value,
    units              = excluded.units,
    loaded_at          = excluded.loaded_at;
"""


def save(table: str, rows: list[dict], db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    loaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    records = [
        (
            r["period"], r["series"], r["duoarea"], r["area-name"], r["process"],
            r["process-name"], r["series-description"], to_num(r["value"]), r["units"],
            loaded_at,
        )
        for r in rows
    ]
    with sqlite3.connect(db_path) as conn:
        conn.execute(SCHEMA.format(table=table))
        conn.executemany(UPSERT.format(table=table), records)


def main() -> None:
    for table, route, params in DATASETS:
        save(table, fetch_all(route, params, SORT))
        with sqlite3.connect(DB_PATH) as conn:
            n, lo, hi = conn.execute(f"SELECT COUNT(*), MIN(period), MAX(period) FROM {table}").fetchone()
        print(f"Saved to {DB_PATH.relative_to(ROOT)}: {table} {n} rows, {lo} to {hi}")


if __name__ == "__main__":
    main()
