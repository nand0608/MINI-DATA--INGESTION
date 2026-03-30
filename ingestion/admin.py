from django.contrib import admin
from ingestion.models import ProcessedFile


@admin.register(ProcessedFile)
class ProcessedFileAdmin(admin.ModelAdmin):
    list_display = (
        "filename", "status", "clean_rows", "total_amount",
        "unique_accounts", "top_account", "created_at",
    )
    list_filter = ("status",)
    search_fields = ("filename", "file_hash", "top_account")
    readonly_fields = ("file_hash", "created_at", "updated_at")
    ordering = ("-created_at",)
