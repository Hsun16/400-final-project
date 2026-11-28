# What will heating and electricity cost this winter?

A data pipeline on the [EIA Open Data API](https://www.eia.gov/opendata/) for analyzing residential electricity prices by state.

**Scope of the analysis table:** route `electricity/retail-sales`, residential sector (`RES`), 50 states + DC, monthly, 2015-01 to 2025-12, giving 51 × 132 = **6,732 rows**.

```
extract ──> load_raw ──> clean ──> validate ──> log_metrics
EIA API     raw_retail_sales  clean_retail_sales  quality checks  pipeline_runs
```

Everything runs in Docker: Airflow 3.3.2 (Python 3.12) and PostgreSQL 16.4, with exact versions pinned.

## Quick start: from a fresh clone to a finished run

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine with Compose v2), git, and a free EIA API key.

1. **Get an API key.** Register at https://www.eia.gov/opendata/register.php. EIA emails you a key, about 40 characters long, within a few minutes. Every teammate uses their own key.

2. **Clone the repo and create your `.env`.**
   ```bash
   git clone https://github.com/Hsun16/400-final-project.git
   cd 400-final-project
   cp .env.example .env
   mkdir -p data/raw
   ```
   Open `.env` and replace `your-eia-api-key` with your key. `.env` is gitignored, so it is never committed.
   On Linux, also set `AIRFLOW_UID` to the output of `id -u`.

3. **Start Airflow and Postgres with one command.**
   ```bash
   docker compose up -d
   ```
   The first start downloads the images, which takes a few minutes. Airflow is ready when http://localhost:8080 opens. There is no login in this local setup.

4. **Run the pipeline.** The DAG `eia_retail_sales` is switched on automatically, and Airflow usually starts a first run within a minute. To run it yourself, click **Trigger** on the DAG in the UI, or run:
   ```bash
   docker compose exec airflow airflow dags trigger eia_retail_sales
   ```
   The first run backfills 2015-01 to 2025-12 (about 8k API rows, under a minute). Every task should turn green.

5. **Check the result.**
   ```bash
   docker compose exec postgres psql -U eia -d eia -c "SELECT count(*) FROM clean_retail_sales;"   # 6732
   docker compose exec postgres psql -U eia -d eia -c "SELECT run_id, status, duration_seconds, rows_extracted, rows_clean_total, missing_months FROM pipeline_runs ORDER BY logged_at DESC LIMIT 5;"
   ```
   You can also connect from your laptop (pandas, DBeaver, psql) at `postgresql://eia:eia@localhost:5432/eia`.

To stop everything: `docker compose down`. Data is kept in a Docker volume. To wipe the database and start over: `docker compose down -v`.

## How the pipeline works

| Task | What it does | Code |
|---|---|---|
| `extract` | Calls the API for `RES` from *start* to `END_PERIOD`, paging 5,000 rows at a time until `response.total` rows are read, and fails if the pull is short. HTTP 429/5xx errors are retried with backoff. The untouched response is saved to `data/raw/`. | `pipeline/extract.py` |
| `load_raw` | Upserts the records into `raw_retail_sales` exactly as received: numbers stay text, unit fields are kept, and the full record is stored as JSON. | `pipeline/db.py` |
| `clean` | Keeps the 50 states + DC (drops `US` and census divisions), de-duplicates, converts text to numbers, and converts units using each row's `*-units` field. Missing values stay `NULL` and are never set to 0. Upserts into `clean_retail_sales`. | `pipeline/clean.py` |
| `validate` | Fails the run on: wrong row count, missing (state, month) pairs, duplicates, non-state ids, a price outside 1–100 ¢/kWh, negative values, a price differing from revenue ÷ sales by more than 1%, or unexpected units. NULLs are logged as warnings. | `pipeline/validate.py` |
| `log_metrics` | Always runs. Writes one row to `pipeline_runs` with status, duration, row counts, per-task seconds, errors and warnings, then marks the DAG run failed if any earlier task failed. | `pipeline/tasks.py` |

- **Schedule:** 06:00 UTC on the 28th of each month. EIA's Electric Power Monthly usually comes out in the last week of the month.
- **Incremental pulls:** EIA v2 has no "last updated" field, so each run requests from *(latest month already stored − `LOOKBACK_MONTHS`)*, which is 3 months by default. Re-pulled months overwrite the old values via `INSERT ... ON CONFLICT DO UPDATE`, which picks up EIA's revisions without creating duplicates. An empty database means a full backfill from `START_PERIOD`.
- **Failure handling:** `extract`, `load_raw` and `clean` retry 3 times with exponential backoff. `validate` does not retry, because bad data won't fix itself. `max_active_runs=1` prevents two runs from writing at once.
- **Settings:** see `.env.example`. Set `END_PERIOD=` (empty) to keep following new months after 2025-12.

