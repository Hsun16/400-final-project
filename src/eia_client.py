"""Small EIA API v2 client: API key loading and offset pagination."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "eia.db"
CREDENTIALS_PATH = ROOT / "credentials.yml"

BASE_URL = "https://api.eia.gov/v2/"
PAGE_SIZE = 5000  # EIA's max (and default) rows per JSON response


def load_api_key() -> str:
    """EIA_API_KEY env var, else API_KEY from credentials.yml (gitignored)."""
    key = os.environ.get("EIA_API_KEY")
    if key:
        return key
    match = re.search(r"API_KEY\s*[:=]\s*['\"]?([^'\"\s]+)", CREDENTIALS_PATH.read_text())
    if not match:
        raise RuntimeError(f"No API_KEY found in {CREDENTIALS_PATH}")
    return match.group(1)


def get_page(route: str, params: dict, api_key: str, offset: int) -> dict:
    url = f"{BASE_URL}{route}/data/"
    # api_key must be in the URL; EIA ignores it in headers.
    full = {"api_key": api_key, **params, "offset": offset, "length": PAGE_SIZE}
    # requests puts the full URL (including api_key) in its error messages,
    # so redact the key before anything reaches a traceback or log.
    try:
        resp = requests.get(url, params=full, timeout=60)
    except requests.RequestException as e:
        raise RuntimeError(str(e).replace(api_key, "***")) from None
    if resp.status_code != 200:
        raise RuntimeError(f"EIA API HTTP {resp.status_code}: {resp.text[:300]}")
    return resp.json()["response"]


def fetch_all(route: str, params: dict, sort: list[str]) -> list[dict]:
    """Page through `route` until `response.total` rows are read.

    `sort` should be the row's full natural key so rows don't shift between pages.
    """
    for i, column in enumerate(sort):
        params = {**params, f"sort[{i}][column]": column, f"sort[{i}][direction]": "asc"}
    api_key = load_api_key()
    rows: list[dict] = []
    offset, total = 0, None
    print(f"Fetching {route} ...")
    while total is None or offset < total:
        page = get_page(route, params, api_key, offset)
        total = int(page["total"])
        rows.extend(page["data"])
        print(f"  offset={offset:>6}  got {len(page['data']):>4}  ({len(rows)}/{total})")
        if not page["data"]:
            break
        offset += len(page["data"])
        time.sleep(0.3)  # stay well under EIA's ~5 req/s burst guideline
    if len(rows) != total:
        raise RuntimeError(f"Expected {total} rows, fetched {len(rows)}")
    return rows


def to_num(value, cast=float):
    # The API returns numbers as strings, and null where there's no value.
    return None if value is None else cast(float(value))
