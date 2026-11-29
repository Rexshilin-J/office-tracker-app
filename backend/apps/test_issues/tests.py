import base64

from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.accounts.models import EmployeeProfile
from apps.projects.models import Project

PNG = base64.b64encode(
    base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    )
).decode()


def make_user(name, role):
    u = User.objects.create_user(name, password="pass12345")
    EmployeeProfile.objects.create(user=u, employee_id=name.upper(), role=role)
    return u


class TestIssueTests(APITestCase):
    def setUp(self):
        self.admin = make_user("admin", "SUPER_ADMIN")
        self.dev = make_user("dev", "EMPLOYEE")
        self.outsider = make_user("outsider", "EMPLOYEE")
        self.project = Project.objects.create(name="P1", created_by=self.admin)
        self.project.team_members.add(self.dev)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def payload(self, **kw):
        data = {
            "project": self.project.id,
            "page": "Login",
            "section": "Header",
            "current_behavior": "Logo is blurry",
            "requested_change": "Use SVG logo",
            "screenshot_base64": PNG,
            "screenshot_mime_type": "image/png",
        }
        data.update(kw)
        return data

    def create(self):
        self.auth(self.admin)
        res = self.client.post("/api/test-issues/", self.payload(), format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return res.data["id"]

    def test_admin_creates_and_team_sees(self):
        iid = self.create()
        self.auth(self.dev)
        res = self.client.get("/api/test-issues/?project=%d" % self.project.id)
        self.assertEqual([i["id"] for i in res.data], [iid])
        self.assertTrue(res.data[0]["has_screenshot"])
        self.assertNotIn("screenshot_base64", res.data[0])
        shot = self.client.get(f"/api/test-issues/{iid}/screenshot/")
        self.assertEqual(shot.status_code, 200)
        self.assertEqual(shot["Content-Type"], "image/png")
        # the team member was notified
        self.assertTrue(self.dev.notifications.filter(title="New test issue").exists())

    def test_outsider_sees_nothing(self):
        iid = self.create()
        self.auth(self.outsider)
        self.assertEqual(self.client.get("/api/test-issues/").data, [])
        self.assertEqual(self.client.get(f"/api/test-issues/{iid}/").status_code, 404)
        self.assertEqual(
            self.client.get(f"/api/test-issues/{iid}/screenshot/").status_code, 404
        )

    def test_team_member_can_add_and_edit_issues(self):
        iid = self.create()  # reported by admin
        self.auth(self.dev)
        res = self.client.post("/api/test-issues/", self.payload(page="Cart"), format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["reported_by_name"], "dev")
        # may edit the text and set any status, also on someone else's issue
        res = self.client.patch(
            f"/api/test-issues/{iid}/", {"page": "Home", "status": "VERIFIED"}, format="json"
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["page"], res.data["status"]), ("Home", "VERIFIED"))
        # the project's creator (admin) hears about the issue the team member added
        self.assertTrue(self.admin.notifications.filter(title="New test issue").exists())

    def test_outsider_cannot_add_or_edit(self):
        iid = self.create()
        self.auth(self.outsider)
        self.assertEqual(
            self.client.post("/api/test-issues/", self.payload(), format="json").status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(f"/api/test-issues/{iid}/", {"page": "x"}, format="json").status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/api/test-issues/{iid}/").status_code, 404)

    def test_delete_only_by_manager_or_reporter(self):
        admin_issue = self.create()
        self.auth(self.dev)
        dev_issue = self.client.post(
            "/api/test-issues/", self.payload(), format="json"
        ).data["id"]
        # a team member cannot delete an issue someone else reported...
        self.assertEqual(self.client.delete(f"/api/test-issues/{admin_issue}/").status_code, 403)
        # ...but can delete his own
        self.assertEqual(self.client.delete(f"/api/test-issues/{dev_issue}/").status_code, 204)
        self.auth(self.admin)
        self.assertEqual(self.client.delete(f"/api/test-issues/{admin_issue}/").status_code, 204)

    def test_team_member_marks_fixed_and_admin_is_notified(self):
        iid = self.create()
        self.auth(self.dev)
        res = self.client.patch(f"/api/test-issues/{iid}/", {"status": "FIXED"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["status"], "FIXED")
        self.assertTrue(self.admin.notifications.filter(title="Test issue updated").exists())
        self.auth(self.admin)
        res = self.client.patch(f"/api/test-issues/{iid}/", {"status": "VERIFIED"}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_bad_screenshot_rejected(self):
        self.auth(self.admin)
        res = self.client.post(
            "/api/test-issues/", self.payload(screenshot_base64="@@@"), format="json"
        )
        self.assertEqual(res.status_code, 400)
        res = self.client.post(
            "/api/test-issues/", self.payload(screenshot_mime_type="image/gif"), format="json"
        )
        self.assertEqual(res.status_code, 400)

    def test_remove_screenshot(self):
        iid = self.create()
        res = self.client.patch(
            f"/api/test-issues/{iid}/", {"remove_screenshot": True}, format="json"
        )
        self.assertFalse(res.data["has_screenshot"])

    def test_project_reports_pending_count(self):
        iid = self.create()
        res = self.client.get(f"/api/projects/{self.project.id}/")
        self.assertEqual(res.data["pending_test_issues"], 1)
        self.client.patch(f"/api/test-issues/{iid}/", {"status": "VERIFIED"}, format="json")
        res = self.client.get(f"/api/projects/{self.project.id}/")
        self.assertEqual(res.data["pending_test_issues"], 0)
        self.assertEqual(self.client.get("/api/projects/").data[0]["pending_test_issues"], 0)
