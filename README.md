# How have residential electricity prices changed across U.S. states, 2015-2025?

A data pipeline on the [EIA Open Data API](https://www.eia.gov/opendata/) for analyzing residential electricity prices by state.

Scope of the analysis table: route `electricity/retail-sales`, residential sector (`RES`), 50 states + DC, monthly, 2015-01 to 2025-12. That is 51 x 132 = 6,732 rows.

Research questions:

1. Which states had the highest and lowest residential electricity prices in 2025?
2. Which states saw the largest price increases from 2015 to 2025?
3. Do residential prices and usage per customer follow a seasonal pattern?

Annual average prices are weighted: total revenue / total sales for the year, not the mean of the 12 monthly prices.

## Key findings

Results below come from the committed 2026-11-28 snapshot, queried through the clean PostgreSQL table in [the executed EDA notebook](notebooks/eda.ipynb). Prices are nominal cents/kWh; all annual comparisons require 12 months of valid revenue and sales.

1. **2025 price differences:** Hawaii had the highest annual residential price at **40.40 cents/kWh**, followed by California at **31.35**; North Dakota was lowest at **11.82**. Hawaii's price was **3.42 times** North Dakota's, while Illinois was **17.67 cents/kWh**, the 17th highest among the 51 regions.
2. **2015–2025 price increases:** California had the largest nominal increase (**84.5%**), followed by Maine (**77.4%**) and DC (**68.8%**). Illinois increased **41.3%** (12th largest); all 51 regions increased, with Nevada the smallest rise (**4.0%**). These are endpoint nominal price changes, not inflation-adjusted changes or measures of affordability.
3. **Monthly patterns:** After normalizing each complete state-year to a monthly mean of 100, then averaging years within each state and giving the 51 regions equal weight, use per customer account peaks in **July (125.2)** and bottoms in **April (80.2)**. The price profile varies less, peaking in **September (103.1)** and bottoming in **January (94.1)**: **9.0 index points** versus **45.0** for monthly use. These are descriptive calendar patterns, not national sales-weighted aggregates or evidence that weather or policy caused the differences; the notebook also checks daily use to assess month-length effects.

Alaska 2016 has missing metrics and is excluded wherever a complete state-year is required; nothing is zero-filled. Annual normalization removes differences in annual levels but cannot fully remove within-year trends. Customers are accounts, not people or necessarily households. Later EIA revisions may change these snapshot-based findings.

## EDA notebook

[notebooks/eda.ipynb](notebooks/eda.ipynb) reads `clean_retail_sales`, checks coverage and missingness, answers all three questions, and saves figures with findings beneath each chart. The analytical window stays fixed at 2015-01–2025-12 even if the operational pipeline later follows newer months. It makes a read-only database connection and does not call the EIA API.

**If the clean table is already populated, no EIA key or new ingestion is needed.** Use Python 3.12–3.14 and install the pinned local dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Open the notebook in VS Code, select `.venv` as the Python kernel, and choose **Run All**. For a fresh-kernel execution from the terminal:

```bash
python scripts/run_eda.py
```

The notebook finds the repository root from either the root directory or `notebooks/`, reads `.env`, and uses `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_HOST_PORT` to connect to database `eia` on localhost. An optional `POSTGRES_HOST` changes the host; an explicit `EDA_DB_URL` (or `DATA_DB_URL`) overrides these settings. Environment variables take precedence over `.env`, and connection credentials are never displayed. A URL containing Docker's internal host `postgres` must be changed to `localhost` when running the notebook on your laptop.

**Optional: populate a new local database without an API key.** Start only PostgreSQL, then use the existing snapshot loader (with the virtual environment activated):

```bash
test -f .env || cp .env.example .env
docker compose up -d postgres
DATA_DB_URL=postgresql://eia:eia@localhost:5432/eia \
  python -m pipeline.run --raw-file data/snapshot/retail_sales_RES_2015-01_2025-12.json
```

Wait for PostgreSQL to be healthy before running the loader (`docker compose ps postgres`). The example URL uses the default local credentials and port; adjust it to match `.env`, for example port 5433 if configured. The placeholder EIA key in `.env.example` is sufficient for this offline path because no Airflow/API task is started. If you already started the full stack, follow its snapshot instructions below instead of creating another database service.

The notebook writes five **300-dpi PNGs** to `figures/`, ready for PPT:

| Figure | Content |
|---|---|
| [01_price_ranking_2025.png](figures/01_price_ranking_2025.png) | Ten highest and ten lowest 2025 annual prices |
| [02_nominal_price_growth.png](figures/02_nominal_price_growth.png) | Ten largest 2015–2025 increases, plus Illinois |
| [03_focus_state_trends.png](figures/03_focus_state_trends.png) | Weighted annual prices for IL, CA, TX, NY and FL |
| [04_equal_state_monthly_profiles.png](figures/04_equal_state_monthly_profiles.png) | Equal-state monthly price and use-per-account indices |
| [05_focus_state_monthly_heatmaps.png](figures/05_focus_state_monthly_heatmaps.png) | Monthly patterns in the five focus states |

`figures/eda_summary.json` provides the full 51-region rankings, annual prices, and monthly profiles for the Shiny handoff, together with the source retrieval dates, calculation definitions and an input-data fingerprint. `analysis/metrics.py` contains the tested annual and seasonal calculations; `tests/test_eda.py` checks weighted prices, incomplete years and equal-state weighting. The notebook does not change the pipeline or the Shiny app.

```
extract -> load_raw -> clean -> validate -> log_metrics
```

Everything runs in Docker: Airflow 3.3.2 (Python 3.12), PostgreSQL 16.4, and an R Shiny app for exploring the results.

## Quick start

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine with Compose v2), git, and a free EIA API key.

