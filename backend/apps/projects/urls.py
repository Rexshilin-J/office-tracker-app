
from django.urls import path
from .process import (
    MilestoneDetailAPIView,
    MilestoneListCreateAPIView,
    StageDetailAPIView,
    StageListCreateAPIView,
    StageReorderAPIView,
    StageTemplateAPIView,
)
from .views import ProjectListCreateAPIView, ProjectDetailAPIView

urlpatterns = [
    path("", ProjectListCreateAPIView.as_view(), name="project-list-create"),
    path("<int:pk>/", ProjectDetailAPIView.as_view(), name="project-detail"),
    path("<int:project_id>/stages/", StageListCreateAPIView.as_view(), name="project-stages"),
    path(
        "<int:project_id>/stages/reorder/",
        StageReorderAPIView.as_view(),
        name="project-stages-reorder",
    ),
    path(
        "<int:project_id>/stages/apply-template/",
        StageTemplateAPIView.as_view(),
        name="project-stages-template",
    ),
    path(
        "<int:project_id>/stages/<int:pk>/",
        StageDetailAPIView.as_view(),
        name="project-stage-detail",
    ),
    path(
        "<int:project_id>/milestones/",
        MilestoneListCreateAPIView.as_view(),
        name="project-milestones",
    ),
    path(
        "<int:project_id>/milestones/<int:pk>/",
        MilestoneDetailAPIView.as_view(),
        name="project-milestone-detail",
    ),
]
