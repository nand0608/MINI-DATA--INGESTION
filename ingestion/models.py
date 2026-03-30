"""
Django models for the ingestion app.

ProcessedFile — tracks every file that has passed through the pipeline,
                storing key metrics and the path to the versioned pickle.
"""

from django.db import models


class ProcessedFile(models.Model):
    """Record of a file that has been ingested and processed."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PROCESSING = "PROCESSING", "Processing"
        SUCCESS = "SUCCESS", "Success"
        FAILED = "FAILED", "Failed"

    # Source file info
    filename = models.CharField(max_length=512)
    filepath = models.TextField()
    file_hash = models.CharField(max_length=64, unique=True, db_index=True)

    # Pipeline results
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    raw_rows = models.IntegerField(null=True, blank=True)
    clean_rows = models.IntegerField(null=True, blank=True)
    rows_dropped = models.IntegerField(default=0)

    # Analytics highlights
    total_amount = models.DecimalField(
        max_digits=20, decimal_places=4, null=True, blank=True
    )
    unique_accounts = models.IntegerField(null=True, blank=True)
    daily_totals_json = models.TextField(blank=True, default="")  # JSON snippet
    top_account = models.CharField(max_length=128, blank=True)

    # Persistence
    pickle_path = models.CharField(max_length=512, blank=True)

    # Errors
    error_message = models.TextField(blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Processed File"
        verbose_name_plural = "Processed Files"

    def __str__(self) -> str:
        return f"{self.filename} [{self.status}] @ {self.created_at:%Y-%m-%d %H:%M}"
