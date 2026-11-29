from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.projects.models import Project
from apps.tasks.models import Task


class TaskAPITests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin", password="pass12345", is_staff=True)
        self.emp = User.objects.create_user("emp", password="pass12345")
        self.other = User.objects.create_user("other", password="pass12345")
        self.project = Project.objects.create(name="Site", created_by=self.admin)
        self.project.team_members.add(self.emp)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def payload(self, **extra):
        data = {"project": self.project.id, "title": "Design home", "assigned_to": self.emp.id}
        data.update(extra)
        return data

    def test_admin_creates_task(self):
        self.auth(self.admin)
        res = self.client.post("/api/tasks/", self.payload(), format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["status"], "TODO")

    def test_employee_cannot_create_task(self):
        self.auth(self.emp)
        res = self.client.post("/api/tasks/", self.payload(), format="json")
        self.assertEqual(res.status_code, 403)

    def test_assignee_must_be_project_member(self):
        self.auth(self.admin)
        res = self.client.post(
            "/api/tasks/", self.payload(assigned_to=self.other.id), format="json"
        )
        self.assertEqual(res.status_code, 400)

    def test_past_due_date_rejected(self):
        self.auth(self.admin)
        past = str(timezone.localdate() - timedelta(days=1))
        res = self.client.post("/api/tasks/", self.payload(due_date=past), format="json")
        self.assertEqual(res.status_code, 400)

    def test_employee_sees_only_own_tasks(self):
        Task.objects.create(project=self.project, title="mine", assigned_to=self.emp)
        Task.objects.create(project=self.project, title="not mine")
        self.auth(self.emp)
        res = self.client.get("/api/tasks/")
        self.assertEqual([t["title"] for t in res.data], ["mine"])

    def test_employee_can_only_change_status(self):
        task = Task.objects.create(project=self.project, title="t", assigned_to=self.emp)
        self.auth(self.emp)
        res = self.client.patch(f"/api/tasks/{task.id}/", {"title": "hack"}, format="json")
        self.assertEqual(res.status_code, 403)
        res = self.client.patch(f"/api/tasks/{task.id}/", {"status": "IN_PROGRESS"}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_employee_cannot_open_others_task(self):
        task = Task.objects.create(project=self.project, title="t", assigned_to=self.emp)
        self.auth(self.other)
        self.assertEqual(self.client.get(f"/api/tasks/{task.id}/").status_code, 404)

    def test_invalid_status_transition(self):
        task = Task.objects.create(project=self.project, title="t", assigned_to=self.emp)
        self.auth(self.emp)
        res = self.client.patch(f"/api/tasks/{task.id}/", {"status": "COMPLETED"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_completed_sets_and_reopen_clears_completed_at(self):
        task = Task.objects.create(
            project=self.project, title="t", assigned_to=self.emp, status="IN_PROGRESS"
        )
        self.auth(self.emp)
        self.client.patch(f"/api/tasks/{task.id}/", {"status": "COMPLETED"}, format="json")
        task.refresh_from_db()
        self.assertIsNotNone(task.completed_at)
        self.client.patch(f"/api/tasks/{task.id}/", {"status": "IN_PROGRESS"}, format="json")
        task.refresh_from_db()
        self.assertIsNone(task.completed_at)

    def test_only_admin_deletes(self):
        task = Task.objects.create(project=self.project, title="t", assigned_to=self.emp)
        self.auth(self.emp)
        self.assertEqual(self.client.delete(f"/api/tasks/{task.id}/").status_code, 403)
        self.auth(self.admin)
        self.assertEqual(self.client.delete(f"/api/tasks/{task.id}/").status_code, 204)


class TaskOptionAndAssigneeTests(APITestCase):
    """Title / Sub dropdown lists, and "a manager assigns to staff only"."""

    def make(self, name, role):
        from apps.accounts.models import EmployeeProfile

        user = User.objects.create_user(name, f"{name}@x.com", "pass12345")
        EmployeeProfile.objects.create(user=user, employee_id=f"ID-{name}", role=role)
        if role == "SUPER_ADMIN":
            user.is_staff = True
            user.save()
        return user

    def setUp(self):
        self.sa = self.make("sa", "SUPER_ADMIN")
        self.mgr = self.make("mgr", "MANAGER")
        self.mgr2 = self.make("mgr2", "MANAGER")
        self.emp = self.make("emp", "EMPLOYEE")
        self.project = Project.objects.create(
            name="Site", created_by=self.sa, project_manager=self.mgr
        )
        self.project.team_members.add(self.emp, self.mgr2)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def post(self, **extra):
        data = {"project": self.project.id, "title": "Bug"}
        data.update(extra)
        return self.client.post("/api/tasks/", data, format="json")

    def test_options_have_defaults(self):
        self.auth(self.emp)
        res = self.client.get("/api/tasks/options/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Feature", res.data["titles"])
        self.assertIn("Bug", res.data["titles"])
        self.assertTrue(res.data["subs"])

    def test_options_need_login(self):
        self.assertEqual(self.client.get("/api/tasks/options/").status_code, 401)

    def test_new_title_and_sub_join_the_list_once(self):
        self.auth(self.mgr)
        res = self.post(title="Hotfix", sub_title="Payments")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["sub_title"], "Payments")
        # same words in another case must not create duplicates
        self.assertEqual(self.post(title="hotfix", sub_title="payments").status_code, 201)
        opts = self.client.get("/api/tasks/options/").data
        self.assertEqual([t.lower() for t in opts["titles"]].count("hotfix"), 1)
        self.assertEqual([s.lower() for s in opts["subs"]].count("payments"), 1)

    def test_blank_title_rejected(self):
        self.auth(self.mgr)
        self.assertEqual(self.post(title="   ").status_code, 400)

    def test_manager_can_assign_staff(self):
        self.auth(self.mgr)
        self.assertEqual(self.post(assigned_to=self.emp.id).status_code, 201)

    def test_manager_cannot_assign_manager_or_himself(self):
        self.auth(self.mgr)
        for target in (self.mgr2, self.mgr):
            res = self.post(assigned_to=target.id)
            self.assertEqual(res.status_code, 400, target.username)
            self.assertIn("assigned_to", res.data)

    def test_admin_can_assign_manager(self):
        self.auth(self.sa)
        self.assertEqual(self.post(assigned_to=self.mgr2.id).status_code, 201)

    def test_manager_can_resave_task_already_given_to_a_manager(self):
        task = Task.objects.create(
            project=self.project, title="Bug", assigned_to=self.mgr2, created_by=self.sa
        )
        self.auth(self.mgr)
        res = self.client.patch(
            f"/api/tasks/{task.id}/",
            {"title": "Feature", "assigned_to": self.mgr2.id},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        # ...but cannot newly hand it to another manager
        res = self.client.patch(
            f"/api/tasks/{task.id}/", {"assigned_to": self.mgr.id}, format="json"
        )
        self.assertEqual(res.status_code, 400)


class TaskStatusNotificationTests(TaskOptionAndAssigneeTests):
    """Moving a task to another status notifies the others involved, not the actor."""

    def setUp(self):
        super().setUp()
        self.task = Task.objects.create(
            project=self.project, title="Bug", sub_title="Login",
            assigned_to=self.emp, created_by=self.sa,
        )

    def titles(self, user):
        return list(
            user.notifications.filter(title="Task status changed").values_list("message", flat=True)
        )

    def test_employee_moves_task_manager_and_admin_hear(self):
        self.auth(self.emp)
        res = self.client.patch(f"/api/tasks/{self.task.id}/", {"status": "IN_PROGRESS"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(self.titles(self.mgr)), 1)  # project manager
        self.assertEqual(len(self.titles(self.sa)), 1)   # creator of task/project
        self.assertEqual(self.titles(self.emp), [])      # the one who did it
        self.assertIn("emp moved", self.titles(self.mgr)[0])
        self.assertIn("To Do to In Progress", self.titles(self.mgr)[0])

    def test_manager_moves_task_employee_hears(self):
        self.auth(self.mgr)
        self.client.patch(f"/api/tasks/{self.task.id}/", {"status": "IN_PROGRESS"}, format="json")
        self.assertEqual(len(self.titles(self.emp)), 1)
        self.assertEqual(self.titles(self.mgr), [])

    def test_editing_without_status_change_sends_nothing(self):
        self.auth(self.mgr)
        self.client.patch(f"/api/tasks/{self.task.id}/", {"description": "x"}, format="json")
        self.assertEqual(self.titles(self.emp), [])
