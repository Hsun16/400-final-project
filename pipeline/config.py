"""Project-wide constants and settings read from environment variables.

Every setting has a default that matches the team's agreed scope, so the only
thing a new user must provide is EIA_API_KEY (see .env.example).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# 50 states + DC. Everything else the API returns under `stateid`
# (US total, census divisions like NEW / PACC) is an aggregate and is dropped in clean.
STATES_AND_DC = frozenset(
    """
    AK AL AR AZ CA CO CT DC DE FL GA HI IA ID IL IN KS KY LA MA MD ME MI MN MO MS
    MT NC ND NE NH NJ NM NV NY OH OK OR PA RI SC SD TN TX UT VA VT WA WI WV WY
    """.split()
)
assert len(STATES_AND_DC) == 51

# Units exactly as the API reports them in the `<metric>-units` fields
# (confirmed against a live response on 2026-11-28), and the factor that
# converts each one to the unit used in clean_retail_sales.
EXPECTED_UNITS = {
    "price": "cents per kilowatt-hour",  # -> price_cents_per_kwh (x1)
    "sales": "million kilowatt hours",   # -> sales_kwh           (x1,000,000)
    "revenue": "million dollars",        # -> revenue_usd         (x1,000,000)
    "customers": "number of customers",  # -> customers           (x1)
}
UNIT_FACTORS = {
    "cents per kilowatt-hour": 1,
    "million kilowatt hours": 1_000_000,
    "million dollars": 1_000_000,
    "number of customers": 1,
}


@dataclass(frozen=True)
class Settings:
    db_url: str
    start_period: str      # first month in scope, YYYY-MM
    end_period: str | None  # last month in scope; None = latest EIA has published
    lookback_months: int   # incremental pulls re-fetch this many months (EIA revises recent data)
    sector_id: str
    raw_dir: str           # where extract saves the untouched API response


def load_settings() -> Settings:
    end = os.environ.get("END_PERIOD", "2025-12").strip()
    return Settings(
        db_url=os.environ.get("DATA_DB_URL", "postgresql://eia:eia@localhost:5432/eia"),
        start_period=os.environ.get("START_PERIOD", "2015-01").strip(),
        end_period=end or None,
        lookback_months=int(os.environ.get("LOOKBACK_MONTHS", "3")),
        sector_id=os.environ.get("SECTOR_ID", "RES").strip(),
        raw_dir=os.environ.get("RAW_DIR", "data/raw"),
    )


def api_key() -> str:
    key = os.environ.get("EIA_API_KEY", "").strip()
    if not key or key == "your-eia-api-key":
        raise RuntimeError(
            "EIA_API_KEY is not set. Copy .env.example to .env and paste your key "
            "(free at https://www.eia.gov/opendata/register.php)."
        )
    return key
