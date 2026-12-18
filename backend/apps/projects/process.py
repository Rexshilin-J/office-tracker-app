"""
Project process: stages (the timeline) and milestones, for the staff app.

  /api/projects/<id>/stages/                 GET list, POST add
  /api/projects/<id>/stages/<sid>/           GET, PATCH, DELETE
  /api/projects/<id>/stages/reorder/         POST {"order": [stage ids]}
  /api/projects/<id>/stages/apply-template/  POST  (only while the project has no stages)
  /api/projects/<id>/milestones/             GET list, POST add
  /api/projects/<id>/milestones/<mid>/       GET, PATCH, DELETE

Anyone who can see the project can read. Only people who MANAGE the project
(Super Admin, or the manager / creator of it) can change anything - the same
rule as tasks. Clients never use these endpoints; they get the client-safe
version through /api/client-portal/projects/<id>/.
"""
from django.db import transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.authentication import TokenAuthentication
from apps.accounts.permissions import managed_projects, visible_projects

from .models import ProjectMilestone, ProjectStage

WEBSITE_TEMPLATE = [
    ("Requirement Gathering", "Understand the goals, pages and features."),
    ("UI/UX Design", "Wireframes and visual design for your review."),
    ("Frontend Development", "Building the screens and interactions."),
    ("Backend Development", "Server, database and integrations."),
    ("Testing & Quality Assurance", "Testing on devices and fixing issues."),
    ("Client Review", "Your review and feedback on the finished work."),
    ("Final Delivery", "Go-live and handover."),
]


