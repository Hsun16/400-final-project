"""Small, testable calculations shared by the EDA notebook.

Inputs are monthly clean-table rows with numeric metrics and integer year/month
columns. Annual prices follow the same revenue/sales definition as Shiny.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd


def annual_prices(monthly: pd.DataFrame) -> pd.DataFrame:
    """Return one row per state-year; incomplete years have a missing price.

Missing months, duplicate months or NULL revenue/sales must not silently become
an apparently complete annual estimate. Totals remain available for inspection.
"""
    annual = monthly.groupby(["state_id", "state_name", "year"], as_index=False).agg(
        rows=("month", "size"),
        months=("month", "nunique"),
        revenue_months=("revenue_usd", "count"),
        sales_months=("sales_kwh", "count"),
        revenue_usd=("revenue_usd", "sum"),
        sales_kwh=("sales_kwh", "sum"),
    )
    annual["complete"] = (
        annual["rows"].eq(12)
        & annual["months"].eq(12)
        & annual["revenue_months"].eq(12)
        & annual["sales_months"].eq(12)
        & annual["sales_kwh"].gt(0)
    )
    annual["annual_price_cents_per_kwh"] = (
        100 * annual["revenue_usd"] / annual["sales_kwh"].where(annual["sales_kwh"].gt(0))
    ).where(annual["complete"])
    return annual.sort_values(["state_id", "year"]).reset_index(drop=True)


@dataclass
class SeasonalProfile:
    observations: pd.DataFrame
    by_state: pd.DataFrame
    equal_state: pd.DataFrame


def seasonal_profile(monthly: pd.DataFrame, value_column: str) -> SeasonalProfile:
    """Normalize each complete state-year to mean 100, then average in two stages.

First average years within each state/calendar month, then give every state/DC
equal weight. This is a descriptive calendar profile, not a national weighted
price or a causal/formal seasonal decomposition. Normalization removes annual
levels, but cannot remove all within-year trends or month-length effects.
"""
    data = monthly.copy()
    group = data.groupby(["state_id", "year"])
    mean = group[value_column].transform("mean")
    valid = (
        group["month"].transform("size").eq(12)
        & group["month"].transform("nunique").eq(12)
        & group[value_column].transform("count").eq(12)
        & np.isfinite(data[value_column]).groupby([data["state_id"], data["year"]]).transform("all")
        & mean.gt(0)
    )
    data["index"] = 100 * data[value_column] / mean.where(mean.gt(0))
    observations = data.loc[valid, ["state_id", "state_name", "year", "month", "index"]].copy()
    by_state = observations.groupby(["state_id", "state_name", "month"], as_index=False).agg(
        index=("index", "mean"), valid_years=("year", "nunique")
    )
    equal_state = by_state.groupby("month", as_index=False).agg(
        index=("index", "mean"), states=("state_id", "nunique")
    )
    return SeasonalProfile(observations, by_state, equal_state)
