from django.conf import settings
from django.db import models


class TestIssue(models.Model):
    """
    One finding from testing a project: where it happened (page / section),
    what is wrong today, what should change, and a screenshot.

    The screenshot is stored in the database (base64) instead of a file because
    Render's disk is wiped on every deploy - files saved there would vanish.
    """

    STATUS_CHOICES = [
        ("OPEN", "Open"),
        ("IN_PROGRESS", "In Progress"),
        ("FIXED", "Fixed - Ready to Retest"),
        ("VERIFIED", "Verified"),
        ("WONT_FIX", "Won't Fix"),
    ]

    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="test_issues",
    )
    page = models.CharField(max_length=200)
    section = models.CharField(max_length=200, blank=True)
    current_behavior = models.TextField()
    requested_change = models.TextField()
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default="OPEN")

    screenshot_data = models.TextField(blank=True, default="")  # base64, no prefix
    screenshot_mime = models.CharField(max_length=40, blank=True, default="")

    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="reported_test_issues",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["project", "status"])]

    def __str__(self):
        return f"{self.project_id}: {self.page} / {self.section}"