# ------------------------------------------------------------ serializers
class StageSerializer(serializers.ModelSerializer):
    updated_by_name = serializers.CharField(
        source="updated_by.username", read_only=True, default=None
    )

    class Meta:
        model = ProjectStage
        fields = [
            "id",
            "project",
            "name",
            "description",
            "position",
            "start_date",
            "expected_end_date",
            "actual_end_date",
            "status",
            "progress_percent",
            "client_update",
            "updated_by_name",
            "updated_at",
        ]
        read_only_fields = ["id", "project", "position", "updated_by_name", "updated_at"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Stage name is required.")
        return value

    def validate_progress_percent(self, value):
        if value > 100:
            raise serializers.ValidationError("Progress must be between 0 and 100.")
        return value

    def validate(self, attrs):
        inst = self.instance

        def pick(key, default=None):
            return attrs.get(key, getattr(inst, key, default) if inst else default)

        start, expected = pick("start_date"), pick("expected_end_date")
        if start and expected and expected < start:
            raise serializers.ValidationError(
                {"expected_end_date": "Expected completion cannot be before the start date."}
            )

        # One consistent rule for status <-> progress (so project % is never random).
        status = pick("status", ProjectStage.PENDING)
        progress = pick("progress_percent", 0)
        if status == ProjectStage.COMPLETED:
            attrs["progress_percent"] = 100
            attrs["actual_end_date"] = pick("actual_end_date") or timezone.localdate()
        else:
            attrs["actual_end_date"] = None
            if status == ProjectStage.PENDING:
                attrs["progress_percent"] = 0
            elif progress >= 100:
                raise serializers.ValidationError(
                    {"progress_percent": "100% means the stage is Completed - change its status."}
                )
        return attrs


class MilestoneSerializer(serializers.ModelSerializer):
    stage_name = serializers.CharField(source="stage.name", read_only=True, default=None)
    is_overdue = serializers.SerializerMethodField()

    class Meta:
        model = ProjectMilestone
        fields = [
            "id",
            "project",
            "stage",
            "stage_name",
            "title",
            "description",
            "target_date",
            "completed_date",
            "status",
            "show_to_client",
            "is_overdue",
            "updated_at",
        ]
        read_only_fields = ["id", "project", "stage_name", "is_overdue", "updated_at"]

    def get_is_overdue(self, obj):
        return bool(
            obj.target_date
            and obj.status != ProjectMilestone.COMPLETED
            and obj.target_date < timezone.localdate()
        )

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Milestone title is required.")
        return value

    def validate(self, attrs):
        project = self.context["project"]
        stage = attrs.get("stage")
        if stage is not None and stage.project_id != project.pk:
            raise serializers.ValidationError({"stage": "That stage belongs to another project."})
        status = attrs.get("status", self.instance.status if self.instance else "PENDING")
        if status == ProjectMilestone.COMPLETED:
            attrs["completed_date"] = (
                attrs.get("completed_date")
                or (self.instance.completed_date if self.instance else None)
                or timezone.localdate()
            )
        else:
            attrs["completed_date"] = None
        return attrs


# ------------------------------------------------------------------ views
class _ProjectScoped:
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_project(self, write=False):
        user = self.request.user
        project = get_object_or_404(visible_projects(user), pk=self.kwargs["project_id"])
        if write and not managed_projects(user).filter(pk=project.pk).exists():
            raise PermissionDenied("Only the project's manager or an admin can change this.")
        return project

    def _write(self):
        return self.request.method not in ("GET", "HEAD", "OPTIONS")


class StageListCreateAPIView(_ProjectScoped, generics.ListCreateAPIView):
    serializer_class = StageSerializer

    def get_queryset(self):
        return ProjectStage.objects.filter(project=self.get_project()).select_related("updated_by")

    def perform_create(self, serializer):
        project = self.get_project(write=True)
        last = project.stages.aggregate(m=Max("position"))["m"]
        serializer.save(
            project=project,
            position=0 if last is None else last + 1,
            updated_by=self.request.user,
        )


class StageDetailAPIView(_ProjectScoped, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = StageSerializer

    def get_queryset(self):
        project = self.get_project(write=self._write())
        return ProjectStage.objects.filter(project=project).select_related("updated_by")

    def perform_update(self, serializer):
        serializer.save(updated_by=self.request.user)


class StageReorderAPIView(_ProjectScoped, APIView):
    def post(self, request, project_id):
        project = self.get_project(write=True)
        order = request.data.get("order")
        ids = list(project.stages.values_list("pk", flat=True))
        if (
            not isinstance(order, list)
            or sorted(order, key=str) != sorted(ids, key=str)
            or len(set(order)) != len(order)
        ):
            return Response(
                {"detail": "order must list every stage of this project exactly once."},
                status=400,
            )
        with transaction.atomic():
            for pos, pk in enumerate(order):
                ProjectStage.objects.filter(pk=pk, project=project).update(position=pos)
        rows = ProjectStage.objects.filter(project=project)
        return Response(StageSerializer(rows, many=True).data)


class StageTemplateAPIView(_ProjectScoped, APIView):
    def post(self, request, project_id):
        project = self.get_project(write=True)
        if project.stages.exists():
            return Response({"detail": "This project already has stages."}, status=400)
        ProjectStage.objects.bulk_create(
            [
                ProjectStage(
                    project=project, name=name, description=desc,
                    position=i, updated_by=request.user,
                )
                for i, (name, desc) in enumerate(WEBSITE_TEMPLATE)
            ]
        )
        rows = ProjectStage.objects.filter(project=project)
        return Response(StageSerializer(rows, many=True).data, status=201)


class MilestoneListCreateAPIView(_ProjectScoped, generics.ListCreateAPIView):
    serializer_class = MilestoneSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["project"] = self.get_project(write=self._write())
        return ctx

    def get_queryset(self):
        return ProjectMilestone.objects.filter(project=self.get_project()).select_related("stage")

    def perform_create(self, serializer):
        serializer.save(project=self.get_project(write=True), created_by=self.request.user)


class MilestoneDetailAPIView(_ProjectScoped, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = MilestoneSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["project"] = self.get_project(write=self._write())
        return ctx

    def get_queryset(self):
        project = self.get_project(write=self._write())
        return ProjectMilestone.objects.filter(project=project).select_related("stage")
