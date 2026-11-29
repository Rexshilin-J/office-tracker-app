from rest_framework import generics
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated

from apps.accounts.permissions import (
    MANAGER,
    SUPER_ADMIN,
    capability,
    get_role,
    managed_projects,
    visible_tasks,
)

from apps.notifications.signals import notify

from .models import Task, TaskOption
from .serializers import TaskSerializer


def base_queryset(user):
    return visible_tasks(user).select_related("project", "assigned_to")


class TaskListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = TaskSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = base_queryset(self.request.user)
        params = self.request.query_params

        for field in ("project", "status", "priority"):
            if params.get(field):
                queryset = queryset.filter(**{field: params[field]})

        # Plain employees only ever see their own tasks anyway.
        if params.get("assigned_to") and get_role(self.request.user) in (
            SUPER_ADMIN,
            MANAGER,
        ):
            queryset = queryset.filter(assigned_to=params["assigned_to"])

        return queryset

    def get_permissions(self):
        if self.request.method == "POST":
            return [capability("manage_work")()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        project = serializer.validated_data["project"]
        if not managed_projects(self.request.user).filter(pk=project.pk).exists():
            raise PermissionDenied("You can only add tasks to projects you manage.")
        serializer.save(created_by=self.request.user)


class TaskDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = TaskSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return base_queryset(self.request.user)

    def _can_manage(self, task):
        return managed_projects(self.request.user).filter(pk=task.project_id).exists()

    def perform_update(self, serializer):
        if not self._can_manage(serializer.instance):
            # Everyone else may only change the status of their own task.
            extra = set(self.request.data.keys()) - {"status"}
            if extra or serializer.instance.assigned_to_id != self.request.user.id:
                raise PermissionDenied("You can only update the status of your own tasks.")
        old_status = serializer.instance.status
        task = serializer.save()
        if task.status != old_status:
            self._notify_status_change(task, old_status)

    def _notify_status_change(self, task, old_status):
        """Tell the project manager / creator / assignee, but not the person who did it."""
        actor = self.request.user
        labels = dict(Task.STATUS_CHOICES)
        recipients = {
            task.project.project_manager_id,
            task.project.created_by_id,
            task.created_by_id,
            task.assigned_to_id,
        } - {actor.pk, None}
        name = task.title + (f" \u2022 {task.sub_title}" if task.sub_title else "")
        notify(
            recipients,
            "TASK",
            "Task status changed",
            f"{actor.username} moved \"{name}\" ({task.project.name}) from "
            f"{labels.get(old_status, old_status)} to {labels.get(task.status, task.status)}",
            task=task,
            project=task.project,
        )

    def perform_destroy(self, instance):
        if not self._can_manage(instance):
            raise PermissionDenied("You cannot delete this task.")
        instance.delete()


class TaskOptionsAPIView(APIView):
    """Names for the task form's Title and Sub dropdowns."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = TaskOption.objects.all()
        return Response(
            {
                "titles": [o.name for o in rows if o.kind == TaskOption.TITLE],
                "subs": [o.name for o in rows if o.kind == TaskOption.SUB],
            }
        )