1. Get an API key at https://www.eia.gov/opendata/register.php. EIA emails it to you within a few minutes. Each teammate uses their own key.

2. Clone the repo and create your `.env`:
   ```bash
   git clone https://github.com/Hsun16/400-final-project.git
   cd 400-final-project
   cp .env.example .env
   mkdir -p data/raw
   ```
   Open `.env` and replace `your-eia-api-key` with your key. `.env` is gitignored, so it never gets committed.
   On Linux, also set `AIRFLOW_UID` to the output of `id -u`.

   Before step 3, check whether something on your laptop already uses port 5432:
   ```bash
   lsof -nP -iTCP:5432 -sTCP:LISTEN    # macOS/Linux. For windows: netstat -ano | findstr :5432
   ```
   If anything is listed (usually a previously installed postgres), set `POSTGRES_HOST_PORT=5433` in `.env` to avoid conflict. 

3. Start Airflow, Postgres and the Shiny app (make sure Docker Desktop is running first):
   ```bash
   docker compose up -d
   ```
   The first start downloads the images and builds the Shiny image (it installs R packages), so it takes several minutes. Later starts take seconds. Airflow is ready when http://localhost:8080 opens. There is no login in this local setup.

4. Run the pipeline. The DAG `eia_retail_sales` is switched on, and Airflow usually starts a first run within a minute. To start one yourself, click Trigger in the UI or run:
   ```bash
   docker compose exec airflow airflow dags trigger eia_retail_sales
   ```
   The first run backfills 2015-01 to 2025-12 (about 8k API rows, under a minute).

5. Check the result:
   ```bash
   docker compose exec postgres psql -U eia -d eia -P pager=off -c "SELECT count(*) FROM clean_retail_sales;"   # 6732
   docker compose exec postgres psql -U eia -d eia -P pager=off -c "SELECT run_id, status, duration_seconds, rows_extracted, rows_clean_total, missing_months FROM pipeline_runs ORDER BY logged_at DESC LIMIT 5;"
   ```
   You can also connect from your laptop (pandas, DBeaver, psql) at `postgresql://eia:eia@localhost:5432/eia`. If you changed `POSTGRES_HOST_PORT` in `.env`, use that port instead of 5432.

6. Open the Shiny app at http://localhost:3838 to explore the data (see "Shiny app" below).

Stop everything with `docker compose down`. Data stays in a Docker volume. To wipe the database and start over, use `docker compose down -v`.

## Running without the API (data snapshot)

`data/snapshot/retail_sales_RES_2015-01_2025-12.json` is a copy of the raw API response for the full scope (8,184 records: 50 states + DC plus the US and census-division totals, residential, 2015-01 to 2025-12), pulled on 2026-11-28. It is there so the project still runs if the EIA API changes, goes down, or you don't have a key.

