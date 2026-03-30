"""
Management command: run_pipeline
Usage: python manage.py run_pipeline <path/to/file.xlsx>

Runs the full ingestion pipeline (A-D + H) for a given Excel file
and stores results in the database.
"""

import logging
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Run the full data-ingestion pipeline for a given .xlsx file"

    def add_arguments(self, parser):
        parser.add_argument(
            "filepath",
            type=str,
            help="Path to the .xlsx file to ingest",
        )
        parser.add_argument(
            "--question",
            type=str,
            default="top 5 accounts by 7-day spike",
            help="LangChain QA question to answer after ingestion",
        )

    def handle(self, *args, **options):
        filepath = options["filepath"]
        question = options["question"]

        if not Path(filepath).exists():
            raise CommandError(f"File not found: {filepath}")

        self.stdout.write(self.style.NOTICE(f"Processing: {filepath}"))

        # Import here to avoid circular imports at startup
        from pipeline.excel_reader import read_and_validate
        from pipeline.polars_analytics import run_analytics
        from pipeline.pickle_store import save_pickle, load_pickle
        from pipeline.postgres_store import get_connection, setup_tables, insert_rows
        from pipeline.langchain_qa import build_chain

        # A. Read + validate
        df, report = read_and_validate(filepath)
        self.stdout.write(f"  ✓ Rows: raw={report['raw_rows']}, clean={report['clean_rows']}, dropped={report['rows_dropped']}")
        if report["warnings"]:
            for w in report["warnings"]:
                self.stdout.write(self.style.WARNING(f"  ⚠ {w}"))

        # B. Polars analytics
        analytics = run_analytics(df)
        enriched = analytics["enriched"]
        self.stdout.write(f"  ✓ Analytics: enriched rows={len(enriched)}, daily groups={len(analytics['daily_totals'])}")

        # C. Pickle
        pkl_path = save_pickle(enriched.to_pandas())
        self.stdout.write(f"  ✓ Pickle saved: {pkl_path}")

        # Verify pickle
        loaded_df, valid = load_pickle(str(pkl_path))
        if valid:
            self.stdout.write(f"  ✓ Pickle verified: {len(loaded_df)} rows, checksum OK")
        else:
            self.stdout.write(self.style.ERROR("  ✗ Pickle integrity check FAILED"))

        # D. Postgres
        conn = get_connection()
        if conn:
            setup_tables(conn)
            n = insert_rows(conn, enriched.to_pandas())
            self.stdout.write(f"  ✓ Postgres: inserted {n} rows")
        else:
            self.stdout.write(self.style.WARNING("  ⚠ Postgres not available — skipping DB insert"))

        # H. LangChain QA
        chain = build_chain(analytics)
        answer = chain.invoke(question)
        self.stdout.write(self.style.SUCCESS(f"\n[QA] Q: {question}"))
        self.stdout.write(self.style.SUCCESS(f"[QA] A: {answer}\n"))

        # Save to DB
        from ingestion.views import _run_pipeline
        record = _run_pipeline(filepath)
        self.stdout.write(
            self.style.SUCCESS(
                f"Done. DB record id={record.id}, status={record.status}"
            )
        )
