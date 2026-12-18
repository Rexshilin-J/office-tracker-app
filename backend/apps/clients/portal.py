"""
Read-only customer portal: /api/client-portal/...

A client login (see ClientAccount) sees ONLY the projects of its own company:
the process (stages), milestones and tasks that staff flagged "Show to client".
Internal details are left out on purpose: hidden tasks, task descriptions, who
a task is assigned to, tracked hours, test-issue screenshots, expenses.
Everything here is scoped by `request.user.client_account.client`, so one
client can never read another client's data (other ids simply answer 404).
"""
from datetime import timedelta

from django.db.models import Count
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.authentication import TokenAuthentication
from apps.accounts.permissions import capability
from apps.projects import progress
from apps.projects.models import Project, ProjectMilestone, ProjectStage
from apps.projects.queries import with_task_counts
from apps.tasks.models import Task


def _project_row(p, today):
    total = getattr(p, "total_tasks_n", 0) or 0
    done = getattr(p, "completed_tasks_n", 0) or 0
    manager = p.project_manager
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "status": p.status,
        "priority": p.priority,
        "start_date": p.start_date,
        "deadline": p.deadline,
        "is_overdue": bool(
            p.deadline and p.deadline < today and p.status not in ("COMPLETED", "CANCELLED")
        ),
        # task numbers count only tasks shared with the client
        "total_tasks": total,
        "completed_tasks": done,
        "stage_count": getattr(p, "stages_n", 0) or 0,
        "progress_percent": progress.percent(
            getattr(p, "stages_n", 0) or 0,
            getattr(p, "stages_progress_n", 0) or 0,
            done,
            total,
        ),
        "project_manager_name": (
            (manager.get_full_name() or manager.username) if manager else None
        ),
        "updated_at": p.updated_at,
    }


