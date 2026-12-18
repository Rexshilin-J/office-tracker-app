# Client dashboard update

Copy these 4 files over your repo (same relative paths):

- backend/apps/clients/portal.py        (overview API now returns dashboard data)
- backend/apps/clients/test_portal.py   (new test)
- mobile/lib/features/client/client_home.dart  (new dashboard UI)
- mobile/lib/features/admin/people_tab.dart  (People > Clients: create client + login in one form)

No migration, no new packages. Existing response keys are unchanged; new keys:
task_status, weekly_completed, upcoming_tasks, upcoming_deadlines,
recent_completed, project_status, summary.tasks_overdue.
Client still never sees assignees, hours, descriptions, expenses or other clients.
