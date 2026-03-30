"""
pytest configuration + shared fixtures.
"""
import os
import sys
from pathlib import Path

import pytest

# Make sure project root is on sys.path so `pipeline` is importable
ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

# Set Django settings for pytest-django (optional DB tests)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "data_ingestion.settings")


@pytest.fixture()
def sample_df():
    """Minimal valid transaction DataFrame."""
    import pandas as pd
    from datetime import datetime

    return pd.DataFrame(
        {
            "txn_id": [f"TXN{i:04d}" for i in range(10)],
            "account_id": [f"ACC{i % 3:02d}" for i in range(10)],
            "txn_ts": pd.date_range("2024-01-01", periods=10, freq="D"),
            "amount": [100.0 * (i + 1) for i in range(10)],
            "currency": ["USD"] * 10,
            "narration": [f"Payment {i}" for i in range(10)],
        }
    )


@pytest.fixture()
def tmp_xlsx(tmp_path, sample_df):
    """Write sample_df to a temporary .xlsx file."""
    import openpyxl  # noqa: F401

    path = tmp_path / "test_data.xlsx"
    sample_df.to_excel(path, index=False, engine="openpyxl")
    return str(path)
