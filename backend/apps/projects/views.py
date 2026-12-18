
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from apps.accounts.authentication import TokenAuthentication
from apps.accounts.permissions import (
    MANAGER,
    capability,
    get_role,
    managed_projects,
    visible_projects,
)

from .models import Project
from .queries import with_full_summary
from .serializers import ProjectSerializer


def project_queryset(user, write=False):
    """Projects visible (or editable, if write) to the user, with summaries."""
    qs = managed_projects(user) if write else visible_projects(user)
    return with_full_summary(
        qs.select_related("client", "project_manager").prefetch_related("team_members")
    )


class ProjectListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = ProjectSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = project_queryset(self.request.user)
        # ?client=<id> lets the client screen ask only for its own projects
        # instead of downloading every project and filtering on the phone.
        client_id = self.request.query_params.get("client")
        if client_id and client_id.isdigit():
            qs = qs.filter(client_id=int(client_id))
        return qs

    def get_permissions(self):
        if self.request.method == "POST":
            return [capability("manage_work")()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        extra = {"created_by": self.request.user}
        # A manager who creates a project becomes its manager by default.
        if get_role(self.request.user) == MANAGER and not serializer.validated_data.get(
            "project_manager"
        ):
            extra["project_manager"] = self.request.user
        serializer.save(**extra)


class ProjectDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ProjectSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        write = self.request.method in ("PUT", "PATCH", "DELETE")
        return project_queryset(self.request.user, write=write)

    def get_permissions(self):
        if self.request.method in ["PUT", "PATCH", "DELETE"]:
            return [capability("manage_work")()]
        return [IsAuthenticated()]
