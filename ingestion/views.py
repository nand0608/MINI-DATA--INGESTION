"""
E. Django MVT Views
────────────────────
dashboard  GET /              — latest processed files + key metrics
trigger    GET/POST /trigger/ — submit a file path to run the pipeline
ask_qa     POST /ask/         — LangChain QA on latest analytics
"""

import hashlib
import json
import logging
from pathlib import Path

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from ingestion.models import ProcessedFile

logger = logging.getLogger(__name__)


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _run_pipeline(filepath: str) -> ProcessedFile:
    """Execute the full pipeline and persist a ProcessedFile record."""
    import sys, os  # noqa: E401
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

    from pipeline.excel_reader import read_and_validate
    from pipeline.polars_analytics import run_analytics
    from pipeline.pickle_store import save_pickle
    from pipeline.postgres_store import get_connection, setup_tables, insert_rows
    from pipeline.langchain_qa import build_chain

    file_hash = hashlib.sha256(Path(filepath).resolve().as_posix().encode()).hexdigest()

    # Idempotency: return existing record if already processed
    existing = ProcessedFile.objects.filter(file_hash=file_hash).first()
    if existing and existing.status == ProcessedFile.Status.SUCCESS:
        logger.info(f"File already processed: {filepath}")
        return existing

    record, _ = ProcessedFile.objects.update_or_create(
        file_hash=file_hash,
        defaults={
            "filename": Path(filepath).name,
            "filepath": str(filepath),
            "status": ProcessedFile.Status.PROCESSING,
            "error_message": "",
        },
    )

    try:
        # A. Excel → cleaned DataFrame
        df, report = read_and_validate(filepath)

        # B. Polars analytics
        analytics = run_analytics(df)
        enriched_df = analytics["enriched"]
        daily_df = analytics["daily_totals"]

        # C. Pickle
        pkl_path = save_pickle(enriched_df.to_pandas())

        # D. Postgres (graceful mock if unavailable)
        conn = get_connection()
        setup_tables(conn)
        insert_rows(conn, enriched_df.to_pandas())

        # Compute metrics gracefully (Schema Agnostic)
        total_amount = 0.0
        unique_accounts = 0
        top_account = ""
        daily_snippet = "{}"
        
        try:
            if "amount" in enriched_df.columns:
                total_amount = float(enriched_df["amount"].sum())
            if "account_id" in enriched_df.columns:
                unique_accounts = enriched_df["account_id"].n_unique()
                top = (
                    enriched_df.group_by("account_id")
                    .agg(__import__("polars").col("amount").sum().alias("total"))
                    .sort("total", descending=True)
                    .head(1)
                )
                top_account = str(top["account_id"][0]) if len(top) > 0 else ""
            if len(daily_df) > 0:
                daily_snippet = json.dumps(
                    daily_df.head(5).to_pandas().to_dict(orient="records"), default=str
                )
        except Exception as e:
            logger.warning(f"Could not compute some metrics (likely schema mismatched): {e}")

        record.status = ProcessedFile.Status.SUCCESS
        record.raw_rows = report.get("raw_rows", 0)
        record.clean_rows = report.get("clean_rows", 0)
        record.rows_dropped = report.get("rows_dropped", 0)
        record.total_amount = total_amount
        record.unique_accounts = unique_accounts
        record.top_account = top_account
        record.daily_totals_json = daily_snippet
        record.pickle_path = str(pkl_path)
        record.save()

        logger.info(f"Pipeline SUCCESS: {filepath}")
    except Exception as exc:
        logger.exception(f"Pipeline FAILED: {filepath}: {exc}")
        record.status = ProcessedFile.Status.FAILED
        record.error_message = str(exc)
        record.save()

    return record


# ─── Views ────────────────────────────────────────────────────────────────────

def dashboard(request):
    """GET / — show last 20 processed files with metrics."""
    files = ProcessedFile.objects.all()[:20]
    summary = {
        "total_files": ProcessedFile.objects.count(),
        "success": ProcessedFile.objects.filter(status="SUCCESS").count(),
        "failed": ProcessedFile.objects.filter(status="FAILED").count(),
        "pending": ProcessedFile.objects.filter(status="PENDING").count(),
    }
    return render(
        request,
        "ingestion/dashboard.html",
        {"files": files, "summary": summary},
    )


@require_http_methods(["GET", "POST"])
def trigger(request):
    """GET /trigger/ — form; POST /trigger/ — run pipeline for given file path or uploaded file."""
    if request.method == "POST":
        filepath = request.POST.get("filepath", "").strip()
        uploaded_file = request.FILES.get("upload_file")

        if uploaded_file:
            import os
            from django.core.files.storage import FileSystemStorage
            fs = FileSystemStorage(location="incoming")
            filename = fs.save(uploaded_file.name, uploaded_file)
            filepath = os.path.join(fs.location, filename)
        elif not filepath:
            return render(
                request,
                "ingestion/trigger.html",
                {"error": "Please provide a file path or upload a file."},
            )

        if not Path(filepath).exists():
            return render(
                request,
                "ingestion/trigger.html",
                {"error": f"File not found: {filepath}"},
            )
        record = _run_pipeline(filepath)
        return redirect("/")
    return render(request, "ingestion/trigger.html", {})


@require_http_methods(["POST"])
def ask_qa(request):
    """POST /ask/ — answer a question using the LangChain QA chain."""
    question = request.POST.get("question", "").strip()
    if not question:
        return JsonResponse({"error": "question is required"}, status=400)

    # Use the most recent successful record's analytics (rebuild from pickle)
    latest = ProcessedFile.objects.filter(status="SUCCESS").first()
    if not latest or not latest.pickle_path:
        return JsonResponse({"answer": "No processed data available yet."})

    try:
        from pipeline.pickle_store import load_pickle
        from pipeline.polars_analytics import run_analytics
        from pipeline.langchain_qa import build_chain

        df, valid = load_pickle(latest.pickle_path)
        analytics = run_analytics(df)
        chain = build_chain(analytics)
        answer = chain.invoke(question)
        return JsonResponse({"answer": answer})
    except Exception as exc:
        logger.exception(f"QA chain error: {exc}")
        return JsonResponse({"error": str(exc)}, status=500)

from django.shortcuts import get_object_or_404

@require_http_methods(["GET"])
def view_data(request, record_id):
    """View the first 100 raw rows of a processed file."""
    record = get_object_or_404(ProcessedFile, pk=record_id)
    table_html = "<p>Data not available.</p>"
    if record.pickle_path and Path(record.pickle_path).exists():
        from pipeline.pickle_store import load_pickle
        try:
            df, _ = load_pickle(record.pickle_path)
            table_html = df.head(100).to_html(classes="table", index=False)
        except Exception as exc:
            table_html = f"<p class='error'>Error loading data: {exc}</p>"
    
    return render(request, "ingestion/view_data.html", {
        "record": record,
        "table_html": table_html
    })

@require_http_methods(["POST"])
def delete_record(request, record_id):
    """Delete a ProcessedFile and its associated files."""
    record = get_object_or_404(ProcessedFile, pk=record_id)
    if record.pickle_path and Path(record.pickle_path).exists():
        try:
            Path(record.pickle_path).unlink()
        except:
            pass
    record.delete()
    return redirect("/")