To build the database from the snapshot instead of the API, start the stack (Quick start steps 2 and 3; the placeholder key in `.env` is fine) and run:

```bash
docker compose exec airflow python -m pipeline.run --raw-file /opt/airflow/data/snapshot/retail_sales_RES_2015-01_2025-12.json
```

This runs load_raw, clean and validate on the saved file, skips the API call, and logs a `manual__...` row in `pipeline_runs`. The result is the same 6,732-row `clean_retail_sales` table. Without a valid key, the scheduled Airflow run will fail at `extract`; that is expected and doesn't affect the tables built from the snapshot.

## Shiny app

`shiny/app.R` is an interactive page on top of `clean_retail_sales`: pick up to 8 states and a year range, and see residential prices as a monthly line chart or as annual averages, plus a table of each state's change in annual average price over the selected years. Annual averages use total revenue / total sales for the year, the same method as EIA. A year with missing months (Alaska 2016) shows as a gap or n/a.

- It runs as the `shiny` service in `docker-compose.yml`, at http://localhost:3838 (change `SHINY_HOST_PORT` in `.env` if the port is taken).
- It reads the database when you open the page. If it says "No data yet", run the pipeline (Quick start step 4) and reload.
- The code in `shiny/` is mounted into the container. After editing it, run `docker compose restart shiny` and reload the page.
- The image is built from `shiny/Dockerfile` (R 4.5.1 from `rocker/r-ver`, packages from a dated Posit Package Manager snapshot). If you add an R package there, rebuild with `docker compose build shiny`.

## How the pipeline works

| Task | What it does | Code |
|---|---|---|
| `extract` | Requests RES data from the API in pages of 5,000 rows until `response.total` rows are read, and fails if the pull comes back short. Retries HTTP 429/5xx with backoff. Saves the untouched response to `data/raw/`. | `pipeline/extract.py` |
| `load_raw` | Upserts the records into `raw_retail_sales` as received: numbers stay text, unit fields are kept. | `pipeline/db.py` |
| `clean` | Keeps the 50 states + DC (drops `US` and census divisions), removes duplicates, converts text to numbers and units to kWh / USD. Fails if the API reports a unit we don't expect. Missing values stay NULL. Upserts into `clean_retail_sales`. | `pipeline/clean.py` |
| `validate` | Fails the run on a wrong row count, missing (state, month) pairs, duplicates, non-state ids, a price outside 1-100 cents/kWh, negative values, or a price more than 1% off revenue / sales. NULLs are logged as warnings. | `pipeline/validate.py` |
| `log_metrics` | Always runs. Writes one row to `pipeline_runs` (status, duration, row counts, seconds per task, errors, warnings), then marks the DAG run failed if an earlier task failed. | `pipeline/tasks.py` |

- Schedule: 06:00 UTC on the 28th of each month. EIA's Electric Power Monthly usually comes out in the last week of the month.
- Incremental pulls: EIA v2 has no "last updated" field, so each run requests from the latest stored month minus `LOOKBACK_MONTHS` (3 by default). Re-pulled months overwrite the old values via `INSERT ... ON CONFLICT DO UPDATE`, which picks up EIA's revisions without duplicating rows. With an empty database the run backfills from `START_PERIOD`.
- Failures: `extract`, `load_raw` and `clean` retry 3 times with exponential backoff. `validate` doesn't retry, since bad data won't fix itself. Only one run can be active at a time.
- Settings live in `.env` (see `.env.example`). Set `END_PERIOD=` (empty) to keep following new months after 2025-12.

## Database schema

Full DDL is in [`sql/schema.sql`](sql/schema.sql). The pipeline creates the tables itself.

`raw_retail_sales` holds the data as received from the API. Primary key `(period, stateid, sectorid)`. It includes the aggregate rows (`US`, census divisions). `price`, `sales`, `revenue` and `customers` are text, each with a `*_units` column. `payload` holds the full API record as JSON, and `retrieved_at` is when that version was pulled.

`clean_retail_sales` is the analysis table. One row = one state (or DC) x one month x residential sector. Primary key `(period, state_id, sector_id)`.

