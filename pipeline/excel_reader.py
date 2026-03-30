"""
A. Excel to DataFrame (Pandas)
─────────────────────────────
- Reads .xlsx with openpyxl engine
- Validates required schema columns
- Fixes datatypes: txn_ts→datetime, amount→float
- Handles missing: fills narration/currency, drops rows missing txn_id/amount
- Returns (cleaned_df, validation_report)
"""

import logging
from pathlib import Path
from typing import Any, Dict, Tuple

import pandas as pd

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = ["txn_id", "account_id", "txn_ts", "amount", "currency", "narration"]


def read_and_validate(filepath: str) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Read Excel file, validate schema, fix types, handle missing values."""
    path = Path(filepath)
    report: Dict[str, Any] = {
        "file": str(path),
        "errors": [],
        "warnings": [],
        "rows_dropped": 0,
    }

    if not path.exists():
        raise FileNotFoundError(f"File not found: {filepath}")
    if path.suffix.lower() == ".csv":
        logger.info(f"Reading CSV file: {filepath}")
        df = pd.read_csv(filepath)
    elif path.suffix.lower() == ".xlsx":
        logger.info(f"Reading Excel file: {filepath}")
        df = pd.read_excel(filepath, engine="openpyxl")
    else:
        raise ValueError(f"Expected .xlsx or .csv file, got: {path.suffix}")
    report["raw_rows"] = len(df)

    # ── Schema Mapper (Housing -> Financial) ──────────────────────────────────
    if "price" in df.columns and "amount" not in df.columns:
        df["amount"] = pd.to_numeric(df["price"], errors="coerce")
    if "furnishingstatus" in df.columns and "account_id" not in df.columns:
        df["account_id"] = "CAT_" + df["furnishingstatus"].astype(str).str.upper()
    if "txn_ts" not in df.columns:
        # Generate spread random dates over the last 30 days for analytics
        import numpy as np
        np.random.seed(42)
        start = pd.Timestamp.today() - pd.Timedelta(days=30)
        df["txn_ts"] = start + pd.to_timedelta(np.random.randint(0, 30, len(df)), unit='D')
    if "txn_id" not in df.columns:
        df["txn_id"] = [f"GEN_{1000 + i}" for i in range(len(df))]
    if "narration" not in df.columns:
        df["narration"] = "Data generic row - " + df.index.astype(str)

    # ── Schema validation ─────────────────────────────────────────────────────
    missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_cols:
        logger.warning(f"Missing required columns: {missing_cols}. Schemaless mode.")
        report["warnings"].append(f"Missing standard columns: {missing_cols}")

    # ── Fix datatypes ─────────────────────────────────────────────────────────
    if "txn_ts" in df.columns:
        try:
            df["txn_ts"] = pd.to_datetime(df["txn_ts"], errors="coerce")
            coerced_ts = int(df["txn_ts"].isna().sum())
            if coerced_ts > 0:
                report["warnings"].append(f"{coerced_ts} txn_ts values set to NaT")
        except Exception as exc:
            report["errors"].append(f"txn_ts coercion error: {exc}")

    if "amount" in df.columns:
        try:
            df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
        except Exception as exc:
            report["errors"].append(f"amount coercion error: {exc}")

    # ── Handle missing values ─────────────────────────────────────────────────
    if "narration" in df.columns:
        df["narration"] = df["narration"].fillna("N/A")
    if "currency" in df.columns:
        df["currency"] = df["currency"].fillna("USD")

    before = len(df)
    subset_drops = [c for c in ["txn_id", "amount"] if c in df.columns]
    if subset_drops:
        df = df.dropna(subset=subset_drops)
    report["rows_dropped"] = before - len(df)
    if report["rows_dropped"] > 0:
        report["warnings"].append(f"Dropped {report['rows_dropped']} rows missing ID/amount")

    before = len(df)
    if "txn_id" in df.columns:
        df = df.drop_duplicates(subset=["txn_id"])
    dups = before - len(df)
    if dups > 0:
        report["warnings"].append(f"Removed {dups} duplicate txn_id rows")

    df = df.reset_index(drop=True)
    report["clean_rows"] = len(df)
    logger.info(f"Cleaned DataFrame: {len(df)} rows | Report: {report}")
    return df, report


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.DEBUG)
    path = sys.argv[1] if len(sys.argv) > 1 else "sample_data.xlsx"
    clean_df, rpt = read_and_validate(path)
    print(clean_df.head())
    print("Report:", rpt)
