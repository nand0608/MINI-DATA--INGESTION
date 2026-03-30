"""
Test 3 — Idempotency
──────────────────────
Covers:
  A. Listener idempotency: same file processed only once
  B. Pickle save + load round-trip: checksum integrity
  C. Postgres insert idempotency: re-inserting same rows does not raise
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from pipeline.pickle_store import save_pickle, load_pickle


# ── A. Listener idempotency ───────────────────────────────────────────────────

class TestListenerIdempotency:

    def test_same_file_not_reprocessed(self, tmp_path, monkeypatch):
        """
        Simulate two poll cycles with the same .xlsx file.
        The callback should be called exactly ONCE.
        """
        # Create a dummy .xlsx in watch_dir
        watch = tmp_path / "watch"
        watch.mkdir()
        xls = watch / "test.xlsx"

        import pandas as pd

        pd.DataFrame({"a": [1]}).to_excel(xls, index=False, engine="openpyxl")

        # Patch env vars
        monkeypatch.setenv("WATCH_DIR", str(watch))
        monkeypatch.setenv("FTP_HOST", "")
        monkeypatch.setenv("POLL_INTERVAL", "1")

        # Override the processed-files DB path to tmp
        import listener.ftp_listener as ftp_mod

        monkeypatch.setattr(ftp_mod, "PROCESSED_DB", tmp_path / "processed_files.json")
        monkeypatch.setattr(ftp_mod, "WATCH_DIR", watch)
        monkeypatch.setattr(ftp_mod, "INCOMING_DIR", tmp_path / "incoming")
        (tmp_path / "incoming").mkdir()

        call_count = 0

        def fake_callback(path):
            nonlocal call_count
            call_count += 1

        # Simulate two iterations manually
        processed = ftp_mod._load_processed()
        watcher = ftp_mod.LocalWatcher(watch)

        for _ in range(2):  # two poll rounds
            for fp, key in watcher.list_new(processed):
                fake_callback(str(fp))
                processed.add(key)
                ftp_mod._save_processed(processed)

        assert call_count == 1, f"Expected 1 callback, got {call_count}"


# ── B. Pickle round-trip integrity ───────────────────────────────────────────

class TestPickleIntegrity:

    def test_save_and_load_valid(self, sample_df, tmp_path, monkeypatch):
        import pipeline.pickle_store as ps

        monkeypatch.setattr(ps, "PICKLE_DIR", tmp_path / "pickles")
        pkl = save_pickle(sample_df)
        df2, valid = load_pickle(str(pkl))
        assert valid
        assert len(df2) == len(sample_df)

    def test_tampered_pickle_fails_checksum(self, sample_df, tmp_path, monkeypatch):
        import pickle
        import pipeline.pickle_store as ps

        monkeypatch.setattr(ps, "PICKLE_DIR", tmp_path / "pickles")
        pkl = save_pickle(sample_df)

        # Tamper with the stored checksum
        with open(pkl, "rb") as f:
            payload = pickle.load(f)
        payload["checksum"] = "deadbeef" * 8
        with open(pkl, "wb") as f:
            pickle.dump(payload, f)

        _, valid = load_pickle(str(pkl))
        assert not valid

    def test_missing_pickle_raises(self):
        with pytest.raises(FileNotFoundError):
            load_pickle("/nonexistent/pickle.pkl")


# ── C. Postgres insert idempotency (mock mode) ────────────────────────────────

class TestPostgresIdempotency:

    def test_insert_rows_mock_no_error(self, sample_df):
        """insert_rows with conn=None (mock) must return row count without error."""
        from pipeline.postgres_store import insert_rows

        count = insert_rows(None, sample_df)
        assert count == len(sample_df)

    def test_similarity_search_mock_returns_list(self):
        from pipeline.postgres_store import similarity_search

        result = similarity_search(None, "refund payment")
        assert isinstance(result, list)
        assert len(result) > 0
