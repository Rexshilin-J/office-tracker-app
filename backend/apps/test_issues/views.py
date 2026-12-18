import base64

from django.db.models import BooleanField, Case, Value, When
from django.http import HttpResponse
from rest_framework import generics
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated

from apps.accounts.authentication import TokenAuthentication
from apps.accounts.permissions import can, managed_projects, visible_projects
from apps.notifications.signals import notify

from .models import TestIssue
from .serializers import TestIssueSerializer


def visible_issues(user, with_image=False):
    """Issues of every project the user can see (Admin: all, others: their team).

    A screenshot is stored in the row as base64 text (up to ~2.7 MB each). Lists
    and detail screens only need to know WHETHER there is one, so by default the
    image column is not read from the database at all; `has_shot` is computed
    by the database instead. Pass with_image=True to load the picture itself.
    """
    qs = TestIssue.objects.filter(project__in=visible_projects(user)).select_related(
        "project", "reported_by"
    )
    if with_image:
        return qs
    return qs.defer("screenshot_data").annotate(
        has_shot=Case(
            When(screenshot_data="", then=Value(False)),
            default=Value(True),
            output_field=BooleanField(),
        )
    )


def team_ids(project):
    """Everyone who should hear about a project's issues: team, manager, creator."""
    ids = set(project.team_members.values_list("pk", flat=True))
    for extra in (project.project_manager_id, project.created_by_id):
        if extra:
            ids.add(extra)
    return ids


class TestIssueListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = TestIssueSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = visible_issues(self.request.user)
        params = self.request.query_params
        if params.get("project"):
            qs = qs.filter(project_id=params["project"])
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        return qs

    def perform_create(self, serializer):
        user = self.request.user
        project = serializer.validated_data["project"]
        # Anyone on the project's team (and the Admin) can log test findings.
        if not visible_projects(user).filter(pk=project.pk).exists():
            raise PermissionDenied("Only this project's team can add test issues.")
        issue = serializer.save(reported_by=user)
        notify(
            team_ids(project) - {user.pk},
            "PROJECT",
            "New test issue",
            f"{project.name}: {issue.page}"
            + (f" / {issue.section}" if issue.section else ""),
            project=project,
        )


class TestIssueDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = TestIssueSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return visible_issues(self.request.user)

    def _can_manage(self, issue):
        return (
            can(self.request.user, "manage_work")
            and managed_projects(self.request.user)
            .filter(pk=issue.project_id)
            .exists()
        )

    def update(self, request, *args, **kwargs):
        # Every project team member may edit an issue or change its status
        # (get_queryset already limits issues to the user's own projects).
        issue = self.get_object()
        old_status = issue.status
        response = super().update(request, *args, **kwargs)
        issue.refresh_from_db()
        if issue.status != old_status and issue.reported_by_id != request.user.pk:
            notify(
                [issue.reported_by_id],
                "PROJECT",
                "Test issue updated",
                f"{issue.project.name}: {issue.page} is now "
                f"{issue.get_status_display()}",
                project=issue.project,
            )
        return response

    def destroy(self, request, *args, **kwargs):
        issue = self.get_object()
        # Delete: the Admin / project manager, or whoever reported the issue.
        if not (self._can_manage(issue) or issue.reported_by_id == request.user.pk):
            raise PermissionDenied(
                "Only the Admin, project manager or the person who reported "
                "this issue can delete it."
            )
        return super().destroy(request, *args, **kwargs)


class TestIssueScreenshotAPIView(generics.GenericAPIView):
    """Returns the raw image so the app can show it (needs the login token)."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return visible_issues(self.request.user, with_image=True)

    def get(self, request, pk):
        issue = self.get_queryset().filter(pk=pk).first()
        if issue is None or not issue.screenshot_data:
            raise NotFound("No screenshot.")
        response = HttpResponse(
            base64.b64decode(issue.screenshot_data),
            content_type=issue.screenshot_mime or "image/png",
        )
        response["Cache-Control"] = "private, max-age=3600"
        return response
