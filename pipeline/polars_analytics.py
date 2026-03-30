"""
B. Lazy Analytics (Polars LazyFrame)
─────────────────────────────────────
- Converts cleaned Pandas DF → Polars LazyFrame
- filter   : remove negative amounts
- with_columns: add date column from txn_ts
- group_by : daily totals per account_id (sum + count)
- rolling  : 7-day rolling sum per account (time-series metric)
- Returns  : dict of named Polars DataFrames
"""

import logging
from typing import Dict

import pandas as pd
import polars as pl

logger = logging.getLogger(__name__)


def run_analytics(df: pd.DataFrame) -> Dict[str, pl.DataFrame]:
    """Run full Polars LazyFrame analytics pipeline."""
    logger.info("Starting Polars LazyFrame analytics pipeline")

    # ── Convert Pandas → Polars LazyFrame ────────────────────────────────────
    
    required = ["amount", "txn_ts", "account_id", "txn_id"]
    if not all(col in df.columns for col in required):
        logger.warning(f"Missing analytics columns {required}. Bypassing analytics.")
        return {
            "filtered": pl.DataFrame(df),
            "daily_totals": pl.DataFrame(),
            "rolling_7day": pl.DataFrame(),
            "enriched": pl.DataFrame(df),
        }

    lf: pl.LazyFrame = pl.from_pandas(df).lazy()

    # ── 1. Filter: remove negative amounts ───────────────────────────────────
    lf_filtered = lf.filter(pl.col("amount") >= 0)

    # ── 2. with_columns: add date column from txn_ts ─────────────────────────
    lf_with_date = lf_filtered.with_columns(
        pl.col("txn_ts").dt.date().alias("date")
    )

    # ── 3. group_by: daily totals per account_id ──────────────────────────────
    daily_totals_lf = (
        lf_with_date.group_by(["account_id", "date"])
        .agg(
            [
                pl.col("amount").sum().alias("daily_total"),
                pl.col("txn_id").count().alias("txn_count"),
            ]
        )
        .sort(["account_id", "date"])
    )

    daily_df: pl.DataFrame = daily_totals_lf.collect()

    # ── 4. Time-series: 7-day rolling sum per entity ──────────────────────────
    rolling_parts = []
    for account in daily_df["account_id"].unique().to_list():
        acct_df = daily_df.filter(pl.col("account_id") == account).sort("date")
        acct_df = acct_df.with_columns(
            pl.col("daily_total")
            .rolling_sum(window_size=7, min_periods=1)
            .alias("rolling_7day_sum")
        )
        rolling_parts.append(acct_df)

    rolling_df: pl.DataFrame = (
        pl.concat(rolling_parts) if rolling_parts else pl.DataFrame()
    )

    # ── 5. Join rolling metric back to transaction-level data ─────────────────
    enriched: pl.DataFrame = (
        lf_with_date.join(
            rolling_df.lazy().select(["account_id", "date", "rolling_7day_sum"]),
            on=["account_id", "date"],
            how="left",
        ).collect()
    )

    results = {
        "filtered": lf_filtered.collect(),
        "daily_totals": daily_df,
        "rolling_7day": rolling_df,
        "enriched": enriched,
    }
    logger.info(
        f"Analytics complete — daily_totals={len(daily_df)} rows, enriched={len(enriched)} rows"
    )
    return results


if __name__ == "__main__":
    import sys
    import logging as lg

    lg.basicConfig(level=logging.DEBUG)
    from pipeline.excel_reader import read_and_validate

    path = sys.argv[1] if len(sys.argv) > 1 else "sample_data.xlsx"
    clean_df, _ = read_and_validate(path)
    res = run_analytics(clean_df)
    print("Daily totals sample:")
    print(res["daily_totals"].head(10))
    print("\n7-day rolling sample:")
    print(res["rolling_7day"].head(10))
