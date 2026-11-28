"""Airflow DAG: EIA residential electricity retail sales, 50 states + DC, monthly.

    extract -> load_raw -> clean -> validate -> log_metrics

- Runs monthly on the 28th (EIA's Electric Power Monthly usually comes out in the
  last week of the month). Trigger it by hand for the first backfill.
- extract pulls only (latest stored month - LOOKBACK_MONTHS) onward; upserts make re-runs safe.
- Each task retries 3 times with exponential backoff.
- log_metrics always runs (trigger_rule="all_done"), writes the run to pipeline_runs,
  then fails itself if anything upstream failed, so the DAG run shows as failed.

All the logic lives in pipeline/tasks.py; this file only wires it together.
"""

from __future__ import annotations

import logging
from datetime import timedelta

import pendulum
from airflow.sdk import dag, get_current_context, task

from pipeline import tasks
from pipeline.config import load_settings
from pipeline.validate import ValidationError

log = logging.getLogger(__name__)


def notify_failure(context) -> None:
    # Runs once a task has used up all its retries. Hook email/Slack in here if you want alerts.
    ti = context["task_instance"]
    log.error("Task %s failed for run %s: %s", ti.task_id, context["run_id"], context.get("exception"))


default_args = {
    "retries": 3,
    "retry_delay": timedelta(minutes=2),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=20),
    "execution_timeout": timedelta(minutes=30),
    "on_failure_callback": notify_failure,
}


@dag(
    dag_id="eia_retail_sales",
    schedule="0 6 28 * *",  # 06:00 UTC on the 28th of every month
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,          # each run already backfills everything it is missing
    max_active_runs=1,      # never two runs upserting at once
    default_args=default_args,
    tags=["eia", "electricity"],
    doc_md=__doc__,
)
def eia_retail_sales():
    @task
    def extract() -> dict:
        return tasks.extract(load_settings(), get_current_context()["run_id"])

    @task
    def load_raw(extracted: dict) -> dict:
        return tasks.load_raw(load_settings(), extracted["raw_file"], get_current_context()["run_id"])

    @task
    def clean(_loaded: dict) -> dict:
        return tasks.clean(load_settings())

    @task(retries=0)  # bad data won't fix itself on retry
    def validate(_cleaned: dict) -> dict:
        ti = get_current_context()["ti"]
        try:
            report = tasks.validate(load_settings())
        except ValidationError as e:
            ti.xcom_push(key="report", value=e.report)  # so log_metrics can record what failed
            raise
        ti.xcom_push(key="report", value=report)
        return report

    @task(trigger_rule="all_done", retries=0)  # it fails on purpose when upstream failed; no point retrying
    def log_metrics() -> None:
        ctx = get_current_context()
        ti = ctx["ti"]
        # A task's return value only exists if it succeeded.
        results = {name: ti.xcom_pull(task_ids=name) for name in tasks.TASK_ORDER}
        report = ti.xcom_pull(task_ids="validate", key="report")
        run = tasks.log_metrics(
            load_settings(), ctx["run_id"], ctx["dag"].dag_id, ctx["dag_run"].start_date, results, report,
        )
        if run["status"] != "success":
            raise RuntimeError(f"Pipeline failed at task '{run['failed_task']}' (details in pipeline_runs)")

    validated = validate(clean(load_raw(extract())))
    validated >> log_metrics()


eia_retail_sales()