| Column | Type | Unit / note |
|---|---|---|
| `period` | TEXT | `YYYY-MM` |
| `state_id` | CHAR(2) | 50 states + `DC` |
| `state_name` | TEXT | e.g. `Illinois` |
| `sector_id` | TEXT | `RES` |
| `price_cents_per_kwh` | NUMERIC | cents per kWh (API: `cents per kilowatt-hour`) |
| `sales_kwh` | NUMERIC | kWh (API: `million kilowatt hours` x 1,000,000) |
| `revenue_usd` | NUMERIC | US dollars (API: `million dollars` x 1,000,000) |
| `customers` | BIGINT | number of customers |
| `retrieved_at` | TIMESTAMPTZ | when the source row was pulled |

Known gap: EIA has no Alaska residential sales, revenue or customers for 2016-01 to 2016-12, and no price for 2016-08 and 2016-09. These 38 values are NULL and show up as warnings in `pipeline_runs`.

`pipeline_runs` has one row per run: `run_id`, `status`, `failed_task`, `started_at`, `finished_at`, `duration_seconds`, `start_period`, `end_period`, `rows_extracted`, `rows_raw_upserted`, `rows_clean_upserted`, `rows_clean_total`, `missing_months`, `null_cells`, `task_seconds`, `errors`, `warnings`.

## Tests

The unit tests need no Docker, database or API key. They use small hand-built rows with duplicates, gaps, NULLs, unit changes and short API responses.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest
```

`tests/test_db.py` is skipped unless you point it at a scratch database. It drops and recreates the pipeline tables there, so never use the real `eia` database:

```bash
docker compose exec postgres psql -U eia -d airflow -c "CREATE DATABASE eia_test;"
TEST_DB_URL=postgresql://eia:eia@localhost:5432/eia_test pytest
```

To run the pipeline once without Airflow (for debugging), with Postgres running:

```bash
EIA_API_KEY=... DATA_DB_URL=postgresql://eia:eia@localhost:5432/eia python -m pipeline.run
```

## Repository layout

```
dags/eia_retail_sales.py   Airflow DAG (only wires the tasks together)
pipeline/                  extract, db, clean, validate, tasks, run
sql/schema.sql             table definitions
tests/                     pytest tests
docker-compose.yml         Airflow + Postgres + Shiny
docker/postgres-init/      creates the eia database on first start
.env.example               settings template, copy to .env
requirements.txt           pinned packages for running tests locally
data/snapshot/             raw API response for 2015-01..2025-12, for running without the API
shiny/                     R Shiny app (app.R, db.R) and its Dockerfile
src/                       earlier SQLite scripts (see below)
```

## Troubleshooting

- `required variable EIA_API_KEY is missing`: you haven't created `.env` yet (step 2).
- `failed to connect to the docker API`: Docker Desktop isn't running. Open it and wait until it says Engine running.
- `API_KEY_INVALID` in the extract log: the key in `.env` is wrong or still the placeholder. Fix it and run `docker compose up -d` again.
- Port 5432 or 8080 already in use (`bind: address already in use`): change `POSTGRES_HOST_PORT` in `.env`, or the `ports` line in `docker-compose.yml` for 8080. Port 5432 is usually taken by a Postgres already installed on your laptop. Set `POSTGRES_HOST_PORT=5433`, run `docker compose up -d` again, and use port 5433 when you connect from your laptop.
- psql output ends with `(END)` and does not return to the prompt: that is the pager. Press `q`. The commands in step 5 use `-P pager=off` to avoid it.
- Task logs: click the task in the Airflow UI, or run `docker compose logs airflow`.
- Shiny page doesn't open or shows an error: run `docker compose logs shiny`. If the page says "No data yet", the pipeline hasn't loaded the table; run it and reload.

## Earlier SQLite scripts

`src/` holds the first exploration scripts. They are not part of the pipeline. They pull all sectors and regions from 2006 on, plus natural gas prices, into a local SQLite file `data/eia.db`:

```bash
python src/fetch_retail_sales.py   # table electricity_retail_sales
python src/fetch_natural_gas.py    # tables natural_gas_prices, natural_gas_futures_weekly
```

They read the API key from the `EIA_API_KEY` environment variable, or from `credentials.yml` (see `credentials-sample.yml`).
