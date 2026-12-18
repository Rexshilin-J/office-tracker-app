from datetime import timedelta

from django.db.models import Count, DurationField, ExpressionWrapper, F, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.authentication import TokenAuthentication
from apps.accounts.permissions import (
    capability,
    managed_projects,
    managed_tasks,
    managed_time_entries,
    staff_users,
)
from apps.attendance.models import Attendance
from apps.projects.models import Project
from apps.tasks.models import Task
from apps.time_tracking.models import TimeEntry


def get_date_range(request):
    """Reads ?date_from & ?date_to (YYYY-MM-DD). Defaults to the last 30 days."""
    today = timezone.localdate()
    raw_from = request.query_params.get("date_from")
    raw_to = request.query_params.get("date_to")

    date_to = parse_date(raw_to) if raw_to else today
    date_from = parse_date(raw_from) if raw_from else date_to - timedelta(days=29)

    if date_from is None or date_to is None:
        raise ValidationError("Dates must be in YYYY-MM-DD format.")
    if date_from > date_to:
        raise ValidationError("date_from cannot be after date_to.")
    return date_from, date_to


def seconds(value):
    return int(value.total_seconds()) if value else 0


class ReportView(APIView):
    authentication_classes = [TokenAuthentication]


class AttendanceReportBase(ReportView):
    permission_classes = [capability("view_attendance_report")]


class WorkReportBase(ReportView):
    """Project/task/time reports - scoped to the projects the user manages."""

    permission_classes = [capability("view_work_reports")]


class AttendanceReportAPIView(AttendanceReportBase):
    """GET /api/reports/attendance/?date_from=&date_to=&user="""

    def get(self, request):
        date_from, date_to = get_date_range(request)
        records = Attendance.objects.filter(date__range=(date_from, date_to))
        if request.query_params.get("user"):
            records = records.filter(user=request.query_params["user"])

        worked = ExpressionWrapper(
            F("check_out") - F("check_in"), output_field=DurationField()
        )
        rows = (
            records.values("user", "user__username")
            .annotate(
                days_present=Count("id", filter=Q(status="PRESENT")),
                half_days=Count("id", filter=Q(status="HALF_DAY")),
                days_absent=Count("id", filter=Q(status="ABSENT")),
                missing_check_out=Count(
                    "id", filter=Q(check_in__isnull=False, check_out__isnull=True)
                ),
                worked=Sum(worked, filter=Q(check_out__isnull=False)),
            )
            .order_by("user__username")
        )

        return Response(
            {
                "date_from": date_from,
                "date_to": date_to,
                "results": [
                    {
                        "user_id": r["user"],
                        "username": r["user__username"],
                        "days_present": r["days_present"],
                        "half_days": r["half_days"],
                        "days_absent": r["days_absent"],
                        "missing_check_out": r["missing_check_out"],
                        "worked_seconds": seconds(r["worked"]),
                    }
                    for r in rows
                ],
            }
        )


class ProjectReportAPIView(WorkReportBase):
    """GET /api/reports/projects/ -> task progress and tracked time per project."""

    def get(self, request):
        date_from, date_to = get_date_range(request)

        projects = managed_projects(request.user).select_related("client").annotate(
            total_tasks=Count("tasks", distinct=True),
            completed_tasks=Count(
                "tasks", filter=Q(tasks__status="COMPLETED"), distinct=True
            ),
            tracked=Sum(
                "tasks__time_entries__duration_seconds",
                filter=Q(
                    tasks__time_entries__status="STOPPED",
                    tasks__time_entries__date__range=(date_from, date_to),
                ),
            ),
        )

        results = []
        for p in projects:
            progress = (
                round(p.completed_tasks * 100 / p.total_tasks)
                if p.total_tasks
                else 0
            )
            results.append(
                {
                    "project_id": p.id,
                    "name": p.name,
                    "client": p.client.company_name if p.client else None,
                    "status": p.status,
                    "priority": p.priority,
                    "deadline": p.deadline,
                    "total_tasks": p.total_tasks,
                    "completed_tasks": p.completed_tasks,
                    "progress_percent": progress,
                    "tracked_seconds": p.tracked or 0,
                }
            )

        return Response(
            {"date_from": date_from, "date_to": date_to, "results": results}
        )


