"""
C. Pickle Persistence
─────────────────────
- Saves processed_df as versioned pickle: processed_df_<ts>_<uuid>.pkl
- Includes metadata: shape, SHA-256 checksum, created_at timestamp
- Load verifies row count + checksum before returning data
- See README for safe-use considerations
"""

import hashlib
import logging
import pickle
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Tuple

import pandas as pd

logger = logging.getLogger(__name__)

PICKLE_DIR = Path("pickles")


# ─── Internal helpers ─────────────────────────────────────────────────────────

def _checksum(df: pd.DataFrame) -> str:
    """SHA-256 of the DataFrame's row hashes (row-order independent content hash)."""
    raw = pd.util.hash_pandas_object(df, index=True).values.tobytes()
    return hashlib.sha256(raw).hexdigest()


# ─── Public API ───────────────────────────────────────────────────────────────

def save_pickle(df: pd.DataFrame, prefix: str = "processed_df") -> Path:
    """
    Persist DataFrame as a versioned pickle file.

    Filename format: ``processed_df_YYYYMMDD_HHMMSS_<8-hex-uuid>.pkl``

    The pickle envelope contains:
        df          — the cleaned DataFrame
        checksum    — SHA-256 of the content
        shape       — (rows, cols) at save time
        created_at  — ISO-8601 UTC timestamp
    """
    PICKLE_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    uid = str(uuid.uuid4())[:8]
    filepath = PICKLE_DIR / f"{prefix}_{ts}_{uid}.pkl"

    checksum = _checksum(df)
    payload = {
        "df": df,
        "checksum": checksum,
        "shape": df.shape,
        "created_at": datetime.utcnow().isoformat(),
    }

    with open(filepath, "wb") as fh:
        pickle.dump(payload, fh, protocol=pickle.HIGHEST_PROTOCOL)

    logger.info(
        f"Saved pickle: {filepath.name} | rows={len(df)} | checksum={checksum[:16]}…"
    )
    return filepath


def load_pickle(filepath: str) -> Tuple[pd.DataFrame, bool]:
    """
    Load a pickle file and verify its integrity.

    Returns
    -------
    (df, is_valid) — ``is_valid`` is False if row count or checksum mismatch.
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Pickle file not found: {filepath}")

    with open(path, "rb") as fh:
        payload = pickle.load(fh)

    df: pd.DataFrame = payload["df"]
    stored_checksum: str = payload["checksum"]
    stored_shape: tuple = payload["shape"]

    # Verify row count
    if df.shape[0] != stored_shape[0]:
        logger.error(
            f"Row-count mismatch — stored={stored_shape[0]}, actual={df.shape[0]}"
        )
        return df, False

    # Verify checksum
    actual_checksum = _checksum(df)
    if actual_checksum != stored_checksum:
        logger.error(
            f"Checksum mismatch — stored={stored_checksum[:16]}, actual={actual_checksum[:16]}"
        )
        return df, False

    logger.info(f"Pickle verified OK — rows={df.shape[0]} | file={path.name}")
    return df, True


def list_pickles() -> List[Path]:
    """Return all pickle files, newest first."""
    PICKLE_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(PICKLE_DIR.glob("*.pkl"), reverse=True)
