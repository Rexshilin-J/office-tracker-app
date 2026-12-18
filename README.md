# OfficeTracker update: client portal phase 1 (stages, milestones, "Show to client")

Copy every file over your repo at the SAME path. Then:

1. Backend (2 new migrations, nothing else):
   cd backend
   python manage.py migrate        # tasks.0004, projects.0002
   Render runs `migrate` on every deploy, so pushing to GitHub is enough.

2. Flutter: full restart (R), not hot reload.

What changed
- Task: new `show_to_client` (default False). Clients see ONLY flagged tasks.
- Project process: stages (timeline) + milestones, managed from the project screen.
- Project % = average of stage progress; projects with no stages keep the old
  task-based % (same rule for the staff app and the client portal).
- Client portal: timeline, shared milestones, shared tasks, upcoming milestones.

After migrating, existing tasks are HIDDEN from clients. To show everything of
one client again (optional, in `python manage.py shell`):
   from apps.tasks.models import Task
   Task.objects.filter(project__client__company_name="REX").update(show_to_client=True)