class TaskReportAPIView(WorkReportBase):
    """GET /api/reports/tasks/ -> counts by status, priority and per employee."""

    def get(self, request):
        tasks = managed_tasks(request.user)
        if request.query_params.get("project"):
            tasks = tasks.filter(project=request.query_params["project"])

        today = timezone.localdate()
        by_status = {s: 0 for s, _ in Task.STATUS_CHOICES}
        for row in tasks.values("status").annotate(n=Count("id")):
            by_status[row["status"]] = row["n"]

        by_priority = {p: 0 for p, _ in Task.PRIORITY_CHOICES}
        for row in tasks.values("priority").annotate(n=Count("id")):
            by_priority[row["priority"]] = row["n"]

        per_employee = (
            tasks.filter(assigned_to__isnull=False)
            .values("assigned_to", "assigned_to__username")
            .annotate(
                total=Count("id"),
                completed=Count("id", filter=Q(status="COMPLETED")),
                overdue=Count(
                    "id", filter=Q(due_date__lt=today) & ~Q(status="COMPLETED")
                ),
            )
            .order_by("assigned_to__username")
        )

        return Response(
            {
                "total": tasks.count(),
                "unassigned": tasks.filter(assigned_to__isnull=True).count(),
                "overdue": tasks.filter(due_date__lt=today)
                .exclude(status="COMPLETED")
                .count(),
                "by_status": by_status,
                "by_priority": by_priority,
                "per_employee": [
                    {
                        "user_id": r["assigned_to"],
                        "username": r["assigned_to__username"],
                        "total": r["total"],
                        "completed": r["completed"],
                        "overdue": r["overdue"],
                    }
                    for r in per_employee
                ],
            }
        )


class WorkTimeReportAPIView(WorkReportBase):
    """GET /api/reports/work-time/?date_from=&date_to=&user=&project="""

    def get(self, request):
        date_from, date_to = get_date_range(request)
        entries = managed_time_entries(request.user).filter(
            status="STOPPED", date__range=(date_from, date_to)
        )
        if request.query_params.get("user"):
            entries = entries.filter(user=request.query_params["user"])
        if request.query_params.get("project"):
            entries = entries.filter(task__project=request.query_params["project"])

        per_user = (
            entries.values("user", "user__username")
            .annotate(total=Sum("duration_seconds"), sessions=Count("id"))
            .order_by("user__username")
        )
        per_task = (
            entries.values("task", "task__title", "task__project__name")
            .annotate(total=Sum("duration_seconds"), sessions=Count("id"))
            .order_by("-total")
        )

        return Response(
            {
                "date_from": date_from,
                "date_to": date_to,
                "total_seconds": entries.aggregate(t=Sum("duration_seconds"))["t"] or 0,
                "per_user": [
                    {
                        "user_id": r["user"],
                        "username": r["user__username"],
                        "total_seconds": r["total"] or 0,
                        "sessions": r["sessions"],
                    }
                    for r in per_user
                ],
                "per_task": [
                    {
                        "task_id": r["task"],
                        "task": r["task__title"],
                        "project": r["task__project__name"],
                        "total_seconds": r["total"] or 0,
                        "sessions": r["sessions"],
                    }
                    for r in per_task
                ],
            }
        )


