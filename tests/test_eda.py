"""Regression tests for analytical definitions; no database or API is needed."""

import numpy as np
import pandas as pd
import pytest

from analysis.metrics import annual_prices, seasonal_profile


def monthly_year(state="IL", year=2024, values=None):
    """Twelve distinct calendar months with complete, internally consistent values."""
    if values is None:
        values = [10.0] * 12
    return pd.DataFrame(
        {
            "state_id": state,
            "state_name": {"IL": "Illinois", "CA": "California"}[state],
            "year": year,
            "month": range(1, 13),
            "price_cents_per_kwh": values,
            "sales_kwh": [100.0] * 12,
            "revenue_usd": values,
            "customers": [10] * 12,
        }
    )


def test_annual_price_weights_by_sales_instead_of_averaging_monthly_prices():
    monthly = monthly_year(values=[10.0] * 6 + [20.0] * 6)
    monthly.loc[6:, "sales_kwh"] = 10.0
    monthly.loc[6:, "revenue_usd"] = 2.0

    result = annual_prices(monthly).iloc[0]

    # Six months sell 100 kWh at 10 cents, six sell 10 kWh at 20 cents.
    # Total revenue = $72; total sales = 660 kWh; a simple monthly mean is 15 cents.
    assert result["complete"]
    assert result["revenue_usd"] == 72.0
    assert result["sales_kwh"] == 660.0
    assert result["annual_price_cents_per_kwh"] == pytest.approx(120 / 11)
    assert result["annual_price_cents_per_kwh"] != pytest.approx(
        monthly["price_cents_per_kwh"].mean()
    )


@pytest.mark.parametrize("defect", ["missing_month", "extra_duplicate", "repeated_month"])
def test_annual_price_requires_exactly_twelve_distinct_months(defect):
    monthly = monthly_year()
    if defect == "missing_month":
        monthly = monthly.iloc[:-1].copy()
    elif defect == "extra_duplicate":
        monthly = pd.concat([monthly, monthly.iloc[[0]]], ignore_index=True)
    else:
        # Still twelve rows, but December is replaced by another January.
        monthly.loc[11, "month"] = 1

    result = annual_prices(monthly).iloc[0]

    assert not result["complete"]
    assert pd.isna(result["annual_price_cents_per_kwh"])


@pytest.mark.parametrize("column", ["revenue_usd", "sales_kwh"])
def test_annual_price_does_not_silently_sum_over_a_null_month(column):
    monthly = monthly_year()
    monthly.loc[5, column] = np.nan

    result = annual_prices(monthly).iloc[0]

    assert result["rows"] == 12
    assert result["months"] == 12
    assert not result["complete"]
    assert pd.isna(result["annual_price_cents_per_kwh"])


def test_annual_price_with_zero_sales_is_missing_not_infinite():
    monthly = monthly_year()
    monthly["sales_kwh"] = 0.0

    result = annual_prices(monthly).iloc[0]

    assert not result["complete"]
    assert pd.isna(result["annual_price_cents_per_kwh"])


def test_seasonal_index_removes_state_year_levels_and_has_mean_one_hundred():
    values = np.arange(1, 13, dtype=float)
    monthly = pd.concat(
        [monthly_year(year=2024, values=values), monthly_year(year=2025, values=values * 10)],
        ignore_index=True,
    )

    result = seasonal_profile(monthly, "price_cents_per_kwh")

    assert len(result.observations) == 24
    means = result.observations.groupby(["state_id", "year"])["index"].mean()
    assert means.to_numpy() == pytest.approx([100.0, 100.0])
    for year in (2024, 2025):
        observed = result.observations.loc[result.observations["year"].eq(year)].sort_values("month")
        assert observed["index"].to_numpy() == pytest.approx(values / 6.5 * 100)
    assert result.by_state["valid_years"].tolist() == [2] * 12


@pytest.mark.parametrize(
    "defect", ["missing_month", "extra_duplicate", "repeated_month", "null", "infinity", "zero_mean"]
)
def test_seasonal_profile_excludes_whole_invalid_state_years(defect):
    valid = monthly_year(year=2024)
    invalid = monthly_year(year=2025)
    if defect == "missing_month":
        invalid = invalid.iloc[:-1].copy()
    elif defect == "extra_duplicate":
        invalid = pd.concat([invalid, invalid.iloc[[0]]], ignore_index=True)
    elif defect == "repeated_month":
        invalid.loc[11, "month"] = 1
    elif defect == "null":
        invalid.loc[5, "price_cents_per_kwh"] = np.nan
    elif defect == "infinity":
        invalid.loc[5, "price_cents_per_kwh"] = np.inf
    else:
        invalid["price_cents_per_kwh"] = 0.0

    result = seasonal_profile(pd.concat([valid, invalid], ignore_index=True), "price_cents_per_kwh")

    assert set(result.observations["year"]) == {2024}
    assert len(result.observations) == 12
    assert result.by_state["valid_years"].tolist() == [1] * 12
    assert result.equal_state["states"].tolist() == [1] * 12
    assert result.equal_state["index"].to_numpy() == pytest.approx([100.0] * 12)


def test_seasonal_average_weights_states_equally_despite_unequal_valid_years():
    illinois = [2.0] + [1.0] * 11
    california = [1.0] + [2.0] * 11
    monthly = pd.concat(
        [
            monthly_year("IL", 2023, illinois),
            monthly_year("IL", 2024, np.array(illinois) * 10),
            monthly_year("CA", 2024, california),
        ],
        ignore_index=True,
    )

    result = seasonal_profile(monthly, "price_cents_per_kwh")
    january = result.equal_state.loc[result.equal_state["month"].eq(1)].iloc[0]

    il_january = 2400 / 13  # January value 2 divided by annual mean 13/12, times 100.
    ca_january = 1200 / 23
    equal_state_mean = (il_january + ca_january) / 2
    pooled_state_year_mean = (il_january * 2 + ca_january) / 3
    assert january["states"] == 2
    assert january["index"] == pytest.approx(equal_state_mean)
    assert january["index"] != pytest.approx(pooled_state_year_mean)
    years = result.by_state.loc[result.by_state["month"].eq(1)].set_index("state_id")["valid_years"]
    assert years.to_dict() == {"CA": 1, "IL": 2}
