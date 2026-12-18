"""
Per-project summary numbers (task counts, open test issues, tracked time) as
correlated sub-queries.

The old version used Count(..., distinct=True) over several JOINs (tasks x
test issues x team members). That multiplies rows - a project with 40 tasks and
30 issues is expanded to 1,200 rows before being counted - and gets slower as
data grows. Sub-queries count each table on its own.
"""
from django.db.models import Count, IntegerField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from .models import ProjectStage


def _count(queryset):
    sub = queryset.order_by().values("project").annotate(n=Count("pk")).values("n")
    return Coalesce(Subquery(sub[:1], output_field=IntegerField()), Value(0))


def with_task_counts(projects, client_visible_only=False):
    """
    Adds total_tasks_n, completed_tasks_n and the stage numbers used for the
    project progress (stages_n, stages_progress_n - see progress.py).
    client_visible_only=True counts only tasks flagged "Show to client".
    """
    from apps.tasks.models import Task

    mine = Task.objects.filter(project=OuterRef("pk"))
    if client_visible_only:
        mine = mine.filter(show_to_client=True)
    stages = ProjectStage.objects.filter(project=OuterRef("pk"))
    stage_sum = (
        stages.order_by()
        .values("project")
        .annotate(total=Sum("progress_percent"))
        .values("total")
    )
    return projects.annotate(
        total_tasks_n=_count(mine),
        completed_tasks_n=_count(mine.filter(status="COMPLETED")),
        stages_n=_count(stages),
        stages_progress_n=Coalesce(
            Subquery(stage_sum[:1], output_field=IntegerField()), Value(0)
        ),
    )


def with_full_summary(projects):
    """Task counts + open test issues + tracked seconds (used by the staff app)."""
    from apps.test_issues.models import TestIssue
    from apps.time_tracking.models import TimeEntry

    tracked = (
        TimeEntry.objects.filter(task__project=OuterRef("pk"), status="STOPPED")
        .order_by()
        .values("task__project")
        .annotate(total=Sum("duration_seconds"))
        .values("total")
    )
    open_issues = TestIssue.objects.filter(project=OuterRef("pk")).exclude(
        status__in=["VERIFIED", "WONT_FIX"]
    )
    return with_task_counts(projects).annotate(
        pending_issues_n=_count(open_issues),
        tracked_n=Coalesce(Subquery(tracked[:1], output_field=IntegerField()), Value(0)),
    )
