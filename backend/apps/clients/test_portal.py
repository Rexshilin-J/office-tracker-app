"""Client (customer) logins: creation, login, the portal, and - above all - isolation."""
from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.accounts.models import EmployeeProfile
from apps.accounts.permissions import CLIENT, get_role
from apps.notifications.models import Announcement, Notification
from apps.projects.models import Project
from apps.tasks.models import Task

from .models import Client, ClientAccount


def staff(name, role):
    user = User.objects.create_user(name, f"{name}@x.com", "pass12345")
    EmployeeProfile.objects.create(user=user, employee_id=f"ID-{name}", role=role)
    if role == "SUPER_ADMIN":
        user.is_staff = True
        user.save()
    return user


def client_login(company, username, password="clientpass1"):
    user = User.objects.create_user(username, f"{username}@c.com", password)
    ClientAccount.objects.create(user=user, client=company)
    return user


class PortalBase(APITestCase):
    def setUp(self):
        self.sa = staff("sa", "SUPER_ADMIN")
        self.hr = staff("hr", "HR")
        self.emp = staff("emp", "EMPLOYEE")
        self.acme = Client.objects.create(company_name="Acme")
        self.beta = Client.objects.create(company_name="Beta")
        self.acme_user = client_login(self.acme, "acme_ceo")
        self.beta_user = client_login(self.beta, "beta_ceo")

        self.p_acme = Project.objects.create(
            name="Acme Site", client=self.acme, created_by=self.sa,
            project_manager=self.hr, status="IN_PROGRESS",
        )
        self.p_beta = Project.objects.create(
            name="Beta App", client=self.beta, created_by=self.sa
        )
        self.p_internal = Project.objects.create(name="Internal", created_by=self.sa)
        Task.objects.create(project=self.p_acme, title="Design", status="COMPLETED",
                            assigned_to=self.emp, description="secret notes",
                            show_to_client=True)
        Task.objects.create(project=self.p_acme, title="Build", status="IN_PROGRESS",
                            assigned_to=self.emp, show_to_client=True)
        # internal work: the client must never see (or count) this one
        Task.objects.create(project=self.p_acme, title="Fix flaky login bug",
                            status="TODO", assigned_to=self.emp,
                            description="internal only")
        Task.objects.create(project=self.p_beta, title="Beta task")

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class ClientLoginTests(PortalBase):
    def test_role_and_capabilities(self):
        self.assertEqual(get_role(self.acme_user), CLIENT)
        res = self.client.post(
            "/api/auth/login/", {"username": "acme_ceo", "password": "clientpass1"},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.data)
        user = res.data["user"]
        self.assertEqual(user["role"], "CLIENT")
        self.assertEqual(user["client"]["company_name"], "Acme")
        self.assertTrue(user["capabilities"]["client_portal"])
        self.assertFalse(any(v for k, v in user["capabilities"].items() if k != "client_portal"))

    def test_login_by_email_and_wrong_password(self):
        ok = self.client.post("/api/auth/login/",
                              {"username": "ACME_CEO@c.com", "password": "clientpass1"}, format="json")
        self.assertEqual(ok.status_code, 200)
        bad = self.client.post("/api/auth/login/",
                               {"username": "acme_ceo", "password": "nope"}, format="json")
        self.assertEqual(bad.status_code, 400)

    def test_disabled_company_cannot_log_in_or_use_old_token(self):
        self.auth(self.acme_user)
        self.assertEqual(self.client.get("/api/client-portal/overview/").status_code, 200)
        self.acme.is_active = False
        self.acme.save()
        self.assertEqual(self.client.get("/api/client-portal/overview/").status_code, 401)
        self.client.credentials()
        res = self.client.post("/api/auth/login/",
                               {"username": "acme_ceo", "password": "clientpass1"}, format="json")
        self.assertEqual(res.status_code, 403)

    def test_deleting_company_deletes_its_logins(self):
        self.auth(self.sa)
        self.assertEqual(self.client.delete(f"/api/clients/{self.acme.id}/").status_code, 204)
        self.assertFalse(User.objects.filter(username="acme_ceo").exists())
        # staff are untouched
        self.assertTrue(User.objects.filter(username="emp").exists())


