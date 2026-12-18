from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class Task(models.Model):
    STATUS_CHOICES = [
        ("TODO", "To Do"),
        ("IN_PROGRESS", "In Progress"),
        ("IN_REVIEW", "In Review"),
        ("COMPLETED", "Completed"),
    ]

    PRIORITY_CHOICES = [
        ("LOW", "Low"),
        ("MEDIUM", "Medium"),
        ("HIGH", "High"),
        ("URGENT", "Urgent"),
    ]

    # Allowed status moves. Anything not listed here is rejected.
    ALLOWED_TRANSITIONS = {
        "TODO": {"IN_PROGRESS"},
        "IN_PROGRESS": {"TODO", "IN_REVIEW", "COMPLETED"},
        "IN_REVIEW": {"IN_PROGRESS", "COMPLETED"},
        "COMPLETED": {"IN_PROGRESS"},
    }

    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="tasks",
    )
    title = models.CharField(max_length=200)
    # Optional second label (e.g. Title "Bug" + Sub "Login page").
    sub_title = models.CharField(max_length=200, blank=True, default="")
    description = models.TextField(blank=True)

    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_tasks",
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="TODO",
    )
    priority = models.CharField(
        max_length=10,
        choices=PRIORITY_CHOICES,
        default="MEDIUM",
    )
    due_date = models.DateField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    # Clients (customers) see ONLY tasks where this is True. Default False, so
    # internal work is never exposed by accident.
    show_to_client = models.BooleanField(default=False)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_tasks",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.title} ({self.project})"


class TaskOption(models.Model):
    """
    Pick-list entry for the task form's Title / Sub dropdowns (Feature, Bug ...).
    Everyone shares one list; a new value typed in the task form is added
    automatically when the task is saved (see TaskSerializer).
    """

    TITLE = "TITLE"
    SUB = "SUB"
    KIND_CHOICES = [(TITLE, "Title"), (SUB, "Sub title")]

    kind = models.CharField(max_length=5, choices=KIND_CHOICES)
    name = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                "kind", Lower("name"), name="uniq_task_option_kind_name"
            ),
        ]

    def __str__(self):
        return f"{self.kind}: {self.name}"
