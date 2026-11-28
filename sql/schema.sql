-- Schema for the EIA residential retail sales pipeline (PostgreSQL 16).
-- Safe to run repeatedly: every statement is IF NOT EXISTS.
-- The pipeline runs this file automatically at the start of each run.

-- 1) Raw layer: one row per API record, values kept exactly as the API sent them (text).
--    Includes everything the API returns for the requested sector, aggregates too (US, NEW, ...).
CREATE TABLE IF NOT EXISTS raw_retail_sales (
    period            TEXT NOT NULL,   -- 'YYYY-MM'
    stateid           TEXT NOT NULL,   -- state, DC, census division (NEW, PACC, ...) or US
    state_description TEXT,            -- API field stateDescription
    sectorid          TEXT NOT NULL,   -- RES
    sector_name       TEXT,            -- API field sectorName
    price             TEXT,            -- numbers stay text here; NULL where the API sent null
    price_units       TEXT,            -- e.g. 'cents per kilowatt-hour'
    sales             TEXT,
    sales_units       TEXT,            -- e.g. 'million kilowatt hours'
    revenue           TEXT,
    revenue_units     TEXT,            -- e.g. 'million dollars'
    customers         TEXT,
    customers_units   TEXT,            -- e.g. 'number of customers'
    payload           JSONB NOT NULL,  -- the full API record, untouched
    retrieved_at      TIMESTAMPTZ NOT NULL,  -- when this version was pulled from the API
    run_id            TEXT,            -- Airflow run that last wrote this row
    PRIMARY KEY (period, stateid, sectorid)
);

-- 2) Clean layer: the team's agreed analysis table.
--    One row = one state (or DC) x one month x residential sector, in unified units.
CREATE TABLE IF NOT EXISTS clean_retail_sales (
    period              TEXT    NOT NULL CHECK (period ~ '^\d{4}-(0[1-9]|1[0-2])$'),
    state_id            CHAR(2) NOT NULL,
    state_name          TEXT    NOT NULL,
    sector_id           TEXT    NOT NULL,
    price_cents_per_kwh NUMERIC,           -- NULL = not published by EIA (never 0-filled)
    sales_kwh           NUMERIC,
    revenue_usd         NUMERIC,
    customers           BIGINT,
    retrieved_at        TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (period, state_id, sector_id)
);

-- 3) One row per pipeline run, written by the log_metrics task.
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id              TEXT PRIMARY KEY,
    dag_id              TEXT,
    status              TEXT NOT NULL CHECK (status IN ('success', 'failed')),
    failed_task         TEXT,
    started_at          TIMESTAMPTZ,
    finished_at         TIMESTAMPTZ,
    duration_seconds    NUMERIC,      -- start of first task to end of the run
    start_period        TEXT,         -- months requested from the API in this run
    end_period          TEXT,
    rows_extracted      INTEGER,      -- rows returned by the API
    rows_raw_upserted   INTEGER,
    rows_clean_upserted INTEGER,
    rows_clean_total    INTEGER,      -- rows in clean_retail_sales within scope after the run
    missing_months      INTEGER,      -- (state, month) pairs absent from the clean table
    null_cells          INTEGER,      -- NULL metric values in the clean table (kept, not filled)
    task_seconds        JSONB,        -- {"extract": 3.2, "load_raw": 0.4, ...}
    errors              JSONB,        -- failed validation checks
    warnings            JSONB,        -- non-fatal findings (e.g. NULLs EIA never published)
    logged_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