## Database schema

Full DDL: [`sql/schema.sql`](sql/schema.sql). The pipeline creates the tables automatically.

### `raw_retail_sales`: as received from the API

Primary key `(period, stateid, sectorid)`. Includes the aggregate rows (`US`, census divisions). The columns `price`, `sales`, `revenue` and `customers` are **text**, each paired with its `*_units` column. `payload` (JSONB) holds the full API record, and `retrieved_at` records when that version was pulled.

### `clean_retail_sales`: the analysis table

One row = one state (or DC) × one month × residential sector. Primary key `(period, state_id, sector_id)`.

| Column | Type | Unit / note |
|---|---|---|
| `period` | TEXT | `YYYY-MM` |
| `state_id` | CHAR(2) | 50 states + `DC` |
| `state_name` | TEXT | e.g. `Illinois` |
| `sector_id` | TEXT | `RES` |
| `price_cents_per_kwh` | NUMERIC | cents per kWh (API unit: `cents per kilowatt-hour`) |
| `sales_kwh` | NUMERIC | kWh (API `million kilowatt hours` × 1,000,000) |
| `revenue_usd` | NUMERIC | US dollars (API `million dollars` × 1,000,000) |
| `customers` | BIGINT | number of customers |
| `retrieved_at` | TIMESTAMPTZ | when the source row was pulled |

Known data gap: EIA has no Alaska residential sales, revenue or customers for 2016-01 to 2016-12, and no price for 2016-08 and 2016-09. These are `NULL` (38 cells) and appear as warnings in `pipeline_runs`.

### `pipeline_runs`: one row per run

`run_id`, `status` (`success` / `failed`), `failed_task`, `started_at`, `finished_at`, `duration_seconds`, `start_period`, `end_period`, `rows_extracted`, `rows_raw_upserted`, `rows_clean_upserted`, `rows_clean_total`, `missing_months`, `null_cells`, `task_seconds` (JSON), `errors` (JSON), `warnings` (JSON).

## Tests