class ClientPortalBase(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [capability("client_portal")]

    def my_client(self, request):
        return request.user.client_account.client

    def projects(self, request):
        return with_task_counts(
            Project.objects.filter(client=self.my_client(request)).select_related(
                "project_manager"
            ),
            client_visible_only=True,
        )


def _milestone_row(m, today):
    return {
        "id": m.id,
        "project_id": m.project_id,
        "project_name": m.project.name,
        "title": m.title,
        "description": m.description,
        "target_date": m.target_date,
        "completed_date": m.completed_date,
        "status": m.status,
        "stage_id": m.stage_id,
        "stage_name": m.stage.name if m.stage else None,
        "is_overdue": bool(
            m.target_date and m.status != "COMPLETED" and m.target_date < today
        ),
    }


def _stage_row(st):
    return {
        "id": st.id,
        "name": st.name,
        "description": st.description,
        "position": st.position,
        "start_date": st.start_date,
        "expected_end_date": st.expected_end_date,
        "actual_end_date": st.actual_end_date,
        "status": st.status,
        "progress_percent": st.progress_percent,
        "client_update": st.client_update,
        "updated_at": st.updated_at,
    }


def _dashboard_extras(client, today):
    """
    Extra numbers for the client dashboard (task mix, deadlines, recent
    progress). Only counts / titles / dates - never who a task is assigned to,
    descriptions or tracked hours. Scoped to this client's own projects.
    """
    tasks = Task.objects.filter(project__client=client, show_to_client=True)

    # One query for the task-status mix.
    mix = {"todo": 0, "in_progress": 0, "in_review": 0, "completed": 0}
    for row in tasks.order_by().values("status").annotate(n=Count("pk")):
        mix[row["status"].lower()] = row["n"]

    open_tasks = tasks.exclude(status="COMPLETED")
    overdue_n = open_tasks.filter(due_date__lt=today).count()

    def _task_row(t):
        return {
            "id": t["id"],
            "title": t["title"],
            "sub_title": t["sub_title"],
            "project_id": t["project_id"],
            "project_name": t["project__name"],
            "status": t["status"],
            "due_date": t["due_date"],
            "completed_at": t["completed_at"],
            "is_overdue": bool(
                t["due_date"] and t["due_date"] < today and t["status"] != "COMPLETED"
            ),
        }

    fields = (
        "id", "title", "sub_title", "project_id", "project__name",
        "status", "due_date", "completed_at",
    )
    upcoming = [
        _task_row(t)
        for t in open_tasks.filter(due_date__isnull=False)
        .order_by("due_date", "id")
        .values(*fields)[:6]
    ]
    recent_done = [
        _task_row(t)
        for t in tasks.filter(status="COMPLETED", completed_at__isnull=False)
        .order_by("-completed_at", "-id")
        .values(*fields)[:5]
    ]

    # Tasks completed per week, last 6 weeks (oldest first, current week last).
    week_start = today - timedelta(days=today.weekday())
    first = week_start - timedelta(weeks=5)
    buckets = [first + timedelta(weeks=i) for i in range(6)]
    counts = {b: 0 for b in buckets}
    done_dates = tasks.filter(
        status="COMPLETED", completed_at__date__gte=first
    ).values_list("completed_at", flat=True)
    for stamp in done_dates:
        d = timezone.localtime(stamp).date() if timezone.is_aware(stamp) else stamp.date()
        monday = d - timedelta(days=d.weekday())
        if monday in counts:
            counts[monday] += 1
    weekly = [
        {"week_start": b, "label": f"{b.day} {b.strftime('%b')}", "completed": counts[b]}
        for b in buckets
    ]
    milestones = [
        _milestone_row(m, today)
        for m in ProjectMilestone.objects.filter(
            project__client=client, show_to_client=True
        )
        .exclude(status="COMPLETED")
        .exclude(project__status__in=("COMPLETED", "CANCELLED"))
        .select_related("project", "stage")
        .order_by("target_date", "id")[:6]
    ]
    return {
        "upcoming_milestones": milestones,
        "task_status": mix,
        "tasks_overdue": overdue_n,
        "upcoming_tasks": upcoming,
        "recent_completed": recent_done,
        "weekly_completed": weekly,
    }


class ClientOverviewAPIView(ClientPortalBase):
    """GET /api/client-portal/overview/ - company + every project, in one call."""

    def get(self, request):
        client = self.my_client(request)
        today = timezone.localdate()
        rows = [_project_row(p, today) for p in self.projects(request)]

        active = [r for r in rows if r["status"] not in ("COMPLETED", "CANCELLED")]
        counted = [r for r in rows if r["status"] != "CANCELLED"]
        tasks_total = sum(r["total_tasks"] for r in rows)
        tasks_done = sum(r["completed_tasks"] for r in rows)

        by_status = {}
        for r in rows:
            key = r["status"].lower()
            by_status[key] = by_status.get(key, 0) + 1

        extras = _dashboard_extras(client, today)
        upcoming_projects = sorted(
            (r for r in active if r["deadline"]), key=lambda r: r["deadline"]
        )[:5]
        for r in upcoming_projects:
            r["days_left"] = (r["deadline"] - today).days

        return Response(
            {
                "client": {
                    "id": client.id,
                    "company_name": client.company_name,
                    "contact_person": client.contact_person,
                    "email": client.email,
                    "phone": client.phone,
                },
                "summary": {
                    "projects": len(rows),
                    "active": len(active),
                    "completed": sum(1 for r in rows if r["status"] == "COMPLETED"),
                    "overdue": sum(1 for r in rows if r["is_overdue"]),
                    "tasks_total": tasks_total,
                    "tasks_completed": tasks_done,
                    "tasks_overdue": extras["tasks_overdue"],
                    # average of the projects' own progress (stages first)
                    "progress_percent": (
                        round(
                            sum(r["progress_percent"] for r in counted)
                            / len(counted)
                        )
                        if counted
                        else 0
                    ),
                },
                "project_status": by_status,
                "task_status": extras["task_status"],
                "weekly_completed": extras["weekly_completed"],
                "upcoming_milestones": extras["upcoming_milestones"],
                "upcoming_tasks": extras["upcoming_tasks"],
                "recent_completed": extras["recent_completed"],
                "upcoming_deadlines": [
                    {
                        "id": r["id"],
                        "name": r["name"],
                        "deadline": r["deadline"],
                        "days_left": r["days_left"],
                        "progress_percent": r["progress_percent"],
                        "status": r["status"],
                    }
                    for r in upcoming_projects
                ],
                "projects": rows,
            }
        )


class ClientProjectDetailAPIView(ClientPortalBase):
    """
    GET /api/client-portal/projects/<id>/ - one project: its process (stages),
    the milestones and the tasks that were shared with the client.
    """

    def get(self, request, pk):
        project = get_object_or_404(self.projects(request), pk=pk)
        today = timezone.localdate()
        tasks = list(
            Task.objects.filter(project=project, show_to_client=True)
            .order_by("status", "due_date", "id")
            .values(
                "id",
                "title",
                "sub_title",
                "status",
                "priority",
                "due_date",
                "completed_at",
            )
        )
        data = _project_row(project, today)
        data["tasks"] = tasks
        data["stages"] = [
            _stage_row(st) for st in ProjectStage.objects.filter(project=project)
        ]
        data["milestones"] = [
            _milestone_row(m, today)
            for m in ProjectMilestone.objects.filter(
                project=project, show_to_client=True
            ).select_related("project", "stage")
        ]
        return Response(data)
