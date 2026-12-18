
from django.contrib import admin
from .models import Project, ProjectMilestone, ProjectStage


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "client",
        "project_manager",
        "status",
        "priority",
        "deadline",
    )
    list_filter = ("status", "priority")
    search_fields = ("name", "description")


@admin.register(ProjectStage)
class ProjectStageAdmin(admin.ModelAdmin):
    list_display = ("name", "project", "status", "progress_percent", "position")
    list_filter = ("status",)


@admin.register(ProjectMilestone)
class ProjectMilestoneAdmin(admin.ModelAdmin):
    list_display = ("title", "project", "status", "target_date", "show_to_client")
    list_filter = ("status", "show_to_client")
