"""One function per DAG task. The DAG file only wires these together, so the same
steps can also run without Airflow (see pipeline/run.py) and be tested directly.

Each task returns a small JSON-serialisable dict; Airflow stores it as an XCom and
log_metrics collects them into pipeline_runs.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone

from pipeline import db
from pipeline.clean import clean_rows
from pipeline.config import Settings, api_key
from pipeline.extract import fetch_rows, incremental_start, now_utc, save_raw_file
from pipeline.validate import ValidationError, validate_records

TASK_ORDER = ("extract", "load_raw", "clean", "validate")


def extract(settings: Settings, run_id: str) -> dict:
    t0 = time.monotonic()
    with db.connect(settings.db_url) as conn:
        db.ensure_schema(conn)
        latest = db.latest_raw_period(conn, settings.sector_id)
    start = incremental_start(latest, settings.start_period, settings.lookback_months)
    if settings.end_period and start > settings.end_period:
        start = settings.end_period
    print(f"Latest stored month: {latest}. Requesting {start} .. {settings.end_period or 'latest'}")

    retrieved_at = now_utc()
    rows = fetch_rows(api_key(), start, settings.end_period, settings.sector_id)
    end = settings.end_period or max((r["period"] for r in rows), default=start)
    path = save_raw_file(
        rows, settings.raw_dir, run_id,
        meta={"retrieved_at": retrieved_at, "start_period": start, "end_period": end},
    )
    print(f"Saved {len(rows)} API rows to {path}")
    return {
        "raw_file": str(path),
        "rows_extracted": len(rows),
        "start_period": start,
        "end_period": end,
        "seconds": round(time.monotonic() - t0, 2),
    }


def load_raw(settings: Settings, raw_file: str, run_id: str) -> dict:
    t0 = time.monotonic()
    with open(raw_file) as f:
        payload = json.load(f)
    with db.connect(settings.db_url) as conn:
        db.ensure_schema(conn)
        counts = db.upsert_raw(conn, payload["rows"], payload["retrieved_at"], run_id)
    print(f"raw_retail_sales: upserted {counts['rows_raw_upserted']} rows "
          f"({counts['duplicates_in_batch']} duplicate keys collapsed)")
    return {**counts, "seconds": round(time.monotonic() - t0, 2)}


def clean(settings: Settings) -> dict:
    """Rebuild the clean rows for the whole scope from raw (cheap: ~6.7k rows), then upsert."""
    t0 = time.monotonic()
    with db.connect(settings.db_url) as conn:
        raw = db.fetch_raw(conn, settings.sector_id, settings.start_period, settings.end_period)
        result = clean_rows(raw, settings.start_period, settings.end_period, settings.sector_id)
        upserted = db.upsert_clean(conn, result.records)
    summary = {**result.summary(), "rows_clean_upserted": upserted}
    print(f"clean_retail_sales: {summary}")
    return {**summary, "seconds": round(time.monotonic() - t0, 2)}


def validate(settings: Settings) -> dict:
    """Raises ValidationError (with the report attached) if any check fails."""
    t0 = time.monotonic()
    with db.connect(settings.db_url) as conn:
        records = db.fetch_clean(conn, settings.sector_id, settings.start_period, settings.end_period)
        units = db.raw_units_in_scope(conn, settings.sector_id, settings.start_period, settings.end_period)
    end = settings.end_period or max((r["period"] for r in records), default=settings.start_period)
    report = validate_records(records, settings.start_period, end, units)
    report["seconds"] = round(time.monotonic() - t0, 2)
    for line in report["errors"]:
        print("ERROR  ", line)
    for line in report["warnings"]:
        print("WARNING", line)
    if not report["passed"]:
        raise ValidationError(report)
    return report


def log_metrics(settings: Settings, run_id: str, dag_id: str, started_at: datetime | None,
                results: dict[str, dict | None], validation_report: dict | None) -> dict:
    """Write one pipeline_runs row. `results` maps task name -> its return dict, or None if it failed."""
    failed = next((t for t in TASK_ORDER if results.get(t) is None), None)
    ex = results.get("extract") or {}
    report = validation_report or {}
    finished = datetime.now(timezone.utc)
    run = {
        "run_id": run_id,
        "dag_id": dag_id,
        "status": "failed" if failed else "success",
        "failed_task": failed,
        "started_at": started_at,
        "finished_at": finished,
        "duration_seconds": round((finished - started_at).total_seconds(), 2) if started_at else None,
        "start_period": ex.get("start_period"),
        "end_period": ex.get("end_period"),
        "rows_extracted": ex.get("rows_extracted"),
        "rows_raw_upserted": (results.get("load_raw") or {}).get("rows_raw_upserted"),
        "rows_clean_upserted": (results.get("clean") or {}).get("rows_clean_upserted"),
        "rows_clean_total": report.get("rows_clean_total"),
        "missing_months": report.get("missing_months"),
        "null_cells": report.get("null_cells"),
        "task_seconds": {t: (results.get(t) or {}).get("seconds") for t in TASK_ORDER},
        "errors": report.get("errors"),
        "warnings": report.get("warnings"),
    }
    with db.connect(settings.db_url) as conn:
        db.ensure_schema(conn)
        db.upsert_run(conn, run)
    print(f"pipeline_runs: {run['status']} (failed_task={failed}, {run['duration_seconds']}s)")
    return run


__all__ = ["extract", "load_raw", "clean", "validate", "log_metrics", "ValidationError"]
