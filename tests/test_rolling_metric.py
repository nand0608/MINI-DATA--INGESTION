"""
Test 2 — Rolling Metric (pipeline.polars_analytics)
─────────────────────────────────────────────────────
Covers:
  - run_analytics returns expected keys
  - daily_totals groups correctly
  - 7-day rolling sum is non-decreasing within a window for ascending data
  - rolling_7day_sum is always >= daily_total (it accumulates)
  - Filter removes negative amounts
"""

import pandas as pd
import polars as pl
import pytest

from pipeline.polars_analytics import run_analytics


class TestRollingMetric:

    def test_output_keys_present(self, sample_df):
        result = run_analytics(sample_df)
        for key in ("filtered", "daily_totals", "rolling_7day", "enriched"):
            assert key in result, f"Missing key: {key}"

    def test_negative_amounts_filtered(self):
        import pandas as pd

        df = pd.DataFrame(
            {
                "txn_id": ["T1", "T2", "T3"],
                "account_id": ["A", "A", "A"],
                "txn_ts": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
                "amount": [100.0, -50.0, 200.0],
                "currency": ["USD"] * 3,
                "narration": ["x", "y", "z"],
            }
        )
        result = run_analytics(df)
        filtered = result["filtered"]
        assert (filtered["amount"] >= 0).all()
        assert len(filtered) == 2

    def test_daily_totals_grouped_per_account(self, sample_df):
        result = run_analytics(sample_df)
        daily = result["daily_totals"]
        # Each (account_id, date) pair should appear exactly once
        combos = daily.select(["account_id", "date"]).to_pandas()
        assert not combos.duplicated().any()

    def test_rolling_7day_sum_gte_daily_total(self, sample_df):
        result = run_analytics(sample_df)
        rolling = result["rolling_7day"]
        # rolling_7day_sum ≥ daily_total for each row (it accumulates)
        assert (rolling["rolling_7day_sum"] >= rolling["daily_total"]).all()

    def test_rolling_sum_correct_value(self):
        """Single account, 3 consecutive days — rolling sum should accumulate."""
        df = pd.DataFrame(
            {
                "txn_id": ["T1", "T2", "T3"],
                "account_id": ["ACME", "ACME", "ACME"],
                "txn_ts": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
                "amount": [10.0, 20.0, 30.0],
                "currency": ["USD"] * 3,
                "narration": ["a", "b", "c"],
            }
        )
        result = run_analytics(df)
        rolling = result["rolling_7day"].sort("date")
        sums = rolling["rolling_7day_sum"].to_list()
        # Day1=10, Day2=30, Day3=60
        assert sums == [10.0, 30.0, 60.0]

    def test_enriched_has_rolling_column(self, sample_df):
        result = run_analytics(sample_df)
        assert "rolling_7day_sum" in result["enriched"].columns
