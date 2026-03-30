"""
F. FTP / SFTP File Listener
────────────────────────────
Polls a remote FTP or SFTP directory (or a local folder) for new .xlsx files,
then triggers the processing callback.

Idempotency
  Processed file fingerprints are stored in ``processed_files.json``.
  A file is re-processed ONLY if it has never been seen before.

Configuration (via env vars / .env)
  FTP_HOST, FTP_PORT, FTP_USER, FTP_PASS, FTP_DIR
  SFTP_MODE      = true|false  (default false)
  WATCH_DIR      = local folder when FTP_HOST is empty (default "watch_dir")
  POLL_INTERVAL  = seconds between polls (default 10)
  INCOMING_DIR   = where downloaded files are stored (default "incoming")
"""

import hashlib
import json
import logging
import os
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Set

logger = logging.getLogger(__name__)

# ── Configuration ────────────────────────────────────────────────────────────
FTP_HOST = os.getenv("FTP_HOST", "")
FTP_PORT = int(os.getenv("FTP_PORT", 21))
FTP_USER = os.getenv("FTP_USER", "")
FTP_PASS = os.getenv("FTP_PASS", "")
FTP_DIR = os.getenv("FTP_DIR", "/uploads")
SFTP_MODE = os.getenv("SFTP_MODE", "false").lower() == "true"
WATCH_DIR = Path(os.getenv("WATCH_DIR", "watch_dir"))
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", 10))
INCOMING_DIR = Path(os.getenv("INCOMING_DIR", "incoming"))

PROCESSED_DB = Path("processed_files.json")


# ── Idempotency helpers ───────────────────────────────────────────────────────

def _file_key(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def _load_processed() -> Set[str]:
    if PROCESSED_DB.exists():
        data = json.loads(PROCESSED_DB.read_text())
        return set(data.get("files", []))
    return set()


def _save_processed(processed: Set[str]) -> None:
    PROCESSED_DB.write_text(
        json.dumps(
            {"files": list(processed), "updated_at": datetime.utcnow().isoformat()},
            indent=2,
        )
    )


# ── Watcher implementations ───────────────────────────────────────────────────

class LocalWatcher:
    """Watches a local directory for new .xlsx files."""

    def __init__(self, watch_dir: Path) -> None:
        self.watch_dir = watch_dir
        self.watch_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"LocalWatcher → {watch_dir.resolve()}")

    def list_new(self, processed: Set[str]):
        for fp in list(self.watch_dir.glob("*.xlsx")) + list(self.watch_dir.glob("*.csv")):
            key = _file_key(str(fp.resolve()))
            if key not in processed:
                yield fp, key

    def acquire(self, filepath: Path, dest_dir: Path) -> Path:
        dest = dest_dir / filepath.name
        shutil.copy2(filepath, dest)
        return dest


class FTPWatcher:
    """Polls a remote FTP server."""

    def __init__(self) -> None:
        import ftplib

        self.ftp = ftplib.FTP()
        self.ftp.connect(FTP_HOST, FTP_PORT, timeout=30)
        self.ftp.login(FTP_USER, FTP_PASS)
        self.ftp.cwd(FTP_DIR)
        logger.info(f"FTPWatcher → ftp://{FTP_HOST}:{FTP_PORT}{FTP_DIR}")

    def list_new(self, processed: Set[str]):
        for name in self.ftp.nlst():
            if name.endswith(".xlsx") or name.endswith(".csv"):
                key = _file_key(name)
                if key not in processed:
                    yield name, key

    def acquire(self, name: str, dest_dir: Path) -> Path:
        dest = dest_dir / name
        with open(dest, "wb") as fh:
            self.ftp.retrbinary(f"RETR {name}", fh.write)
        return dest


class SFTPWatcher:
    """Polls a remote SFTP server (via Paramiko)."""

    def __init__(self) -> None:
        import paramiko

        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self.client.connect(
            FTP_HOST, port=FTP_PORT, username=FTP_USER, password=FTP_PASS, timeout=30
        )
        self.sftp = self.client.open_sftp()
        self.sftp.chdir(FTP_DIR)
        logger.info(f"SFTPWatcher → sftp://{FTP_HOST}:{FTP_PORT}{FTP_DIR}")

    def list_new(self, processed: Set[str]):
        for attr in self.sftp.listdir_attr():
            if attr.filename.endswith(".xlsx") or attr.filename.endswith(".csv"):
                key = _file_key(attr.filename)
                if key not in processed:
                    yield attr.filename, key

    def acquire(self, name: str, dest_dir: Path) -> Path:
        dest = dest_dir / name
        self.sftp.get(name, str(dest))
        return dest


# ── Main loop ─────────────────────────────────────────────────────────────────

def run_listener(callback: Callable[[str], None]) -> None:
    """
    Start the polling loop.

    callback — called with the local path of each new .xlsx file.
    """
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    processed = _load_processed()

    if FTP_HOST:
        watcher = SFTPWatcher() if SFTP_MODE else FTPWatcher()
    else:
        watcher = LocalWatcher(WATCH_DIR)

    logger.info(
        f"Listener started | mode={'SFTP' if SFTP_MODE else ('FTP' if FTP_HOST else 'local')}"
        f" | poll={POLL_INTERVAL}s | already_processed={len(processed)}"
    )

    while True:
        try:
            for item, key in watcher.list_new(processed):
                logger.info(f"New file detected: {item}")
                dest = watcher.acquire(item, INCOMING_DIR)
                try:
                    callback(str(dest))
                    processed.add(key)
                    _save_processed(processed)
                    logger.info(f"Processed and registered: {dest.name}")
                except Exception as exc:
                    logger.error(f"Pipeline failed for {dest.name}: {exc}")
        except KeyboardInterrupt:
            logger.info("Listener stopped.")
            break
        except Exception as exc:
            logger.error(f"Listener poll error: {exc}. Retry in {POLL_INTERVAL}s…")

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    import sys
    import logging as lg

    lg.basicConfig(level=logging.INFO)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

    from pipeline.excel_reader import read_and_validate
    from pipeline.polars_analytics import run_analytics
    from pipeline.pickle_store import save_pickle

    def pipeline_callback(filepath: str) -> None:
        df, _ = read_and_validate(filepath)
        analytics = run_analytics(df)
        save_pickle(analytics["enriched"].to_pandas())
        logger.info(f"Pipeline done for {filepath}")

    run_listener(pipeline_callback)