The unit tests need no Docker, database or API key. They use hand-built rows with deliberate duplicates, gaps, NULLs, unit changes and pagination failures.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest                      # unit tests; tests/test_db.py is skipped
```

Optional database tests (`tests/test_db.py`) **drop and recreate** the pipeline tables in a scratch database:

```bash
docker compose exec postgres psql -U eia -d airflow -c "CREATE DATABASE eia_test;"
TEST_DB_URL=postgresql://eia:eia@localhost:5432/eia_test pytest
```

To run the pipeline once without Airflow, for debugging, with your key exported and Postgres running:

```bash
EIA_API_KEY=... DATA_DB_URL=postgresql://eia:eia@localhost:5432/eia python -m pipeline.run
```

## Repository layout

```
dags/eia_retail_sales.py     Airflow DAG (wiring only)
pipeline/                    extract, db, clean, validate, tasks, run (all logic)
sql/schema.sql               table definitions
tests/                       pytest unit tests (+ optional DB tests)
docker-compose.yml           Airflow + Postgres
docker/postgres-init/        creates the `eia` database on first start
.env.example                 settings template: copy to .env
requirements.txt             pinned versions for local tests
src/                         earlier SQLite exploration scripts (see below)
```

## Troubleshooting

- **`required variable EIA_API_KEY is missing`**: you haven't created `.env`. See step 2.
- **`API_KEY_INVALID`** in the extract log: the key in `.env` is wrong or still the placeholder. Fix it, then run `docker compose up -d` again so the container picks it up.
- **Port 5432 or 8080 already in use**: change `POSTGRES_HOST_PORT` in `.env`. For 8080, edit the `ports` line in `docker-compose.yml`.
- **Task logs**: open the task in the Airflow UI, or run `docker compose logs airflow`.

---

## Earlier exploration scripts (SQLite, kept for reference)

These scripts came before the Airflow pipeline. They are not part of it and are not needed to run it. They pull **all** sectors and regions from 2006 onward, plus natural gas prices, into a local SQLite file `data/eia.db`.

### Database schema

All data goes into one SQLite file, `data/eia.db`. The file isn't committed. Each person builds their own copy by running the fetch scripts:

```bash
python src/fetch_retail_sales.py   # electricity_retail_sales
python src/fetch_natural_gas.py    # natural_gas_prices, natural_gas_futures_weekly
```

Each script upserts on the table's primary key, so you can rerun it to pick up new months without creating duplicates. `loaded_at` records when each row was last written.

| Table | EIA route | Frequency | Grain (primary key) | Starts |
|---|---|---|---|---|
| `electricity_retail_sales` | `electricity/retail-sales` | monthly | `(period, stateid, sectorid)` | 2006-01 |
| `natural_gas_prices` | `natural-gas/pri/sum` | monthly | `(period, series)` | 2006-01 |
| `natural_gas_futures_weekly` | `natural-gas/pri/fut` | weekly | `(period, series)` | 2006-01-06 |

#### `electricity_retail_sales`

One row per state, sector and month.

| Column | Type | Description |
|---|---|---|
| `period` | TEXT | Month, `YYYY-MM` |
| `stateid` | TEXT | Two-letter state code, `DC`, a census division code, or `US` |
| `state_description` | TEXT | Name, e.g. `Illinois`, `New England`, `U.S. Total` |
| `sectorid` | TEXT | `RES` residential, `COM` commercial, `IND` industrial, `TRA` transportation, `OTH` other, `ALL` all sectors |
| `sector_name` | TEXT | Sector name |
| `customers` | INTEGER | Number of customers |
| `price` | REAL | Average price, cents per kWh |
| `revenue` | REAL | Revenue, million dollars |
| `sales` | REAL | Electricity sold, million kWh |
| `loaded_at` | TEXT | UTC timestamp of the pull |

Notes:
- `stateid` includes 10 census-division codes (`NEW`, `MAT`, `ENC`, `WNC`, `SAT`, `ESC`, `WSC`, `MTN`, `PACC`, `PACN`; Pacific is split in two) and `US`. Exclude them when comparing states.
- `customers` is `0` for every row before 2008-01. EIA didn't report it then, so treat those zeros as missing.
- `OTH` is all zeros from 2006 on.

#### `natural_gas_prices`

One row per EIA series and month. Each series is one price, or one percentage, for one area.

| Column | Type | Description |
|---|---|---|
| `period` | TEXT | Month, `YYYY-MM` |
| `series` | TEXT | EIA series ID, e.g. `N3010IL3` (Illinois residential price) |
| `duoarea` | TEXT | `S` plus a state code (e.g. `SIL`), or `NUS` / `NUS-Z00` for the U.S. |
| `area_name` | TEXT | Area name, e.g. `USA-IL` |
| `process` | TEXT | What is measured (see below) |
| `process_name` | TEXT | Name of the process |
| `series_description` | TEXT | Full series name from EIA |
| `value` | REAL | The number itself, in `units` |
| `units` | TEXT | `$/MCF` (dollars per thousand cubic feet) or `%` |
| `loaded_at` | TEXT | UTC timestamp of the pull |

Values of `process`:
- **By state, in $/MCF:**
  - `PRS` residential
  - `PCS` commercial
  - `PIN` industrial
  - `PEU` electric power. It's often null.
  - `PG1` citygate
- **U.S. only, in $/MCF:**
  - `FWA` wellhead
  - `PM0`, `PML`, `PRP` imports
  - `PEX`, `PNG`, `PNP` exports
- **By state, in %, not prices:** `VFA`, `VFC` and `VRX` give the share of deliveries the price covers. Filter these out when looking at prices.

Notes:
- Monthly gas data runs about a month behind electricity.
- The residential price per MCF is highest in summer, because fixed charges are spread over very little use. A low winter price doesn't mean a low winter bill.

#### `natural_gas_futures_weekly`

Same columns as `natural_gas_prices`. One row per series and week.

| Column | Type | Description |
|---|---|---|
| `period` | TEXT | Week-ending Friday, `YYYY-MM-DD` |
| `series` | TEXT | `RNGWHHD` Henry Hub spot price, or `RNGC1`–`RNGC4` NYMEX futures contracts 1–4 |
| `duoarea` | TEXT | `RGC` for Henry Hub, `Y35NY` for NYMEX |
| `area_name` | TEXT | Area name |
| `process` | TEXT | `PS0` spot price, `PE1`–`PE4` futures contract 1–4 |
| `process_name` | TEXT | Name of the process |
| `series_description` | TEXT | Full series name from EIA |
| `value` | REAL | Price in `units` |
| `units` | TEXT | `$/MMBTU` (dollars per million British thermal units) |
| `loaded_at` | TEXT | UTC timestamp of the pull |

Note: EIA stopped publishing the futures contracts (`RNGC1`–`RNGC4`) after 2024-04-05. Only the Henry Hub spot price (`RNGWHHD`) is still current.