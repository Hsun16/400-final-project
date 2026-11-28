"""Unit tests for pipeline/extract.py and pipeline/periods.py. No network: the HTTP session is faked."""

import pytest

from pipeline.extract import EIAError, build_params, fetch_rows, incremental_start
from pipeline.periods import add_months, month_range


def test_add_months_crosses_years():
    assert add_months("2025-02", -3) == "2024-11"
    assert add_months("2024-12", 1) == "2025-01"


def test_month_range_scope_is_132_months():
    months = month_range("2015-01", "2025-12")
    assert len(months) == 132 and months[0] == "2015-01" and months[-1] == "2025-12"


def test_incremental_start():
    assert incremental_start(None, "2015-01", 3) == "2015-01"      # empty DB -> full backfill
    assert incremental_start("2025-12", "2015-01", 3) == "2025-09"  # re-pull last 3 months
    assert incremental_start("2015-02", "2015-01", 3) == "2015-01"  # never before START_PERIOD


def test_params_ask_only_for_residential():
    p = build_params("2025-09", "2025-12", "RES")
    assert p["facets[sectorid][]"] == "RES"
    assert p["data[]"] == ["price", "sales", "revenue", "customers"]
    assert (p["start"], p["end"]) == ("2025-09", "2025-12")
    assert "end" not in build_params("2025-09", None, "RES")


class FakeResponse:
    def __init__(self, body, status=200):
        self._body, self.status_code, self.text = body, status, str(body)

    def json(self):
        return self._body


class FakeSession:
    """Serves `total` fake rows in pages of at most `page` rows."""

    def __init__(self, total, page=5000, body=None, status=200):
        self.total, self.page, self.body, self.status, self.calls = total, page, body, status, []

    def get(self, url, params, timeout):
        self.calls.append(params)
        if self.body is not None:
            return FakeResponse(self.body, self.status)
        offset = params["offset"]
        n = max(0, min(self.page, self.total - offset))
        data = [{"period": "2024-01", "stateid": f"S{offset + i}", "sectorid": "RES"} for i in range(n)]
        return FakeResponse({"response": {"total": str(self.total), "data": data}})


def test_paginates_until_total():
    session = FakeSession(total=8184)
    rows = fetch_rows("KEY", "2015-01", "2025-12", session=session, pause_seconds=0)
    assert len(rows) == 8184
    assert [c["offset"] for c in session.calls] == [0, 5000]


def test_truncated_pull_raises():
    class ShortSession(FakeSession):
        def get(self, url, params, timeout):
            resp = super().get(url, params, timeout)
            if params["offset"] > 0:
                resp._body["response"]["data"] = []  # API stops returning rows early
            return resp

    with pytest.raises(EIAError, match="truncated"):
        fetch_rows("KEY", "2015-01", None, session=ShortSession(total=8000), pause_seconds=0)


def test_http_error_hides_api_key():
    session = FakeSession(0, body={"error": "bad key SECRET123"}, status=403)
    with pytest.raises(EIAError) as err:
        fetch_rows("SECRET123", "2015-01", None, session=session, pause_seconds=0)
    assert "SECRET123" not in str(err.value)


def test_error_object_with_status_200_raises():
    session = FakeSession(0, body={"error": {"code": "API_KEY_INVALID"}})
    with pytest.raises(EIAError):
        fetch_rows("KEY", "2015-01", None, session=session, pause_seconds=0)
