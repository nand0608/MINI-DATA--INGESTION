#!/usr/bin/env bash
# =============================================================================
# G. setup_and_run.sh
# Full setup + run script for the Data Ingestion Service
#
# Usage:
#   bash scripts/setup_and_run.sh [--server-only] [--listener-only] [--tests]
#
# Operational tasks included:
#   - Archive processed pickle files older than 7 days
#   - Rotate logs > 50MB
#   - Health-check endpoint ping
# =============================================================================

set -euo pipefail

# ─── Config ───────────────────────────────────────────────────────────────────
VENV_DIR=".venv"
LOG_DIR="logs"
PICKLE_DIR="pickles"
ARCHIVE_DIR="archive"
LOG_MAX_MB=50
DAYS_TO_ARCHIVE=7
SERVER_HOST="127.0.0.1"
SERVER_PORT="8000"
PYTHON="python"

# Detect Python 3
if command -v python3 &>/dev/null; then PYTHON="python3"; fi

echo "============================================================"
echo " Data Ingestion Service — Setup & Run"
echo "============================================================"

# ── Parse args ────────────────────────────────────────────────────────────────
SERVER_ONLY=false
LISTENER_ONLY=false
RUN_TESTS=false

for arg in "$@"; do
  case $arg in
    --server-only)   SERVER_ONLY=true  ;;
    --listener-only) LISTENER_ONLY=true ;;
    --tests)         RUN_TESTS=true    ;;
  esac
done

# ── 1. Create virtual environment ─────────────────────────────────────────────
if [ ! -d "$VENV_DIR" ]; then
  echo "[1/7] Creating virtual environment…"
  $PYTHON -m venv "$VENV_DIR"
else
  echo "[1/7] Virtual environment already exists ✓"
fi

# Activate venv
if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "win32" || "$OS" == "Windows_NT" ]]; then
  # Windows
  source "$VENV_DIR/Scripts/activate" 2>/dev/null || . "$VENV_DIR/Scripts/activate"
else
  source "$VENV_DIR/bin/activate"
fi

# ── 2. Install dependencies ───────────────────────────────────────────────────
echo "[2/7] Installing Python dependencies…"
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt
echo "       Dependencies installed ✓"

# ── 3. Create .env if missing ────────────────────────────────────────────────
if [ ! -f ".env" ]; then
  echo "[3/7] Creating .env from .env.example…"
  cp .env.example .env
  echo "       ⚠  Edit .env before production use"
else
  echo "[3/7] .env exists ✓"
fi

# ── 4. Create directories ─────────────────────────────────────────────────────
echo "[4/7] Ensuring required directories exist…"
mkdir -p "$LOG_DIR" "$PICKLE_DIR" "$ARCHIVE_DIR" watch_dir incoming
echo "       Directories ready ✓"

# ── 5. Run migrations ─────────────────────────────────────────────────────────
echo "[5/7] Running Django migrations…"
$PYTHON manage.py migrate --run-syncdb 2>&1 | tail -5
echo "       Migrations applied ✓"

# ── 6. Generate synthetic data ────────────────────────────────────────────────
if [ ! -f "sample_data.xlsx" ]; then
  echo "[6/7] Generating synthetic sample_data.xlsx…"
  $PYTHON synthetic/generate_data.py
else
  echo "[6/7] sample_data.xlsx already exists ✓"
fi

# ── 7. Operational tasks ──────────────────────────────────────────────────────
echo "[7/7] Running operational maintenance tasks…"

# (a) Archive old pickle files
MOVED=0
if [ -d "$PICKLE_DIR" ]; then
  while IFS= read -r -d '' pkl; do
    mv "$pkl" "$ARCHIVE_DIR/"
    MOVED=$((MOVED + 1))
  done < <(find "$PICKLE_DIR" -name "*.pkl" -mtime "+$DAYS_TO_ARCHIVE" -print0 2>/dev/null || true)
  echo "       Archived $MOVED pickle(s) older than $DAYS_TO_ARCHIVE days → $ARCHIVE_DIR/"
fi

# (b) Rotate logs > LOG_MAX_MB
if [ -f "$LOG_DIR/app.log" ]; then
  LOG_SIZE_MB=$(( $(wc -c < "$LOG_DIR/app.log") / 1048576 ))
  if [ "$LOG_SIZE_MB" -ge "$LOG_MAX_MB" ]; then
    TS=$(date +%Y%m%d_%H%M%S)
    mv "$LOG_DIR/app.log" "$LOG_DIR/app_$TS.log.bak"
    echo "       Log rotated → app_$TS.log.bak (was ${LOG_SIZE_MB}MB)"
  else
    echo "       Log OK (${LOG_SIZE_MB}MB < ${LOG_MAX_MB}MB threshold)"
  fi
fi

# ── Run tests if requested ────────────────────────────────────────────────────
if [ "$RUN_TESTS" = true ]; then
  echo ""
  echo "============================================================"
  echo " Running Test Suite"
  echo "============================================================"
  $PYTHON -m pytest tests/ -v --tb=short
  echo ""
fi

echo ""
echo "============================================================"
echo " Starting Services"
echo "============================================================"

# ── Start Django server ───────────────────────────────────────────────────────
if [ "$LISTENER_ONLY" = false ]; then
  echo "Starting Django dev server at http://$SERVER_HOST:$SERVER_PORT"
  $PYTHON manage.py runserver "$SERVER_HOST:$SERVER_PORT" &
  DJANGO_PID=$!
  echo "Django PID: $DJANGO_PID"
  sleep 2
fi

# ── Start listener ────────────────────────────────────────────────────────────
if [ "$SERVER_ONLY" = false ]; then
  echo "Starting FTP/SFTP listener (watching: watch_dir/ for local mode)…"
  $PYTHON listener/ftp_listener.py &
  LISTENER_PID=$!
  echo "Listener PID: $LISTENER_PID"
fi

# ── Health check ──────────────────────────────────────────────────────────────
if [ "$LISTENER_ONLY" = false ]; then
  sleep 3
  echo ""
  echo "Health check → http://$SERVER_HOST:$SERVER_PORT/"
  if command -v curl &>/dev/null; then
    STATUS=$(curl -s -o /dev/null -w "%{http_code}" "http://$SERVER_HOST:$SERVER_PORT/" || echo "000")
    echo "HTTP status: $STATUS"
    if [ "$STATUS" == "200" ]; then
      echo "✓ Server is UP"
    else
      echo "⚠ Server returned $STATUS — check logs/$LOG_DIR/app.log"
    fi
  else
    echo "(curl not available — skip health check)"
  fi
fi

echo ""
echo "============================================================"
echo " All services running. Press Ctrl+C to stop."
echo ""
echo " Endpoints:"
echo "   Dashboard  → http://$SERVER_HOST:$SERVER_PORT/"
echo "   Trigger    → http://$SERVER_HOST:$SERVER_PORT/trigger/"
echo "   Admin      → http://$SERVER_HOST:$SERVER_PORT/admin/"
echo ""
echo " Quick demo:"
echo "   python manage.py run_pipeline sample_data.xlsx"
echo "============================================================"

# Wait for background jobs
wait