class DashboardAPIView(ReportView):
    """GET /api/reports/dashboard/ -> one-call summary for the management home screen.

    Every database round trip to a remote Postgres costs real time, so the
    numbers are gathered with a handful of aggregate queries (about 10 in all)
    instead of one query per number (it used to be 27).
    """

    permission_classes = [capability("view_dashboard")]

    def get(self, request):
        today = timezone.localdate()
        now = timezone.now()

        # Admins and clients are not "employees" for attendance numbers.
        staff = staff_users().filter(is_active=True, is_staff=False, is_superuser=False)
        total_employees = staff.count()

        # Today's check-ins: fetched once, counted in Python.
        todays = list(
            Attendance.objects.filter(
                date=today, user__in=staff, check_in__isnull=False
            )
            .select_related("user")
            .order_by("check_in")
        )
        checked_in = len(todays)
        checked_out = sum(1 for a in todays if a.check_out)

        my_projects = managed_projects(request.user)
        tasks = managed_tasks(request.user)
        task_counts = tasks.aggregate(
            total=Count("id"),
            todo=Count("id", filter=Q(status="TODO")),
            in_progress=Count("id", filter=Q(status="IN_PROGRESS")),
            in_review=Count("id", filter=Q(status="IN_REVIEW")),
            completed=Count("id", filter=Q(status="COMPLETED")),
            overdue=Count("id", filter=Q(due_date__lt=today) & ~Q(status="COMPLETED")),
        )
        project_counts = my_projects.aggregate(
            total=Count("id"),
            in_progress=Count("id", filter=Q(status="IN_PROGRESS")),
            completed=Count("id", filter=Q(status="COMPLETED")),
        )

        my_entries = managed_time_entries(request.user)
        today_seconds = (
            my_entries.filter(status="STOPPED", date=today).aggregate(
                t=Sum("duration_seconds")
            )["t"]
            or 0
        )

        # Running/paused timers, whatever day they were started on.
        active_entries = list(
            my_entries.filter(status__in=["RUNNING", "PAUSED"]).select_related(
                "user", "task"
            )
        )

        # Seven-day attendance series (real records only) - one grouped query.
        week_start = today - timedelta(days=6)
        per_day = {
            row["date"]: row["n"]
            for row in Attendance.objects.filter(
                date__range=(week_start, today),
                user__in=staff,
                check_in__isnull=False,
            )
            .values("date")
            .annotate(n=Count("id"))
        }
        weekly_rows = []
        for offset in range(7):
            day = week_start + timedelta(days=offset)
            weekly_rows.append({
                "date": day.isoformat(),
                "label": day.strftime("%a"),
                "present": per_day.get(day, 0),
            })

        # A compact activity feed assembled from the latest attendance and task
        # updates. It deliberately uses existing records; no synthetic events.
        recent_activities = []
        for row in Attendance.objects.filter(user__in=staff).select_related("user").order_by("-updated_at")[:5]:
            action = "checked in" if row.check_in else "attendance updated"
            recent_activities.append({
                "sort_at": row.updated_at,
                "timestamp": timezone.localtime(row.updated_at).strftime("%d %b, %I:%M %p"),
                "message": f"{row.user.username} {action}",
            })
        for row in tasks.order_by("-updated_at")[:5]:
            recent_activities.append({
                "sort_at": row.updated_at,
                "timestamp": timezone.localtime(row.updated_at).strftime("%d %b, %I:%M %p"),
                "message": f"Task updated: {row.title}",
            })
        recent_activities.sort(key=lambda item: item["sort_at"], reverse=True)
        recent_activities = [
            {"timestamp": item["timestamp"], "message": item["message"]}
            for item in recent_activities[:5]
        ]

        return Response(
            {
                "date": today,
                "display_name": request.user.first_name or request.user.username,
                "weekly_attendance": weekly_rows,
                "recent_activities": recent_activities,
                "employees": {
                    "total": total_employees,
                    "checked_in_today": checked_in,
                    "checked_out_today": checked_out,
                    "still_working": checked_in - checked_out,
                    "not_checked_in": max(0, total_employees - checked_in),
                },
                "projects": {
                    "total": project_counts["total"],
                    "in_progress": project_counts["in_progress"],
                    "completed": project_counts["completed"],
                },
                "tasks": {
                    "total": task_counts["total"],
                    "todo": task_counts["todo"],
                    "in_progress": task_counts["in_progress"],
                    "in_review": task_counts["in_review"],
                    "completed": task_counts["completed"],
                    "overdue": task_counts["overdue"],
                },
                "active_timers": len(active_entries),
                "tracked_seconds_today": today_seconds,
                "active_timer_list": [
                    {
                        "username": e.user.username,
                        "task_title": e.task.title,
                        "status": e.status,
                        "elapsed_seconds": e.elapsed_seconds(now),
                    }
                    for e in active_entries
                ],
                "attendance_today": [
                    {
                        "username": a.user.username,
                        "check_in": a.check_in,
                        "check_out": a.check_out,
                    }
                    for a in todays
                ],
            }
        )
