"""Pull monthly residential retail sales from the EIA API v2.

- Pagination: EIA returns at most 5,000 rows per request, so we page with `offset`
  until we have read `response.total` rows, and fail if the counts don't match.
- Retries: HTTP 429 / 5xx and connection errors are retried with exponential backoff
  (on top of Airflow's own task retries).
- Incremental: EIA v2 has no "last updated" field, so we pull by period:
  start = (latest month already stored) - LOOKBACK_MONTHS. Re-pulled months are
  overwritten by the upsert in load_raw, which picks up EIA's revisions.
- The API key goes in the URL (EIA ignores headers) and is redacted from every error.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from pipeline.periods import add_months

BASE_URL = os.environ.get("EIA_API_BASE_URL", "https://api.eia.gov/v2/")  # override only for testing
ROUTE = "electricity/retail-sales"
PAGE_SIZE = 5000  # EIA's maximum rows per JSON response
METRICS = ("price", "sales", "revenue", "customers")
SORT = ("period", "stateid", "sectorid")  # full natural key, so rows can't shift between pages


class EIAError(RuntimeError):
    pass


def make_session(total_retries: int = 5) -> requests.Session:
    retry = Retry(
        total=total_retries,
        backoff_factor=2,  # waits 2, 4, 8, 16 ... seconds
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
        raise_on_status=False,  # return the last response so we can show EIA's message
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def incremental_start(latest_stored: str | None, start_period: str, lookback_months: int) -> str:
    """First month to request. Full backfill when nothing is stored yet."""
    if latest_stored is None:
        return start_period
    return max(start_period, add_months(latest_stored, -lookback_months))


def build_params(start: str, end: str | None, sector_id: str) -> dict:
    params = {
        "frequency": "monthly",
        "data[]": list(METRICS),
        "facets[sectorid][]": sector_id,
        "start": start,
    }
    if end:
        params["end"] = end
    for i, column in enumerate(SORT):
        params[f"sort[{i}][column]"] = column
        params[f"sort[{i}][direction]"] = "asc"
    return params


def _get_page(session, api_key: str, params: dict, offset: int, timeout: int) -> dict:
    query = {"api_key": api_key, **params, "offset": offset, "length": PAGE_SIZE}
    try:
        resp = session.get(f"{BASE_URL}{ROUTE}/data/", params=query, timeout=timeout)
    except requests.RequestException as e:
        # requests puts the full URL (with api_key) into error messages
        raise EIAError(str(e).replace(api_key, "***")) from None
    if resp.status_code != 200:
        raise EIAError(f"EIA API HTTP {resp.status_code}: {resp.text[:300].replace(api_key, '***')}")
    body = resp.json()
    # EIA can answer 200 with an error object instead of data
    if "error" in body or "response" not in body:
        raise EIAError(f"EIA API error: {str(body)[:300].replace(api_key, '***')}")
    return body["response"]


def fetch_rows(
    api_key: str,
    start: str,
    end: str | None,
    sector_id: str = "RES",
    session: requests.Session | None = None,
    pause_seconds: float = 0.3,
    timeout: int = 60,
) -> list[dict]:
    session = session or make_session()
    params = build_params(start, end, sector_id)
    rows: list[dict] = []
    offset, total = 0, None
    while total is None or offset < total:
        page = _get_page(session, api_key, params, offset, timeout)
        total = int(page["total"])
        data = page.get("data") or []
        rows.extend(data)
        print(f"  offset={offset:>6}  got {len(data):>4}  ({len(rows)}/{total})")
        if not data:
            break
        offset += len(data)
        if offset < total:
            time.sleep(pause_seconds)  # be polite to the API
    if len(rows) != total:
        raise EIAError(f"Expected {total} rows from EIA, got {len(rows)} (truncated pull)")
    return rows


def save_raw_file(rows: list[dict], raw_dir: str, run_id: str, meta: dict) -> Path:
    """Keep the untouched API records on disk (data/raw/), one JSON file per run."""
    safe_run_id = re.sub(r"[^A-Za-z0-9_.-]", "_", run_id)
    path = Path(raw_dir) / f"retail_sales_{safe_run_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**meta, "rows": rows}))
    return path


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
