"""Stages, milestones and task visibility: the staff API and what a client sees."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.accounts.models import EmployeeProfile
from apps.clients.models import Client, ClientAccount
from apps.projects.models import Project, ProjectMilestone, ProjectStage
from apps.tasks.models import Task


def person(name, role):
    user = User.objects.create_user(name, f"{name}@x.com", "pass12345")
    EmployeeProfile.objects.create(user=user, employee_id=f"ID-{name}", role=role)
    if role == "SUPER_ADMIN":
        user.is_staff = True
        user.save()
    return user


class ProcessBase(APITestCase):
    def setUp(self):
        self.sa = person("sa", "SUPER_ADMIN")
        self.mgr = person("mgr", "MANAGER")
        self.other_mgr = person("mgr2", "MANAGER")
        self.emp = person("emp", "EMPLOYEE")
        self.acme = Client.objects.create(company_name="Acme")
        self.beta = Client.objects.create(company_name="Beta")
        self.acme_user = User.objects.create_user("acme", "a@c.com", "clientpass1")
        ClientAccount.objects.create(user=self.acme_user, client=self.acme)
        self.beta_user = User.objects.create_user("beta", "b@c.com", "clientpass1")
        ClientAccount.objects.create(user=self.beta_user, client=self.beta)

        self.project = Project.objects.create(
            name="Acme Site", client=self.acme, created_by=self.sa,
            project_manager=self.mgr, status="IN_PROGRESS",
        )
        self.project.team_members.add(self.emp)
        self.beta_project = Project.objects.create(
            name="Beta App", client=self.beta, created_by=self.sa
        )

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def stage(self, name, status="PENDING", progress=0, project=None, **kw):
        return ProjectStage.objects.create(
            project=project or self.project, name=name, status=status,
            progress_percent=progress, position=ProjectStage.objects.count(), **kw,
        )


class StageAPITests(ProcessBase):
    def url(self, suffix=""):
        return f"/api/projects/{self.project.id}/stages/{suffix}"

    def test_manager_adds_and_stages_keep_order(self):
        self.auth(self.mgr)
        a = self.client.post(self.url(), {"name": "  Design "}, format="json")
        b = self.client.post(self.url(), {"name": "Build"}, format="json")
        self.assertEqual((a.status_code, b.status_code), (201, 201), a.data)
        self.assertEqual(a.data["name"], "Design")
        res = self.client.get(self.url())
        self.assertEqual([s["name"] for s in res.data], ["Design", "Build"])

    def test_status_and_progress_rules(self):
        self.auth(self.mgr)
        done = self.client.post(
            self.url(), {"name": "A", "status": "COMPLETED", "progress_percent": 10},
            format="json",
        )
        self.assertEqual(done.data["progress_percent"], 100)
        self.assertEqual(done.data["actual_end_date"], str(timezone.localdate()))
        pending = self.client.post(
            self.url(), {"name": "B", "status": "PENDING", "progress_percent": 40},
            format="json",
        )
        self.assertEqual(pending.data["progress_percent"], 0)
        bad = self.client.post(
            self.url(), {"name": "C", "status": "IN_PROGRESS", "progress_percent": 100},
            format="json",
        )
        self.assertEqual(bad.status_code, 400)
        too_big = self.client.post(
            self.url(), {"name": "D", "status": "IN_PROGRESS", "progress_percent": 150},
            format="json",
        )
        self.assertEqual(too_big.status_code, 400)
        reopen = self.client.patch(
            self.url(f"{done.data['id']}/"),
            {"status": "IN_PROGRESS", "progress_percent": 60}, format="json",
        )
        self.assertEqual(reopen.status_code, 200, reopen.data)
        self.assertIsNone(reopen.data["actual_end_date"])

    def test_dates_validated(self):
        self.auth(self.mgr)
        res = self.client.post(
            self.url(),
            {"name": "A", "start_date": "2026-12-10", "expected_end_date": "2026-12-01"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)

    def test_reorder(self):
        s1, s2, s3 = self.stage("one"), self.stage("two"), self.stage("three")
        self.auth(self.mgr)
        res = self.client.post(
            self.url("reorder/"), {"order": [s3.id, s1.id, s2.id]}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual([s["name"] for s in res.data], ["three", "one", "two"])
        for bad in ([s1.id], [s1.id, s1.id, s2.id], "x"):
            r = self.client.post(self.url("reorder/"), {"order": bad}, format="json")
            self.assertEqual(r.status_code, 400)

    def test_template_only_on_empty_project(self):
        self.auth(self.mgr)
        res = self.client.post(self.url("apply-template/"))
        self.assertEqual(res.status_code, 201)
        self.assertEqual(len(res.data), 7)
        self.assertEqual(res.data[0]["name"], "Requirement Gathering")
        self.assertEqual(self.client.post(self.url("apply-template/")).status_code, 400)

    def test_who_may_change_stages(self):
        s = self.stage("Design")
        # team member can read, not write
        self.auth(self.emp)
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        self.assertEqual(
            self.client.post(self.url(), {"name": "X"}, format="json").status_code, 403
        )
        self.assertEqual(
            self.client.patch(self.url(f"{s.id}/"), {"name": "Y"}, format="json").status_code,
            403,
        )
        self.assertEqual(self.client.delete(self.url(f"{s.id}/")).status_code, 403)
        # a manager of ANOTHER project cannot even see it
        self.auth(self.other_mgr)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(
            self.client.post(self.url(), {"name": "X"}, format="json").status_code, 404
        )
        # a client login cannot use the staff endpoints at all
        self.auth(self.acme_user)
        self.assertIn(self.client.get(self.url()).status_code, (401, 403, 404))
        self.assertEqual(ProjectStage.objects.count(), 1)

    def test_staff_progress_comes_from_stages(self):
        Task.objects.create(project=self.project, title="t1", status="COMPLETED")
        self.auth(self.mgr)
        before = self.client.get(f"/api/projects/{self.project.id}/").data
        self.assertEqual(before["progress_percent"], 100)  # task fallback
        self.assertEqual(before["stage_count"], 0)
        self.stage("A", "COMPLETED", 100)
        self.stage("B", "IN_PROGRESS", 50)
        self.stage("C")
        after = self.client.get(f"/api/projects/{self.project.id}/").data
        self.assertEqual(after["stage_count"], 3)
        self.assertEqual(after["progress_percent"], 50)  # (100 + 50 + 0) / 3


class MilestoneAPITests(ProcessBase):
    def url(self, suffix=""):
        return f"/api/projects/{self.project.id}/milestones/{suffix}"

    def test_create_complete_and_stage_check(self):
        stage = self.stage("Design")
        foreign = self.stage("Other", project=self.beta_project)
        self.auth(self.mgr)
        res = self.client.post(
            self.url(),
            {"title": "Design signed off", "target_date": "2026-12-30",
             "stage": stage.id, "show_to_client": True},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["stage_name"], "Design")
        done = self.client.patch(
            self.url(f"{res.data['id']}/"), {"status": "COMPLETED"}, format="json"
        )
        self.assertEqual(done.data["completed_date"], str(timezone.localdate()))
        reopened = self.client.patch(
            self.url(f"{res.data['id']}/"), {"status": "IN_PROGRESS"}, format="json"
        )
        self.assertIsNone(reopened.data["completed_date"])
        bad = self.client.post(
            self.url(), {"title": "X", "stage": foreign.id}, format="json"
        )
        self.assertEqual(bad.status_code, 400)

    def test_employee_cannot_write(self):
        self.auth(self.emp)
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        self.assertEqual(
            self.client.post(self.url(), {"title": "X"}, format="json").status_code, 403
        )


class TaskVisibilityTests(ProcessBase):
    def test_default_is_hidden_and_only_managers_can_flip_it(self):
        self.auth(self.mgr)
        res = self.client.post(
            "/api/tasks/", {"project": self.project.id, "title": "Bug"}, format="json"
        )
        self.assertEqual(res.status_code, 201, res.data)
        self.assertFalse(res.data["show_to_client"])
        on = self.client.patch(
            f"/api/tasks/{res.data['id']}/", {"show_to_client": True}, format="json"
        )
        self.assertTrue(on.data["show_to_client"])
        # the assigned employee may change status only - not visibility
        Task.objects.filter(pk=res.data["id"]).update(assigned_to=self.emp)
        self.auth(self.emp)
        nope = self.client.patch(
            f"/api/tasks/{res.data['id']}/", {"show_to_client": False}, format="json"
        )
        self.assertEqual(nope.status_code, 403)


class ClientSeesOnlyWhatIsShared(ProcessBase):
    def setUp(self):
        super().setUp()
        self.shown = Task.objects.create(
            project=self.project, title="Homepage", status="COMPLETED",
            description="internal note: client is slow to pay", show_to_client=True,
        )
        self.hidden = Task.objects.create(
            project=self.project, title="Fix SQL injection in admin",
            status="IN_PROGRESS", description="private", assigned_to=self.emp,
        )
        self.stage("Design", "COMPLETED", 100, client_update="Logo approved")
        self.stage("Build", "IN_PROGRESS", 40)
        self.m_shown = ProjectMilestone.objects.create(
            project=self.project, title="Beta launch", show_to_client=True,
            target_date=timezone.localdate() + timedelta(days=5),
        )
        ProjectMilestone.objects.create(
            project=self.project, title="Internal audit", show_to_client=False,
            target_date=timezone.localdate() + timedelta(days=2),
        )
        self.beta_stage = self.stage("Beta secret stage", project=self.beta_project)
        ProjectMilestone.objects.create(
            project=self.beta_project, title="Beta milestone", show_to_client=True
        )
        self.auth(self.acme_user)

    def test_detail_has_stages_visible_tasks_and_visible_milestones(self):
        res = self.client.get(f"/api/client-portal/projects/{self.project.id}/")
        self.assertEqual(res.status_code, 200)
        d = res.data
        self.assertEqual([t["title"] for t in d["tasks"]], ["Homepage"])
        self.assertEqual([s["name"] for s in d["stages"]], ["Design", "Build"])
        self.assertEqual(d["stages"][0]["client_update"], "Logo approved")
        self.assertEqual([m["title"] for m in d["milestones"]], ["Beta launch"])
        # numbers follow the stages (100 + 40) / 2 and count shared tasks only
        self.assertEqual(d["progress_percent"], 70)
        self.assertEqual((d["total_tasks"], d["completed_tasks"]), (1, 1))
        blob = str(d)
        for secret in ("SQL injection", "private", "internal note", "Internal audit",
                       "Beta App", "Beta secret", "Beta milestone", "assigned"):
            self.assertNotIn(secret, blob)

    def test_overview_counts_only_shared_things(self):
        d = self.client.get("/api/client-portal/overview/").data
        self.assertEqual(d["summary"]["tasks_total"], 1)
        self.assertEqual(d["task_status"]["in_progress"], 0)
        self.assertEqual([m["title"] for m in d["upcoming_milestones"]], ["Beta launch"])
        self.assertEqual(d["projects"][0]["progress_percent"], 70)
        self.assertEqual(d["summary"]["progress_percent"], 70)
        blob = str(d)
        for secret in ("SQL injection", "Internal audit", "Beta milestone", "Beta secret"):
            self.assertNotIn(secret, blob)

    def test_other_clients_project_is_404(self):
        res = self.client.get(f"/api/client-portal/projects/{self.beta_project.id}/")
        self.assertEqual(res.status_code, 404)

    def test_hiding_a_task_again_removes_it(self):
        self.shown.show_to_client = False
        self.shown.save()
        d = self.client.get(f"/api/client-portal/projects/{self.project.id}/").data
        self.assertEqual(d["tasks"], [])
        self.assertEqual(d["total_tasks"], 0)