class PortalDataTests(PortalBase):
    def test_overview_shows_only_own_projects(self):
        self.auth(self.acme_user)
        res = self.client.get("/api/client-portal/overview/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["client"]["company_name"], "Acme")
        self.assertEqual([p["name"] for p in res.data["projects"]], ["Acme Site"])
        row = res.data["projects"][0]
        self.assertEqual((row["total_tasks"], row["completed_tasks"], row["progress_percent"]), (2, 1, 50))
        self.assertEqual(res.data["summary"]["progress_percent"], 50)

    def test_dashboard_data_is_scoped_and_private(self):
        from datetime import timedelta
        from django.utils import timezone

        today = timezone.localdate()
        Task.objects.filter(project=self.p_acme, title="Build").update(
            due_date=today - timedelta(days=2)
        )
        Task.objects.filter(project=self.p_acme, title="Design").update(
            completed_at=timezone.now()
        )
        self.auth(self.acme_user)
        res = self.client.get("/api/client-portal/overview/")
        self.assertEqual(res.status_code, 200)
        d = res.data
        self.assertEqual(d["task_status"]["completed"], 1)
        self.assertEqual(d["task_status"]["in_progress"], 1)
        self.assertEqual(d["summary"]["tasks_overdue"], 1)
        self.assertEqual([t["title"] for t in d["upcoming_tasks"]], ["Build"])
        self.assertTrue(d["upcoming_tasks"][0]["is_overdue"])
        self.assertEqual([t["title"] for t in d["recent_completed"]], ["Design"])
        self.assertEqual(len(d["weekly_completed"]), 6)
        self.assertEqual(d["weekly_completed"][-1]["completed"], 1)
        self.assertEqual(d["project_status"], {"in_progress": 1})
        blob = str(d)
        for secret in ("Beta task", "Beta App", "Internal", "secret notes", "assigned_to", "emp"):
            self.assertNotIn(secret, blob)

    def test_internal_details_are_not_exposed(self):
        self.auth(self.acme_user)
        res = self.client.get(f"/api/client-portal/projects/{self.p_acme.id}/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual({t["title"] for t in res.data["tasks"]}, {"Design", "Build"})
        blob = str(res.data)
        for secret in ("secret notes", "assigned_to", "tracked_seconds", "team_members", "emp"):
            self.assertNotIn(secret, blob)

    def test_other_clients_and_internal_projects_are_404(self):
        self.auth(self.acme_user)
        for project in (self.p_beta, self.p_internal):
            res = self.client.get(f"/api/client-portal/projects/{project.id}/")
            self.assertEqual(res.status_code, 404)

    def test_staff_cannot_use_the_portal(self):
        for user in (self.sa, self.hr, self.emp):
            self.auth(user)
            self.assertEqual(self.client.get("/api/client-portal/overview/").status_code, 403, user.username)

    def test_portal_is_read_only(self):
        self.auth(self.acme_user)
        res = self.client.post("/api/client-portal/overview/", {}, format="json")
        self.assertEqual(res.status_code, 405)


class ClientIsolationTests(PortalBase):
    """A client token must be useless everywhere except the portal."""

    def test_every_other_endpoint_is_closed(self):
        self.auth(self.acme_user)
        paths = [
            "/api/clients/", f"/api/clients/{self.beta.id}/", "/api/projects/",
            f"/api/projects/{self.p_acme.id}/", "/api/tasks/", "/api/test-issues/",
            "/api/attendance/", "/api/time-tracking/", "/api/time-tracking/active/",
            "/api/notifications/", "/api/auth/employees/", "/api/reports/dashboard/",
            "/api/expenses/", "/api/expenses/summary/", "/api/auth/register/",
        ]
        for path in paths:
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.client.post("/api/attendance/", {"action": "check_in"}, format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/projects/", {"name": "x"}, format="json").status_code, 403)

    def test_me_and_logout_work(self):
        self.auth(self.acme_user)
        me = self.client.get("/api/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["role"], "CLIENT")
        self.assertEqual(self.client.post("/api/auth/logout/").status_code, 200)

    def test_clients_are_invisible_to_staff_features(self):
        self.auth(self.sa)
        names = {p["username"] for p in self.client.get("/api/auth/employees/").data}
        self.assertNotIn("acme_ceo", names)
        # the staff edit endpoint cannot be pointed at a client login either
        res = self.client.patch(
            f"/api/auth/employees/{self.acme_user.id}/", {"role": "MANAGER"}, format="json"
        )
        self.assertEqual(res.status_code, 404)
        self.assertFalse(EmployeeProfile.objects.filter(user=self.acme_user).exists())
        # dashboard headcount = hr + emp (the Super Admin is not counted as before);
        # the two client logins are not employees
        dash = self.client.get("/api/reports/dashboard/").data
        self.assertEqual(dash["employees"]["total"], 2)

    def test_client_cannot_join_a_project_team(self):
        self.auth(self.sa)
        res = self.client.patch(
            f"/api/projects/{self.p_acme.id}/",
            {"team_members": [self.acme_user.id]}, format="json",
        )
        self.assertEqual(res.status_code, 400)

    def test_announcements_skip_clients(self):
        Announcement.objects.create(title="Holiday", message="Office closed", created_by=self.sa)
        self.assertFalse(Notification.objects.filter(recipient=self.acme_user).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.emp).exists())


class ClientLoginAdminTests(PortalBase):
    def url(self, *extra):
        return f"/api/clients/{self.acme.id}/logins/" + "".join(f"{e}/" for e in extra)

    def test_only_super_admin_manages_logins(self):
        for user in (self.hr, self.emp, self.acme_user):
            self.auth(user)
            self.assertEqual(self.client.get(self.url()).status_code, 403, user.username)
            res = self.client.post(self.url(), {"username": "n", "password": "longpass1"}, format="json")
            self.assertEqual(res.status_code, 403, user.username)

    def test_create_then_login(self):
        self.auth(self.sa)
        res = self.client.post(self.url(), {"username": "acme_pm", "password": "longpass1",
                                            "email": "pm@acme.com"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(len(self.client.get(self.url()).data), 2)
        self.client.credentials()
        login = self.client.post("/api/auth/login/", {"username": "acme_pm", "password": "longpass1"}, format="json")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data["user"]["client"]["id"], self.acme.id)

    def test_username_rules(self):
        self.auth(self.sa)
        for name in ("EMP", "ID-emp", "id-EMP", "acme_ceo"):  # username / employee id of others
            res = self.client.post(self.url(), {"username": name, "password": "longpass1"}, format="json")
            self.assertEqual(res.status_code, 400, name)
        short = self.client.post(self.url(), {"username": "ok_name", "password": "short"}, format="json")
        self.assertEqual(short.status_code, 400)

    def test_reset_password_ends_old_sessions(self):
        old = Token.objects.create(user=self.acme_user)
        self.auth(self.sa)
        res = self.client.patch(self.url(self.acme_user.id), {"password": "brandnew99"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Token.objects.filter(key=old.key).exists())
        self.client.credentials()
        ok = self.client.post("/api/auth/login/", {"username": "acme_ceo", "password": "brandnew99"}, format="json")
        self.assertEqual(ok.status_code, 200)

    def test_disable_login(self):
        self.auth(self.sa)
        self.client.patch(self.url(self.acme_user.id), {"is_active": False}, format="json")
        self.client.credentials()
        res = self.client.post("/api/auth/login/", {"username": "acme_ceo", "password": "clientpass1"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_cannot_touch_another_companys_login(self):
        self.auth(self.sa)
        res = self.client.patch(self.url(self.beta_user.id), {"is_active": False}, format="json")
        self.assertEqual(res.status_code, 404)

    def test_delete_login(self):
        self.auth(self.sa)
        self.assertEqual(self.client.delete(self.url(self.acme_user.id)).status_code, 204)
        self.assertFalse(User.objects.filter(pk=self.acme_user.pk).exists())
        self.assertTrue(Client.objects.filter(pk=self.acme.pk).exists())

    def test_client_list_shows_login_count_and_project_filter(self):
        self.auth(self.sa)
        rows = {c["company_name"]: c["logins_count"] for c in self.client.get("/api/clients/").data}
        self.assertEqual(rows, {"Acme": 1, "Beta": 1})
        res = self.client.get("/api/projects/", {"client": self.acme.id})
        self.assertEqual([p["name"] for p in res.data], ["Acme Site"])
