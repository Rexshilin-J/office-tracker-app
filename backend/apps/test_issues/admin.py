from django.contrib import admin

from .models import TestIssue


@admin.register(TestIssue)
class TestIssueAdmin(admin.ModelAdmin):
    list_display = ("project", "page", "section", "status", "reported_by", "created_at")
    list_filter = ("status", "project")
    search_fields = ("page", "section", "current_behavior", "requested_change")
    exclude = ("screenshot_data",)
