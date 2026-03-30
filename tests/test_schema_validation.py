"""
Test 1 — Schema Validation (pipeline.excel_reader)
────────────────────────────────────────────────────
Covers:
  - Rejects files missing required columns
  - Accepts valid file and returns all required columns
  - Coerces txn_ts to datetime
  - Coerces amount to float
  - Fills missing narration with "N/A"
  - Drops rows with missing txn_id
"""

import pandas as pd
import pytest

from pipeline.excel_reader import read_and_validate, REQUIRED_COLUMNS


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_xlsx(tmp_path, df: pd.DataFrame) -> str:
    path = tmp_path / "data.xlsx"
    df.to_excel(path, index=False, engine="openpyxl")
    return str(path)


# ── Tests ─────────────────────────────────────────────────────────────────────

class TestSchemaValidation:

    def test_valid_file_returns_all_columns(self, tmp_xlsx):
        df, report = read_and_validate(tmp_xlsx)
        for col in REQUIRED_COLUMNS:
            assert col in df.columns, f"Missing column after cleaning: {col}"

    def test_missing_column_raises(self, tmp_path, sample_df):
        bad_df = sample_df.drop(columns=["amount"])
        path = _make_xlsx(tmp_path, bad_df)
        with pytest.raises(ValueError, match="Missing required columns"):
            read_and_validate(path)

    def test_txn_ts_coerced_to_datetime(self, tmp_path, sample_df):
        # Store as string
        sample_df["txn_ts"] = sample_df["txn_ts"].astype(str)
        path = _make_xlsx(tmp_path, sample_df)
        df, _ = read_and_validate(path)
        assert pd.api.types.is_datetime64_any_dtype(df["txn_ts"])

    def test_amount_coerced_to_float(self, tmp_path, sample_df):
        sample_df["amount"] = sample_df["amount"].astype(str)
        path = _make_xlsx(tmp_path, sample_df)
        df, _ = read_and_validate(path)
        assert pd.api.types.is_float_dtype(df["amount"])

    def test_missing_narration_filled(self, tmp_path, sample_df):
        sample_df.loc[0, "narration"] = None
        path = _make_xlsx(tmp_path, sample_df)
        df, _ = read_and_validate(path)
        assert df["narration"].isna().sum() == 0
        assert df.loc[0, "narration"] == "N/A"

    def test_missing_txn_id_rows_dropped(self, tmp_path, sample_df):
        sample_df.loc[2, "txn_id"] = None
        path = _make_xlsx(tmp_path, sample_df)
        df, report = read_and_validate(path)
        assert len(df) == len(sample_df) - 1
        assert report["rows_dropped"] >= 1

    def test_duplicate_txn_id_removed(self, tmp_path, sample_df):
        sample_df.loc[5, "txn_id"] = sample_df.loc[0, "txn_id"]
        path = _make_xlsx(tmp_path, sample_df)
        df, _ = read_and_validate(path)
        assert df["txn_id"].is_unique

    def test_nonexistent_file_raises(self):
        with pytest.raises(FileNotFoundError):
            read_and_validate("/nonexistent/path/data.xlsx")

    def test_wrong_extension_raises(self, tmp_path):
        path = tmp_path / "data.txt"
        path.write_text("a,b")
        with pytest.raises(ValueError, match="Expected .xlsx or .csv"):
            read_and_validate(str(path))
