"""Guards for the speed work: query counts must not creep back up."""
import re
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.accounts.hashers import FastPBKDF2PasswordHasher
from apps.accounts.models import EmployeeProfile
from apps.attendance.models import Attendance
from apps.projects.models import Project
from apps.tasks.models import Task
from apps.test_issues.models import TestIssue


def make(name, role="EMPLOYEE"):
    user = User.objects.create_user(name, f"{name}@x.com", "pass12345")
    EmployeeProfile.objects.create(user=user, employee_id=f"ID-{name}", role=role)
    if role == "SUPER_ADMIN":
        user.is_staff = True
        user.save()
    return user


class QueryBudgetTests(APITestCase):
    def setUp(self):
        self.sa = make("sa", "SUPER_ADMIN")
        self.emps = [make(f"e{i}") for i in range(4)]
        today = timezone.localdate()
        project = Project.objects.create(name="P", created_by=self.sa)
        project.team_members.set(self.emps)
        for i, e in enumerate(self.emps):
            Task.objects.create(project=project, title=f"t{i}", assigned_to=e)
            for d in range(7):
                Attendance.objects.create(user=e, date=today - timedelta(days=d),
                                          check_in=timezone.now())
            TestIssue.objects.create(project=project, page="p", current_behavior="a",
                                     requested_change="b", reported_by=e,
                                     screenshot_data="A" * 1000, screenshot_mime="image/png")

    def get(self, user, path):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(path)
        self.assertEqual(res.status_code, 200, path)
        return res, ctx

    def test_dashboard_stays_small(self):
        _, ctx = self.get(self.sa, "/api/reports/dashboard/")
        self.assertLessEqual(len(ctx), 12, [q["sql"][:80] for q in ctx])

    def test_auth_costs_one_query(self):
        _, ctx = self.get(self.emps[0], "/api/auth/me/")
        self.assertEqual(len(ctx), 1)

    def test_issue_list_never_reads_the_screenshot_column(self):
        res, ctx = self.get(self.emps[0], "/api/test-issues/")
        self.assertTrue(all(row["has_screenshot"] for row in res.data))
        self.assertEqual(len(res.data), 4)
        # The column may appear inside the has_shot CASE expression (computed by
        # the database), but must not be in the SELECT list as a value to download.
        issue_sql = [q["sql"] for q in ctx if "test_issues_testissue" in q["sql"]]
        self.assertTrue(issue_sql)
        for sql in issue_sql:
            self.assertNotIn('"screenshot_data"', re.sub(r"CASE.*?END", "", sql, flags=re.S))
        self.assertLessEqual(len(ctx), 3)

    def test_issue_update_keeps_screenshot_flag_correct(self):
        issue = TestIssue.objects.filter(reported_by=self.emps[0]).first()
        token, _ = Token.objects.get_or_create(user=self.sa)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        res = self.client.patch(f"/api/test-issues/{issue.id}/", {"status": "FIXED"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data["has_screenshot"])
        issue.refresh_from_db()
        self.assertEqual(issue.screenshot_data, "A" * 1000)  # not wiped by the partial save
        res = self.client.patch(f"/api/test-issues/{issue.id}/", {"remove_screenshot": True}, format="json")
        self.assertFalse(res.data["has_screenshot"])
        self.assertEqual(self.client.get(f"/api/test-issues/{issue.id}/").data["has_screenshot"], False)

    def test_screenshot_endpoint_still_serves_the_image(self):
        issue = TestIssue.objects.filter(reported_by=self.emps[0]).first()
        issue.screenshot_data = "QUJD"
        issue.save()
        token, _ = Token.objects.get_or_create(user=self.sa)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        res = self.client.get(f"/api/test-issues/{issue.id}/screenshot/")
        self.assertEqual((res.status_code, res.content), (200, b"ABC"))


@override_settings(
    PASSWORD_HASHERS=[
        "apps.accounts.hashers.FastPBKDF2PasswordHasher",
        "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    ]
)
class HasherTests(TestCase):
    def test_old_strong_hashes_still_verify_and_get_upgraded(self):
        class Old(FastPBKDF2PasswordHasher):
            iterations = 1_500_000

        old = Old().encode("secret-pass", "abcdefgh")
        user = User.objects.create(username="legacy", password=old)
        self.assertTrue(user.check_password("secret-pass"))     # still valid
        user.refresh_from_db()
        self.assertIn("$600000$", user.password)               # re-hashed faster
        self.assertTrue(user.check_password("secret-pass"))
        self.assertFalse(user.check_password("wrong"))

    def test_new_passwords_use_the_configured_rounds(self):
        self.assertIn("$600000$", make_password("abc12345xyz"))
