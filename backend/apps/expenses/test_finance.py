import io
import os
import shutil
import tempfile
import zipfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock, skipUnless

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.projects.models import Project

from . import services
from .models import (
    Expense,
    ExpenseAuditLog,
    ExpenseCategory,
    ExpenseClaim,
    ExpenseDocument,
    ProjectBudget,
    RecurringExpense,
)

GSTIN = "27AAPFU0939F1ZV"          # structurally valid, checksum-valid sample
GSTIN_2 = "29AAGCB7383J1Z4"


def png(color=(200, 30, 30)):
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(b, "PNG")
    return b.getvalue()


def jpg(color=(10, 90, 200)):
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(b, "JPEG")
    return b.getvalue()


def pdf(lines=("hello",)):
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    y = 800
    for line in lines:
        c.drawString(60, y, line)
        y -= 20
    c.save()
    return b.getvalue()


def xlsx():
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["a", "b"])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


XLS = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
CSV = b"vendor,amount\nAcme,100\n"
INVOICE_LINES = (
    "ACME TRADERS PVT LTD", "GSTIN: " + GSTIN, "TAX INVOICE", "Invoice No: INV-2024/0042",
    "Invoice Date: 15/03/2026", "Taxable Value 10000.00", "CGST @9% 900.00", "SGST @9% 900.00",
    "Grand Total 11800.00",
)


def up(name, data, ctype="application/octet-stream"):
    return SimpleUploadedFile(name, data, content_type=ctype)


class FinanceBase(APITestCase):
    def setUp(self):
        # Never write test files into the real private store.
        self.tmp = tempfile.mkdtemp()
        field = ExpenseDocument._meta.get_field("file")
        self._field, self._orig_storage = field, field.storage
        field.storage = self.use_storage()
        self.addCleanup(self._restore)

        self.admin = User.objects.create_superuser("boss", password="pass12345")
        self.emp = User.objects.create_user("emp", password="pass12345")
        self.other = User.objects.create_user("other", password="pass12345")
        self.proj = Project.objects.create(name="Alpha")
        self.as_user(self.admin)

    def use_storage(self):
        """Existing tests run against a throw-away folder; DatabaseStorageTests override this."""
        from django.core.files.storage import FileSystemStorage

        return FileSystemStorage(location=self.tmp)

    def _restore(self):
        self._field.storage = self._orig_storage
        shutil.rmtree(self.tmp, ignore_errors=True)

    def as_user(self, user):
        if user is None:
            self.client.credentials()
            return
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def mk(self, **kw):
        data = dict(title="Item", amount=Decimal("100"), category="OTHER", created_by=self.admin)
        data.update(kw)
        return Expense.objects.create(**data)

    def upload(self, name="a.png", data=None, **extra):
        data = data if data is not None else png()
        return self.client.post("/api/expenses/documents/", {"file": up(name, data), **extra}, format="multipart")

    def files_on_disk(self):
        return [os.path.join(d, f) for d, _, fs in os.walk(self.tmp) for f in fs]


# ===================================================================== documents
class DocumentUploadTests(FinanceBase):
    def test_accepts_all_allowed_types(self):
        for name, data in (("a.jpg", jpg()), ("b.jpeg", jpg((200, 90, 10))), ("c.png", png((1, 2, 3))), ("d.pdf", pdf()),
                           ("e.xlsx", xlsx()), ("f.xls", XLS), ("g.csv", CSV)):
            res = self.upload(name, data)
            self.assertEqual(res.status_code, 201, (name, res.data))
        self.assertEqual(ExpenseDocument.objects.count(), 7)

    def test_rejects_wrong_extension_and_fake_contents(self):
        cases = [("virus.exe", b"MZ\x90\x00"), ("page.html", b"<script>alert(1)</script>"),
                 ("fake.pdf", png()), ("fake.png", pdf()), ("fake.xlsx", b"just text"),
                 ("fake.jpg", b"not an image at all"), ("bin.csv", b"a,b\x00\x01\x02")]
        for name, data in cases:
            res = self.upload(name, data)
            self.assertEqual(res.status_code, 400, name)
            self.assertIn("file", res.data, name)
        self.assertEqual(ExpenseDocument.objects.count(), 0)
        self.assertEqual(self.files_on_disk(), [])

    def test_client_content_type_is_never_trusted(self):
        res = self.client.post("/api/expenses/documents/",
                               {"file": up("evil.html", b"<html>", "image/png")}, format="multipart")
        self.assertEqual(res.status_code, 400)

    def test_rejects_corrupt_image_empty_and_oversize(self):
        self.assertEqual(self.upload("x.png", b"\x89PNG\r\n\x1a\n" + b"junk").status_code, 400)
        self.assertEqual(self.upload("x.png", b"").status_code, 400)
        with override_settings(EXPENSE_DOCUMENT_MAX_BYTES=1000):
            self.assertEqual(self.upload("big.pdf", pdf(["x" * 2000])).status_code, 400)

    def test_filename_is_sanitised_and_disk_name_is_random(self):
        res = self.upload("../../etc/passwd\x00.png", png())
        self.assertEqual(res.status_code, 201, res.data)
        doc = ExpenseDocument.objects.get()
        self.assertNotIn("..", doc.original_name)
        self.assertNotIn("/", doc.original_name)
        path = self.files_on_disk()[0]
        self.assertTrue(path.startswith(self.tmp))
        self.assertNotIn("passwd", os.path.basename(path))

    def test_documents_are_stored_outside_public_media(self):
        from django.conf import settings

        self.upload()
        self.assertFalse(str(settings.MEDIA_ROOT) in self.files_on_disk()[0])
        self.assertNotIn("file", ExpenseDocumentSerializerKeys())

    def test_default_configuration_stores_documents_in_the_database(self):
        from django.core.files.storage import storages

        from .storage import DatabaseStorage

        self.assertIsInstance(storages["expense_docs"], DatabaseStorage)

    def test_multiple_attachments_per_expense_and_cap(self):
        e = self.mk()
        for i in range(3):
            res = self.upload(f"p{i}.png", png((i, 5, 5)), expense=e.id)
            self.assertEqual(res.status_code, 201)
        self.assertEqual(e.documents.count(), 3)
        res = self.client.post("/api/expenses/documents/", {"file": [up("m1.png", png((9, 9, 1))), up("m2.png", png((9, 9, 2)))],
                                                            "expense": e.id}, format="multipart")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(len(res.data["documents"]), 2)
        self.assertEqual(self.client.get(f"/api/expenses/{e.id}/").data["document_count"], 5)
        with override_settings(EXPENSE_DOCUMENT_MAX_PER_RECORD=5):
            res = self.upload("one-too-many.png", png((7, 7, 7)), expense=e.id)
            self.assertEqual(res.status_code, 400)

    def test_batch_is_all_or_nothing(self):
        res = self.client.post("/api/expenses/documents/", {"file": [up("ok.png", png()), up("bad.exe", b"MZ")]},
                               format="multipart")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(ExpenseDocument.objects.count(), 0)

    def test_expense_and_claim_together_rejected_and_unknown_parent(self):
        e = self.mk()
        c = ExpenseClaim.objects.create(title="c", amount=5, submitted_by=self.emp)
        self.assertEqual(self.upload(expense=e.id, claim=c.id).status_code, 400)
        self.assertEqual(self.upload(expense=99999).status_code, 400)
        self.assertEqual(self.upload(expense="abc").status_code, 400)

    def test_duplicate_file_detected(self):
        data = png((50, 60, 70))
        self.assertEqual(self.upload("one.png", data).status_code, 201)
        res = self.upload("renamed.png", data)
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["code"], "duplicate_file")
        self.assertEqual(ExpenseDocument.objects.count(), 1)
        self.assertEqual(self.upload("renamed.png", data, allow_duplicate="true").status_code, 201)


def ExpenseDocumentSerializerKeys():
    from .serializers import ExpenseDocumentSerializer

    return set(ExpenseDocumentSerializer.Meta.fields) & {"file", "path", "url"}


class DocumentManageTests(FinanceBase):
    def test_list_filter_search_and_pagination(self):
        e = self.mk(title="Laptop", vendor_name="Dell India")
        self.upload("inv.pdf", pdf(["a"]), expense=e.id)
        self.upload("pic.png", png((1, 1, 1)))
        self.upload("sheet.csv", CSV)
        self.assertEqual(len(self.client.get("/api/expenses/documents/").data), 3)
        self.assertEqual(len(self.client.get("/api/expenses/documents/?unlinked=1").data), 2)
        self.assertEqual(len(self.client.get("/api/expenses/documents/?kind=pdf").data), 1)
        self.assertEqual(len(self.client.get("/api/expenses/documents/?kind=sheet").data), 1)
        self.assertEqual(len(self.client.get("/api/expenses/documents/?q=dell").data), 1)
        self.assertEqual(len(self.client.get(f"/api/expenses/documents/?expense={e.id}").data), 1)
        page = self.client.get("/api/expenses/documents/?page=1&page_size=2").data
        self.assertEqual((page["count"], page["total_pages"], len(page["results"])), (3, 2, 2))
        self.assertEqual(self.client.get("/api/expenses/documents/?kind=zzz").status_code, 400)

    def test_preview_download_and_headers(self):
        self.upload("pic.png", png())
        d = ExpenseDocument.objects.get()
        res = self.client.get(f"/api/expenses/documents/{d.id}/file/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "image/png")
        self.assertNotIn("attachment", res.get("Content-Disposition", ""))
        self.assertEqual(res["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", res["Cache-Control"])
        self.assertEqual(b"".join(res.streaming_content), png())
        res = self.client.get(f"/api/expenses/documents/{d.id}/file/?download=1")
        self.assertIn("attachment", res["Content-Disposition"])
        # spreadsheets never render inline
        self.upload("s.csv", CSV)
        c = ExpenseDocument.objects.get(original_name="s.csv")
        self.assertIn("attachment", self.client.get(f"/api/expenses/documents/{c.id}/file/")["Content-Disposition"])
        self.assertTrue(ExpenseAuditLog.objects.filter(action="DOC_DOWNLOAD", entity_id=d.id).exists())

    def test_replace_changes_content_and_removes_old_file(self):
        self.upload("old.png", png((1, 1, 1)))
        d = ExpenseDocument.objects.get()
        old_hash = d.sha256
        res = self.client.patch(f"/api/expenses/documents/{d.id}/", {"file": up("new.pdf", pdf(["new"]))}, format="multipart")
        self.assertEqual(res.status_code, 200, res.data)
        d.refresh_from_db()
        self.assertNotEqual(d.sha256, old_hash)
        self.assertEqual((d.original_name, d.content_type), ("new.pdf", "application/pdf"))
        self.assertEqual(len(self.files_on_disk()), 1)
        self.assertTrue(ExpenseAuditLog.objects.filter(action="DOC_REPLACE").exists())
        bad = self.client.patch(f"/api/expenses/documents/{d.id}/", {"file": up("x.exe", b"MZ")}, format="multipart")
        self.assertEqual(bad.status_code, 400)
        d.refresh_from_db()
        self.assertEqual(d.original_name, "new.pdf")

    def test_delete_removes_row_and_file_and_is_audited(self):
        self.upload()
        d = ExpenseDocument.objects.get()
        self.assertEqual(self.client.delete(f"/api/expenses/documents/{d.id}/").status_code, 204)
        self.assertEqual(ExpenseDocument.objects.count(), 0)
        self.assertEqual(self.files_on_disk(), [])
        self.assertTrue(ExpenseAuditLog.objects.filter(action="DOC_DELETE").exists())
        self.assertEqual(self.client.get(f"/api/expenses/documents/{d.id}/").status_code, 404)

    def test_link_unlink_and_retype(self):
        e = self.mk()
        self.upload()
        d = ExpenseDocument.objects.get()
        res = self.client.patch(f"/api/expenses/documents/{d.id}/", {"expense": e.id, "doc_type": "receipt"}, format="json")
        self.assertEqual((res.status_code, res.data["expense"], res.data["doc_type"]), (200, e.id, "RECEIPT"))
        res = self.client.patch(f"/api/expenses/documents/{d.id}/", {"expense": None}, format="json")
        self.assertIsNone(res.data["expense"])
        self.assertEqual(self.client.patch(f"/api/expenses/documents/{d.id}/", {"doc_type": "nope"}, format="json").status_code, 400)

    def test_deleting_expense_removes_its_files(self):
        e = self.mk()
        self.upload(expense=e.id)
        self.assertEqual(len(self.files_on_disk()), 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(f"/api/expenses/{e.id}/").status_code, 204)
        self.assertEqual(ExpenseDocument.objects.count(), 0)
        self.assertEqual(self.files_on_disk(), [])

    def test_file_missing_on_disk_gives_clear_404(self):
        self.upload()
        d = ExpenseDocument.objects.get()
        os.remove(self.files_on_disk()[0])
        res = self.client.get(f"/api/expenses/documents/{d.id}/file/")
        self.assertEqual(res.status_code, 404)
        self.assertIn("no longer available", res.data["detail"])


# ===================================================================== security
class DocumentSecurityTests(FinanceBase):
    def test_staff_cannot_use_admin_document_endpoints(self):
        self.upload()
        d = ExpenseDocument.objects.get()   # standalone admin doc
        self.as_user(self.emp)
        self.assertEqual(self.client.get("/api/expenses/documents/").status_code, 403)
        self.assertEqual(self.upload("n.png", png((3, 3, 3))).status_code, 403)
        self.assertEqual(self.client.get(f"/api/expenses/documents/{d.id}/file/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/expenses/documents/{d.id}/").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/expenses/documents/{d.id}/").status_code, 404)
        self.assertEqual(self.client.get("/api/expenses/documents/zip/?ids=1").status_code, 403)
        self.assertEqual(self.client.post("/api/expenses/documents/extract/", {}, format="multipart").status_code, 403)
        self.assertEqual(ExpenseDocument.objects.count(), 1)

    def test_anonymous_is_rejected(self):
        self.upload()
        d = ExpenseDocument.objects.get()
        self.as_user(None)
        for url in ("/api/expenses/documents/", f"/api/expenses/documents/{d.id}/file/", "/api/expenses/documents/zip/?ids=1",
                    "/api/expenses/audit/", "/api/expenses/alerts/", "/api/expenses/budgets/"):
            self.assertEqual(self.client.get(url).status_code, 401, url)

    def test_staff_can_manage_documents_on_own_pending_claim_only(self):
        mine = ExpenseClaim.objects.create(title="m", amount=5, submitted_by=self.emp)
        theirs = ExpenseClaim.objects.create(title="t", amount=5, submitted_by=self.other)
        self.as_user(self.emp)
        res = self.client.post(f"/api/expenses/claims/{mine.id}/documents/", {"file": up("r.png", png())}, format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        did = res.data["documents"][0]["id"]
        self.assertEqual(len(self.client.get(f"/api/expenses/claims/{mine.id}/documents/").data), 1)
        self.assertEqual(self.client.get(f"/api/expenses/documents/{did}/file/").status_code, 200)
        # someone else's claim: indistinguishable from "not found"
        self.assertEqual(self.client.post(f"/api/expenses/claims/{theirs.id}/documents/", {"file": up("r.png", png((4, 4, 4)))},
                                          format="multipart").status_code, 404)
        self.assertEqual(self.client.get(f"/api/expenses/claims/{theirs.id}/documents/").status_code, 404)
        # claims list exposes the attachments
        self.assertEqual(len(self.client.get("/api/expenses/claims/").data[0]["documents"]), 1)
        # other staff member cannot open it
        self.as_user(self.other)
        self.assertEqual(self.client.get(f"/api/expenses/documents/{did}/file/").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/expenses/documents/{did}/").status_code, 404)
        # once reviewed, staff can no longer change evidence
        mine.review(self.admin, "APPROVED")
        self.as_user(self.emp)
        self.assertEqual(self.client.post(f"/api/expenses/claims/{mine.id}/documents/", {"file": up("r2.png", png((8, 8, 8)))},
                                          format="multipart").status_code, 400)
        self.assertEqual(self.client.delete(f"/api/expenses/documents/{did}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/expenses/documents/{did}/file/").status_code, 200)  # can still view
        # admin sees it in approvals
        self.as_user(self.admin)
        rows = {r["id"]: r for r in self.client.get("/api/expenses/admin/claims/").data}
        self.assertEqual(len(rows[mine.id]["documents"]), 1)

    def test_staff_cannot_link_doc_to_ledger_expense(self):
        mine = ExpenseClaim.objects.create(title="m", amount=5, submitted_by=self.emp)
        e = self.mk()
        self.as_user(self.emp)
        did = self.client.post(f"/api/expenses/claims/{mine.id}/documents/", {"file": up("r.png", png())},
                               format="multipart").data["documents"][0]["id"]
        res = self.client.patch(f"/api/expenses/documents/{did}/", {"expense": e.id}, format="json")
        self.assertEqual(res.status_code, 403)

    # ---- signed links
    def link(self, path, params=None, user=None):
        if user:
            self.as_user(user)
        return self.client.post("/api/expenses/link/", {"path": path, "params": params or {}}, format="json")

    def test_signed_link_lets_a_browser_download_without_the_header(self):
        self.upload()
        d = ExpenseDocument.objects.get()
        res = self.link(f"/api/expenses/documents/{d.id}/file/", {"download": 1})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["expires_in"], 300)
        url = res.data["url"].split("testserver")[1]
        self.as_user(None)
        got = self.client.get(url)
        self.assertEqual(got.status_code, 200)
        self.assertIn("attachment", got["Content-Disposition"])

    def test_signed_link_is_bound_to_path_user_and_time(self):
        self.upload()
        self.upload("b.png", png((9, 9, 9)))
        d1, d2 = ExpenseDocument.objects.order_by("id")
        url1 = self.link(f"/api/expenses/documents/{d1.id}/file/").data["url"].split("testserver")[1]
        token = url1.split("t=")[1]
        self.as_user(None)
        self.assertEqual(self.client.get(f"/api/expenses/documents/{d2.id}/file/?t={token}").status_code, 401)  # other path
        self.assertEqual(self.client.get(f"/api/expenses/documents/{d1.id}/file/?t={token}x").status_code, 401)  # tampered
        with override_settings(EXPENSE_LINK_TTL_SECONDS=-1):
            self.assertEqual(self.client.get(url1).status_code, 401)  # expired
        # a staff member's link does not grant admin-only access
        link = self.link(f"/api/expenses/documents/{d1.id}/file/", user=self.emp)
        self.as_user(None)
        self.assertEqual(self.client.get(link.data["url"].split("testserver")[1]).status_code, 404)

    def test_link_losing_admin_rights_stops_working_immediately(self):
        boss2 = User.objects.create_superuser("boss2", password="x")
        url = self.link("/api/expenses/export/", {"format": "csv"}, user=boss2).data["url"].split("testserver")[1]
        self.as_user(None)
        self.assertEqual(self.client.get(url).status_code, 200)
        boss2.is_superuser = boss2.is_staff = False
        boss2.save()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_link_only_for_whitelisted_paths(self):
        for bad in ("/api/expenses/", "/api/auth/me/", "/admin/", "http://evil.test/x", "/api/expenses/documents/1/file/../../x"):
            self.assertEqual(self.link(bad).status_code, 400, bad)
        self.assertEqual(self.client.post("/api/expenses/link/", {"path": "/api/expenses/export/", "params": "x"}, format="json").status_code, 400)

    def test_legacy_receipt_is_protected(self):
        e = self.mk()
        e.receipt.save("old.pdf", SimpleUploadedFile("old.pdf", pdf()), save=True)
        self.addCleanup(lambda: e.receipt.delete(save=False))
        self.assertEqual(self.client.get(f"/api/expenses/{e.id}/").data["receipt"], f"/api/expenses/{e.id}/receipt/")
        self.assertEqual(self.client.get(f"/api/expenses/{e.id}/receipt/").status_code, 200)
        self.as_user(self.emp)
        self.assertEqual(self.client.get(f"/api/expenses/{e.id}/receipt/").status_code, 404)
        self.as_user(None)
        self.assertEqual(self.client.get(f"/api/expenses/{e.id}/receipt/").status_code, 401)


# ===================================================================== zip
class ZipExportTests(FinanceBase):
    def test_zip_of_selected_expenses_with_manifest(self):
        e1, e2, e3 = self.mk(title="Laptop", vendor_name="Dell"), self.mk(title="Chair"), self.mk(title="Not selected")
        self.upload("inv.pdf", pdf(["1"]), expense=e1.id)
        self.upload("inv.png", png((5, 5, 5)), expense=e1.id)
        self.upload("chair.png", png((6, 6, 6)), expense=e2.id)
        self.upload("other.png", png((7, 7, 7)), expense=e3.id)
        res = self.client.get(f"/api/expenses/documents/zip/?ids={e1.id},{e2.id}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/zip")
        z = zipfile.ZipFile(io.BytesIO(res.content))
        names = z.namelist()
        self.assertEqual(len(names), 4)  # 3 documents + manifest
        self.assertTrue(any(n.endswith("/inv.pdf") and n.startswith(f"{e1.id}-Laptop") for n in names), names)
        self.assertNotIn("other.png", " ".join(names))
        self.assertIn("Dell", z.read("manifest.csv").decode("utf-8-sig"))
        self.assertTrue(ExpenseAuditLog.objects.filter(action="DOC_ZIP").exists())

    def test_zip_duplicate_names_and_validation(self):
        e = self.mk()
        self.upload("same.png", png((1, 2, 3)), expense=e.id)
        self.upload("same.png", png((3, 2, 1)), expense=e.id)
        z = zipfile.ZipFile(io.BytesIO(self.client.get(f"/api/expenses/documents/zip/?ids={e.id}").content))
        self.assertEqual(len([n for n in z.namelist() if n != "manifest.csv"]), 2)
        self.assertEqual(self.client.get("/api/expenses/documents/zip/").status_code, 400)
        self.assertEqual(self.client.get(f"/api/expenses/documents/zip/?ids={self.mk().id}").status_code, 404)

    def test_zip_by_signed_link(self):
        e = self.mk()
        self.upload(expense=e.id)
        url = self.client.post("/api/expenses/link/", {"path": "/api/expenses/documents/zip/", "params": {"ids": str(e.id)}},
                               format="json").data["url"].split("testserver")[1]
        self.as_user(None)
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/zip")


# ===================================================================== GST + duplicates
class GstTests(FinanceBase):
    def post(self, **kw):
        body = dict(title="Laptop", amount="11800", category="OTHER", vendor_name="Acme", invoice_number="INV-1",
                    vendor_gstin=GSTIN, taxable_amount="10000", cgst="900", sgst="900")
        body.update(kw)
        return self.client.post("/api/expenses/", body, format="json")

    def test_valid_intra_state_invoice_is_saved_and_lower_cased_gstin_normalised(self):
        res = self.post(vendor_gstin=GSTIN.lower())
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["vendor_gstin"], GSTIN)
        self.assertEqual(Decimal(res.data["tax_total"]), Decimal("1800"))

    def test_valid_inter_state_igst(self):
        res = self.post(cgst=None, sgst=None, igst="1800", invoice_number="INV-2")
        self.assertEqual(res.status_code, 201, res.data)

    def test_bad_gstins_rejected(self):
        for bad in ("27AAPFU0939F1ZX", "SHORT", "99AAPFU0939F1ZV", "27aapfu0939f1z", GSTIN[:-1] + "!"):
            res = self.post(vendor_gstin=bad)
            self.assertEqual(res.status_code, 400, bad)
            self.assertIn("vendor_gstin", res.data)

    def test_tax_rules(self):
        self.assertIn("igst", self.post(igst="1800", cgst="900", sgst="900").data)
        self.assertIn("sgst", self.post(cgst="900", sgst="500", amount="11400").data)
        self.assertIn("amount", self.post(amount="9999").data)
        self.assertIn("cgst", self.post(cgst="-5").data)
        self.assertEqual(self.post(amount="11800.50", invoice_number="R1").status_code, 201)  # <= 1.00 round-off ok

    def test_gst_fields_are_optional_for_ordinary_expenses(self):
        res = self.client.post("/api/expenses/", {"title": "Tea", "amount": "50"}, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["vendor_gstin"], "")
        self.assertIsNone(res.data["cgst"])

    def test_duplicate_invoice_blocked_unless_confirmed(self):
        self.assertEqual(self.post().status_code, 201)
        res = self.post(title="Again", invoice_number="inv 1")   # normalised match
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["code"], "duplicate_invoice")
        self.assertEqual(res.data["duplicates"][0]["strength"], "STRONG")
        self.assertEqual(Expense.objects.count(), 1)
        self.assertEqual(self.post(title="Again", allow_duplicate="true").status_code, 201)
        self.assertEqual(Expense.objects.count(), 2)

    def test_same_invoice_number_from_different_vendor_is_fine(self):
        self.post()
        self.assertEqual(self.post(vendor_gstin=GSTIN_2, vendor_name="Other Co").status_code, 201)

    def test_possible_duplicate_is_reported_but_not_blocking(self):
        body = {"title": "Cab", "amount": "450", "date": str(timezone.localdate())}
        self.client.post("/api/expenses/", body, format="json")
        res = self.client.post("/api/expenses/", body, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["duplicates"][0]["strength"], "POSSIBLE")

    def test_editing_into_a_duplicate_is_blocked(self):
        self.post()
        other = self.post(invoice_number="INV-9").data["id"]
        res = self.client.patch(f"/api/expenses/{other}/", {"invoice_number": "INV-1"}, format="json")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.client.patch(f"/api/expenses/{other}/", {"invoice_number": "INV-1", "allow_duplicate": "true"},
                                           format="json").status_code, 200)
        # saving an expense against itself is not a duplicate
        self.assertEqual(self.client.patch(f"/api/expenses/{other}/", {"vendor_name": "Acme"}, format="json").status_code, 200)

    def test_check_duplicate_endpoint(self):
        self.post()
        res = self.client.get("/api/expenses/check-duplicate/", {"invoice_number": "INV-1", "vendor_gstin": GSTIN})
        self.assertTrue(res.data["blocking"])
        res = self.client.get("/api/expenses/check-duplicate/", {"invoice_number": "NEW-7", "vendor_gstin": GSTIN})
        self.assertEqual((res.data["blocking"], res.data["duplicates"]), (False, []))
        self.assertEqual(self.client.get("/api/expenses/check-duplicate/?date=31-12-2026").status_code, 400)


# ===================================================================== OCR
class OcrTests(FinanceBase):
    def test_parser_extracts_fields_from_text(self):
        r = services.parse_invoice_text("\n".join(INVOICE_LINES))
        f = r["fields"]
        self.assertEqual(f["vendor_gstin"], GSTIN)
        self.assertEqual(f["invoice_number"], "INV-2024/0042")
        self.assertEqual(f["invoice_date"], "2026-03-15")
        self.assertEqual((f["taxable_amount"], f["cgst"], f["sgst"], f["amount"]), ("10000.00", "900.00", "900.00", "11800.00"))
        self.assertEqual(f["vendor_name"], "ACME TRADERS PVT LTD")
        self.assertEqual(r["warnings"], [])

    def test_parser_handles_igst_indian_commas_and_month_names(self):
        r = services.parse_invoice_text("Sharma & Sons\nGSTIN " + GSTIN_2 + "\nBill No. B-77\nDate 5 Jan 2026\n"
                                        "Sub Total 1,00,000.00\nIGST @18% 18,000.00\nTotal Amount 1,18,000.00")
        f = r["fields"]
        self.assertEqual((f["invoice_number"], f["invoice_date"], f["igst"], f["amount"]),
                         ("B-77", "2026-01-05", "18000.00", "118000.00"))
        self.assertNotIn("cgst", f)

    def test_parser_flags_bad_gstin_and_mismatched_totals(self):
        r = services.parse_invoice_text("Shop\n27AAPFU0939F1ZX\nTaxable 100.00\nCGST 9.00\nSGST 9.00\nGrand Total 500.00")
        self.assertEqual(len(r["warnings"]), 2)

    def test_gstin_ocr_repair_is_checksum_guarded(self):
        self.assertEqual(services.repair_gstin("27AAPFUO939F1ZV"), GSTIN)
        self.assertIsNone(services.repair_gstin("27AAPFUO939F1ZX"))   # would need a guess -> refuse
        self.assertIsNone(services.repair_gstin("TOOSHORT"))

    def test_parser_never_crashes_on_garbage(self):
        for text in ("", "   \n\n", "%%%%", "total", "Invoice No:", "99/99/9999 ??"):
            self.assertIsInstance(services.parse_invoice_text(text)["fields"], dict)

    def test_extract_endpoint_from_text_pdf(self):
        res = self.client.post("/api/expenses/documents/extract/", {"file": up("inv.pdf", pdf(INVOICE_LINES))}, format="multipart")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data["available"])
        self.assertEqual(res.data["fields"]["vendor_gstin"], GSTIN)
        self.assertEqual(res.data["fields"]["amount"], "11800.00")
        self.assertEqual(ExpenseDocument.objects.count(), 0)   # stateless: nothing stored

    def test_extract_reports_duplicates(self):
        self.mk(title="Acme purchase", vendor_name="ACME TRADERS PVT LTD", invoice_number="INV-2024/0042", vendor_gstin=GSTIN)
        res = self.client.post("/api/expenses/documents/extract/", {"file": up("inv.pdf", pdf(INVOICE_LINES))}, format="multipart")
        self.assertEqual(res.data["duplicates"][0]["strength"], "STRONG")

    def test_extract_on_stored_document(self):
        self.upload("inv.pdf", pdf(INVOICE_LINES))
        d = ExpenseDocument.objects.get()
        res = self.client.post(f"/api/expenses/documents/{d.id}/extract/")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["fields"]["invoice_number"], "INV-2024/0042")

    def test_extract_without_ocr_engine_degrades_gracefully(self):
        with mock.patch.object(services, "extract_text", side_effect=services.OCRUnavailable("OCR is not installed on this server.")):
            res = self.client.post("/api/expenses/documents/extract/", {"file": up("a.png", png())}, format="multipart")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data["available"])
        self.assertIn("manually", res.data["detail"])

    def test_extract_blank_image_says_nothing_found(self):
        with mock.patch.object(services, "extract_text", return_value="  "):
            res = self.client.post("/api/expenses/documents/extract/", {"file": up("a.png", png())}, format="multipart")
        self.assertFalse(res.data["has_text"])
        self.assertEqual(res.data["fields"], {})

    def test_extract_rejects_bad_file_and_staff(self):
        res = self.client.post("/api/expenses/documents/extract/", {"file": up("a.exe", b"MZ")}, format="multipart")
        self.assertEqual(res.status_code, 400)
        self.as_user(self.emp)
        self.assertEqual(self.client.post("/api/expenses/documents/extract/", {}, format="multipart").status_code, 403)

    @skipUnless(shutil.which("tesseract"), "tesseract binary not installed")
    def test_real_image_ocr_end_to_end(self):
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (1100, 620), "white")
        d = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=34)
        for i, line in enumerate(INVOICE_LINES):
            d.text((40, 30 + i * 60), line, fill="black", font=font)
        b = io.BytesIO()
        img.save(b, "PNG")
        res = self.client.post("/api/expenses/documents/extract/", {"file": up("scan.png", b.getvalue())}, format="multipart")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data["available"])
        f = res.data["fields"]
        self.assertEqual(f.get("vendor_gstin"), GSTIN, res.data)   # OCR read the 0 as O; repaired via checksum
        self.assertTrue(any("corrected" in w for w in res.data["warnings"]), res.data)
        self.assertEqual(f.get("amount"), "11800.00", res.data)
        self.assertIn("INV-2024", f.get("invoice_number", ""), res.data)


# ===================================================================== categories
class CategoryTests(FinanceBase):
    def test_existing_categories_are_seeded_and_valid(self):
        keys = {c["key"] for c in self.client.get("/api/expenses/categories/").data}
        self.assertEqual(keys, {k for k, _ in Expense.CATEGORY_CHOICES})
        row = self.client.get("/api/expenses/categories/").data[0]
        self.assertIn("label", row)  # old consumers read key + label

    def test_create_use_and_validate(self):
        res = self.client.post("/api/expenses/categories/", {"key": "legal", "label": "Legal Fees"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["key"], "LEGAL")
        self.assertEqual(self.client.post("/api/expenses/", {"title": "Notary", "amount": "10", "category": "LEGAL"}, format="json").status_code, 201)
        self.assertEqual(self.client.post("/api/expenses/", {"title": "x", "amount": "10", "category": "NOPE"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/expenses/categories/", {"key": "LEGAL", "label": "Dup"}, format="json").status_code, 400)
        for bad in ("1X", "A B", "", "A" * 30):
            self.assertEqual(self.client.post("/api/expenses/categories/", {"key": bad, "label": "x"}, format="json").status_code, 400, bad)
        self.assertEqual(self.client.post("/api/expenses/categories/", {"key": "OKAY", "label": "  "}, format="json").status_code, 400)

    def test_deactivate_hides_from_new_entries_but_keeps_history_editable(self):
        cat = ExpenseCategory.objects.get(key="FOOD")
        e = self.mk(category="FOOD")
        self.assertEqual(self.client.patch(f"/api/expenses/categories/{cat.id}/", {"is_active": False}, format="json").status_code, 200)
        self.assertNotIn("FOOD", {c["key"] for c in self.client.get("/api/expenses/categories/").data})
        self.assertIn("FOOD", {c["key"] for c in self.client.get("/api/expenses/categories/?all=1").data})
        self.assertEqual(self.client.post("/api/expenses/", {"title": "x", "amount": "5", "category": "FOOD"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(f"/api/expenses/{e.id}/", {"notes": "edited"}, format="json").status_code, 200)

    def test_delete_rules(self):
        food, other = ExpenseCategory.objects.get(key="FOOD"), ExpenseCategory.objects.get(key="OTHER")
        self.mk(category="FOOD")
        res = self.client.delete(f"/api/expenses/categories/{food.id}/")
        self.assertEqual((res.status_code, res.data["code"]), (409, "category_in_use"))
        self.assertEqual(self.client.delete(f"/api/expenses/categories/{other.id}/").status_code, 400)
        self.assertEqual(self.client.patch(f"/api/expenses/categories/{other.id}/", {"is_active": False}, format="json").status_code, 400)
        unused = ExpenseCategory.objects.get(key="MARKETING")
        self.assertEqual(self.client.delete(f"/api/expenses/categories/{unused.id}/").status_code, 204)

    def test_key_is_immutable_label_editable(self):
        cat = ExpenseCategory.objects.get(key="RENT")
        self.assertEqual(self.client.patch(f"/api/expenses/categories/{cat.id}/", {"key": "LEASE"}, format="json").status_code, 400)
        res = self.client.patch(f"/api/expenses/categories/{cat.id}/", {"label": "Office Rent"}, format="json")
        self.assertEqual(res.data["label"], "Office Rent")

    def test_staff_cannot_manage_categories(self):
        self.as_user(self.emp)
        self.assertEqual(self.client.post("/api/expenses/categories/", {"key": "XX", "label": "x"}, format="json").status_code, 403)
        self.assertEqual(self.client.patch("/api/expenses/categories/1/", {"label": "x"}, format="json").status_code, 403)

    def test_staff_claim_categories_unchanged(self):
        self.as_user(self.emp)
        res = self.client.post("/api/expenses/claims/", {"title": "x", "amount": "5", "category": "YACHT"}, format="json")
        self.assertEqual(res.status_code, 400)


# ===================================================================== budgets
class BudgetTests(FinanceBase):
    def test_upsert_status_levels_and_summary(self):
        res = self.client.post("/api/expenses/budgets/", {"project": self.proj.id, "amount": "10000", "alert_percent": 80}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        row = lambda: next(r for r in self.client.get("/api/expenses/summary/").data["by_project"] if r["project"] == self.proj.id)
        self.assertEqual(row()["status"], "OK")
        self.mk(project=self.proj, amount=Decimal("5000"))
        self.assertEqual((row()["status"], row()["percent"], row()["remaining"]), ("OK", 50.0, 5000.0))
        self.mk(project=self.proj, amount=Decimal("3500"))
        self.assertEqual(row()["status"], "WARNING")
        self.mk(project=self.proj, amount=Decimal("2000"))
        self.assertEqual((row()["status"], row()["remaining"]), ("OVER", -500.0))
        s = self.client.get("/api/expenses/summary/").data
        self.assertEqual(s["budget_alert_count"], 1)
        # upsert, not duplicate
        res = self.client.post("/api/expenses/budgets/", {"project": self.proj.id, "amount": "50000"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(ProjectBudget.objects.count(), 1)
        self.assertEqual(row()["status"], "OK")

    def test_project_without_budget_is_listed(self):
        self.mk(project=self.proj, amount=Decimal("700"))
        r = self.client.get("/api/expenses/budgets/").data[0]
        self.assertEqual((r["status"], r["budget"], r["spent"]), ("NO_BUDGET", None, 700.0))

    def test_validation_delete_and_permissions(self):
        for bad in ({"project": self.proj.id, "amount": "0"}, {"project": self.proj.id, "amount": "5", "alert_percent": 0},
                    {"project": self.proj.id, "amount": "5", "alert_percent": 150}, {"project": 9999, "amount": "5"}, {"amount": "5"}):
            self.assertEqual(self.client.post("/api/expenses/budgets/", bad, format="json").status_code, 400, bad)
        b = self.client.post("/api/expenses/budgets/", {"project": self.proj.id, "amount": "5"}, format="json").data
        self.as_user(self.emp)
        self.assertEqual(self.client.get("/api/expenses/budgets/").status_code, 403)
        self.assertEqual(self.client.delete(f"/api/expenses/budgets/{b['id']}/").status_code, 403)
        self.as_user(self.admin)
        self.assertEqual(self.client.delete(f"/api/expenses/budgets/{b['id']}/").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/expenses/budgets/{b['id']}/").status_code, 404)

    def test_claims_do_not_count_against_budget(self):
        ProjectBudget.objects.create(project=self.proj, amount=100)
        ExpenseClaim.objects.create(title="c", amount=999, submitted_by=self.emp, project=self.proj, status="APPROVED")
        self.assertEqual(self.client.get("/api/expenses/budgets/").data[0]["spent"], 0.0)


# ===================================================================== recurring
class RecurringTests(FinanceBase):
    def mkrec(self, **kw):
        body = dict(title="Office rent", amount="25000", category="RENT", frequency="MONTHLY",
                    start_date=str(timezone.localdate()))
        body.update(kw)
        return self.client.post("/api/expenses/recurring/", body, format="json")

    def test_run_generates_once_and_is_idempotent(self):
        r = self.mkrec()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.client.post("/api/expenses/recurring/run/").data["created"], 1)
        self.assertEqual(self.client.post("/api/expenses/recurring/run/").data["created"], 0)
        e = Expense.objects.get()
        self.assertEqual((e.title, e.amount, e.category, e.date), ("Office rent", Decimal("25000"), "RENT", timezone.localdate()))
        self.assertEqual(e.recurring_source_id, r.data["id"])
        self.assertTrue(ExpenseAuditLog.objects.filter(action="RECURRING_GENERATED").exists())
        rec = RecurringExpense.objects.get()
        self.assertGreater(rec.next_run, timezone.localdate())
        self.assertEqual(rec.last_run, timezone.localdate())

    def test_future_start_does_not_generate(self):
        self.mkrec(start_date=str(timezone.localdate() + timedelta(days=10)))
        self.assertEqual(self.client.post("/api/expenses/recurring/run/").data["created"], 0)

    def test_catches_up_missed_months(self):
        start = timezone.localdate().replace(day=1) - timedelta(days=75)
        self.mkrec(start_date=str(start))
        n = self.client.post("/api/expenses/recurring/run/").data["created"]
        self.assertGreaterEqual(n, 3)
        self.assertEqual(Expense.objects.filter(recurring_source__isnull=False).values("date").distinct().count(), n)

    def test_paused_not_run_and_end_date_deactivates(self):
        r = self.mkrec(start_date=str(timezone.localdate() - timedelta(days=40)), end_date=str(timezone.localdate() - timedelta(days=5)))
        self.client.post("/api/expenses/recurring/run/")
        rec = RecurringExpense.objects.get(pk=r.data["id"])
        self.assertFalse(rec.is_active)
        self.assertTrue(all(e.date <= rec.end_date for e in Expense.objects.all()))
        p = self.mkrec(title="Paused")
        self.client.patch(f"/api/expenses/recurring/{p.data['id']}/", {"is_active": False}, format="json")
        before = Expense.objects.count()
        self.client.post("/api/expenses/recurring/run/")
        self.assertEqual(Expense.objects.count(), before)

    def test_schedule_arithmetic(self):
        from datetime import date

        r = RecurringExpense(frequency="MONTHLY", start_date=date(2026, 1, 31))
        d = date(2026, 1, 31)
        seen = []
        for _ in range(4):
            d = r.advance(d)
            seen.append(d)
        self.assertEqual(seen, [date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30), date(2026, 5, 31)])
        self.assertEqual(RecurringExpense(frequency="WEEKLY", start_date=date(2026, 1, 1)).advance(date(2026, 1, 1)), date(2026, 1, 8))
        self.assertEqual(RecurringExpense(frequency="QUARTERLY", start_date=date(2026, 11, 15)).advance(date(2026, 11, 15)), date(2027, 2, 15))
        self.assertEqual(RecurringExpense(frequency="YEARLY", start_date=date(2024, 2, 29)).advance(date(2024, 2, 29)), date(2025, 2, 28))

    def test_deleting_template_keeps_generated_expenses(self):
        r = self.mkrec()
        self.client.post("/api/expenses/recurring/run/")
        self.assertEqual(self.client.delete(f"/api/expenses/recurring/{r.data['id']}/").status_code, 204)
        self.assertEqual(Expense.objects.count(), 1)
        self.assertIsNone(Expense.objects.get().recurring_source)

    def test_validation_and_permissions(self):
        self.assertEqual(self.mkrec(amount="0").status_code, 400)
        self.assertEqual(self.mkrec(frequency="DAILY").status_code, 400)
        self.assertEqual(self.mkrec(category="NOPE").status_code, 400)
        self.assertEqual(self.mkrec(end_date="2000-01-01").status_code, 400)
        self.assertEqual(self.mkrec(title="  ").status_code, 400)
        self.as_user(self.emp)
        self.assertEqual(self.client.get("/api/expenses/recurring/").status_code, 403)
        self.assertEqual(self.client.post("/api/expenses/recurring/run/").status_code, 403)

    def test_management_command_runs_due_items(self):
        from django.core.management import call_command

        self.mkrec()
        out = io.StringIO()
        call_command("run_recurring_expenses", stdout=out)
        self.assertEqual(Expense.objects.count(), 1)
        self.assertIn("1", out.getvalue())


# ===================================================================== alerts
class AlertTests(FinanceBase):
    def test_missing_invoice_alert_lifecycle(self):
        e = self.mk(title="Printer", category="SUPPLIES", date=timezone.localdate() - timedelta(days=9))
        salary = self.mk(title="Payroll", category="SALARY")   # exempt category
        res = self.client.get("/api/expenses/alerts/").data["missing_invoice"]
        self.assertEqual([i["id"] for i in res["items"]], [e.id])
        self.assertEqual(res["items"][0]["days_old"], 9)
        self.assertEqual(self.client.get("/api/expenses/summary/").data["missing_invoice_count"], 1)
        self.assertEqual(len(self.client.get("/api/expenses/?missing_invoice=true").data), 1)
        self.upload(expense=e.id)
        self.assertEqual(self.client.get("/api/expenses/alerts/").data["missing_invoice"]["count"], 0)
        ExpenseCategory.objects.filter(key="FOOD").update(requires_invoice=False)
        self.mk(title="Tea", category="FOOD")
        self.assertEqual(self.client.get("/api/expenses/alerts/").data["missing_invoice"]["count"], 0)
        self.assertNotIn(salary.id, [i["id"] for i in self.client.get("/api/expenses/alerts/").data["missing_invoice"]["items"]])

    def test_budget_and_duplicate_and_recurring_sections(self):
        ProjectBudget.objects.create(project=self.proj, amount=100, alert_percent=50)
        self.mk(project=self.proj, amount=Decimal("60"))
        self.mk(invoice_number="A1", vendor_gstin=GSTIN)
        self.mk(invoice_number="A1", vendor_gstin=GSTIN)
        RecurringExpense.objects.create(title="Rent", amount=1, next_run=timezone.localdate() + timedelta(days=3))
        a = self.client.get("/api/expenses/alerts/").data
        self.assertEqual(a["budget"][0]["status"], "WARNING")
        self.assertEqual(a["duplicate_invoices"][0]["n"], 2)
        self.assertEqual(len(a["recurring_due"]), 1)

    def test_staff_forbidden(self):
        self.as_user(self.emp)
        self.assertEqual(self.client.get("/api/expenses/alerts/").status_code, 403)


# ===================================================================== audit
class AuditTests(FinanceBase):
    def test_full_expense_lifecycle_is_logged(self):
        eid = self.client.post("/api/expenses/", {"title": "Chairs", "amount": "5000", "category": "SUPPLIES"}, format="json").data["id"]
        self.client.patch(f"/api/expenses/{eid}/", {"amount": "5500", "notes": "bulk"}, format="json")
        self.client.patch(f"/api/expenses/{eid}/", {"amount": "5500"}, format="json")  # no change -> no entry
        self.upload(expense=eid)
        self.client.delete(f"/api/expenses/{eid}/")
        actions = [a["action"] for a in self.client.get(f"/api/expenses/audit/?expense={eid}").data][::-1]
        self.assertEqual(actions, ["CREATE", "UPDATE", "DOC_UPLOAD", "DELETE"])
        upd = ExpenseAuditLog.objects.get(action="UPDATE")
        self.assertEqual(upd.details["changes"]["amount"], ["5000.00", "5500.00"])
        self.assertEqual(upd.actor_name, "boss")
        self.assertEqual(ExpenseAuditLog.objects.get(action="DELETE").details["snapshot"]["title"], "Chairs")  # history outlives the row

    def test_claim_decisions_are_logged(self):
        c = ExpenseClaim.objects.create(title="Taxi", amount=300, submitted_by=self.emp)
        self.client.post(f"/api/expenses/admin/claims/{c.id}/review/", {"status": "REJECTED", "note": "No bill"}, format="json")
        row = self.client.get(f"/api/expenses/audit/?claim={c.id}").data[0]
        self.assertEqual(row["action"], "CLAIM_REJECTED")
        self.assertEqual(row["details"]["note"], "No bill")

    def test_approval_flow_with_comments_still_works(self):
        c = ExpenseClaim.objects.create(title="Taxi", amount=300, submitted_by=self.emp)
        self.assertEqual(self.client.post(f"/api/expenses/admin/claims/{c.id}/review/", {"status": "REJECTED"}, format="json").status_code, 400)
        res = self.client.post(f"/api/expenses/admin/claims/{c.id}/review/", {"status": "APPROVED", "note": "ok, thanks"}, format="json")
        self.assertEqual((res.status_code, res.data["status"], res.data["review_note"]), (200, "APPROVED", "ok, thanks"))
        self.assertEqual(self.client.post(f"/api/expenses/admin/claims/{c.id}/review/", {"status": "APPROVED"}, format="json").status_code, 400)
        self.assertEqual(self.client.get(f"/api/expenses/admin/claims/{c.id}/history/").data[0]["note"], "ok, thanks")

    def test_category_budget_recurring_changes_logged(self):
        self.client.post("/api/expenses/categories/", {"key": "LEGAL", "label": "Legal"}, format="json")
        self.client.post("/api/expenses/budgets/", {"project": self.proj.id, "amount": "100"}, format="json")
        self.client.post("/api/expenses/recurring/", {"title": "Rent", "amount": "5", "category": "RENT"}, format="json")
        got = {a["entity_type"] for a in self.client.get("/api/expenses/audit/").data}
        self.assertEqual(got, {"CATEGORY", "BUDGET", "RECURRING"})

    def test_filters_pagination_and_permissions(self):
        for i in range(5):
            self.mk()
            services.audit(self.admin, "EXPENSE", i, "CREATE", f"Created {i}")
        self.assertEqual(len(self.client.get("/api/expenses/audit/?action=CREATE&entity_type=EXPENSE").data), 5)
        page = self.client.get("/api/expenses/audit/?page=1&page_size=2").data
        self.assertEqual((page["count"], len(page["results"]), page["total_pages"]), (5, 2, 3))
        self.assertEqual(len(self.client.get("/api/expenses/audit/?q=Created 3").data), 1)
        self.assertEqual(self.client.get("/api/expenses/audit/?from=garbage").status_code, 400)
        self.as_user(self.emp)
        self.assertEqual(self.client.get("/api/expenses/audit/").status_code, 403)


# ===================================================================== list / export
class ListAndExportTests(FinanceBase):
    def setUp(self):
        super().setUp()
        self.mk(title="Zeta rent", amount=Decimal("500"), category="RENT", date=timezone.localdate() - timedelta(days=3), vendor_name="Landlord")
        self.mk(title="Alpha pens", amount=Decimal("50"), category="SUPPLIES", payment_method="UPI", invoice_number="PEN-1")
        self.mk(title="Mid cab", amount=Decimal("120"), category="TRAVEL", project=self.proj)

    def titles(self, qs=""):
        return [e["title"] for e in self.client.get("/api/expenses/" + qs).data]

    def test_plain_list_is_unchanged_without_page_param(self):
        self.assertIsInstance(self.client.get("/api/expenses/").data, list)

    def test_pagination_shape_and_clamping(self):
        d = self.client.get("/api/expenses/?page=1&page_size=2").data
        self.assertEqual((d["count"], d["total_pages"], len(d["results"])), (3, 2, 2))
        self.assertEqual(len(self.client.get("/api/expenses/?page=99&page_size=2").data["results"]), 1)  # clamps to last page
        self.assertEqual(self.client.get("/api/expenses/?page=x").status_code, 400)

    def test_paginated_response_carries_filtered_total(self):
        d = self.client.get("/api/expenses/?page=1&page_size=1&category=RENT").data
        self.assertEqual((d["count"], d["total_amount"]), (1, 500.0))
        self.assertEqual(self.client.get("/api/expenses/?page=1").data["total_amount"], 670.0)

    def test_sorting(self):
        self.assertEqual(self.titles("?ordering=title"), ["Alpha pens", "Mid cab", "Zeta rent"])
        self.assertEqual(self.titles("?ordering=-amount"), ["Zeta rent", "Mid cab", "Alpha pens"])
        self.assertEqual(self.titles("?ordering=category"), ["Zeta rent", "Alpha pens", "Mid cab"])  # RENT < SUPPLIES < TRAVEL
        self.assertEqual(self.client.get("/api/expenses/?ordering=password").status_code, 400)
        self.assertEqual(self.client.get("/api/expenses/?ordering=-id;drop").status_code, 400)

    def test_filters_and_search(self):
        self.assertEqual(self.titles("?min_amount=100&max_amount=500"), ["Mid cab", "Zeta rent"])
        self.assertEqual(self.titles("?payment_method=UPI"), ["Alpha pens"])
        self.assertEqual(self.titles(f"?project={self.proj.id}"), ["Mid cab"])
        self.assertEqual(self.titles("?q=landlord"), ["Zeta rent"])
        self.assertEqual(self.titles("?q=PEN-1"), ["Alpha pens"])
        self.assertEqual(self.titles(f"?to={timezone.localdate() - timedelta(days=1)}"), ["Zeta rent"])
        self.assertEqual(len(self.titles("?has_document=true")), 0)
        self.assertEqual(len(self.titles("?has_document=false")), 3)
        for bad in ("?from=12/31/2026", "?min_amount=abc", "?to=2026-13-45"):
            self.assertEqual(self.client.get("/api/expenses/" + bad).status_code, 400, bad)
        self.assertEqual(self.titles("?project=abc"), [])

    def test_summary_keeps_every_legacy_key_and_adds_new_ones(self):
        s = self.client.get("/api/expenses/summary/").data
        for k in ("total", "pending_approval_amount", "approved_claims_amount", "rejected_claims_amount", "pending_claims_count",
                  "approved_claims_count", "rejected_claims_count", "count", "this_month_total", "this_month_count",
                  "last_month_total", "by_category", "by_category_month", "monthly"):
            self.assertIn(k, s)
        for k in ("by_project", "missing_invoice_count", "budget_alert_count", "last_month_count"):
            self.assertIn(k, s)
        self.assertIn("label", s["by_category"][0])
        self.assertEqual(s["count"], 3)

    def test_exports(self):
        csv_res = self.client.get("/api/expenses/export/?format=csv")
        text = csv_res.content.decode("utf-8-sig")
        self.assertIn("Vendor,Invoice No", text)
        self.assertIn("Zeta rent", text)
        self.assertEqual(len(self.client.get("/api/expenses/export/?format=csv&category=RENT").content.decode("utf-8-sig").strip().splitlines()), 2)
        x = self.client.get("/api/expenses/export/?format=xlsx")
        self.assertEqual(x["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        from openpyxl import load_workbook

        ws = load_workbook(io.BytesIO(x.content)).active
        self.assertEqual(ws.max_row, 4)
        self.assertIn("GSTIN", [c.value for c in ws[1]])
        p = self.client.get("/api/expenses/export/?format=pdf")
        self.assertTrue(p.content.startswith(b"%PDF"))
        self.assertEqual(self.client.get("/api/expenses/export/?format=exe").status_code, 400)
        self.assertTrue(ExpenseAuditLog.objects.filter(action="EXPORT").exists())

    def test_export_neutralises_formula_injection(self):
        self.mk(title='=HYPERLINK("http://evil","x")', notes="+cmd|' /C calc'!A0")
        text = self.client.get("/api/expenses/export/?format=csv").content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK", text)
        self.assertNotIn(',=HYPERLINK', text)
        from openpyxl import load_workbook

        ws = load_workbook(io.BytesIO(self.client.get("/api/expenses/export/?format=xlsx").content)).active
        self.assertFalse(any(isinstance(c.value, str) and c.value.startswith("=") for r in ws.iter_rows() for c in r))

    def test_export_by_signed_link_and_staff_forbidden(self):
        url = self.client.post("/api/expenses/link/", {"path": "/api/expenses/export/", "params": {"format": "xlsx", "category": "RENT"}},
                               format="json").data["url"].split("testserver")[1]
        self.as_user(None)
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.as_user(self.emp)
        self.assertEqual(self.client.get("/api/expenses/export/?format=csv").status_code, 403)


class PermissionMatrixTests(FinanceBase):
    def test_staff_blocked_everywhere_in_the_admin_surface(self):
        self.as_user(self.emp)
        gets = ["/api/expenses/", "/api/expenses/summary/", "/api/expenses/categories/", "/api/expenses/budgets/",
                "/api/expenses/recurring/", "/api/expenses/alerts/", "/api/expenses/audit/", "/api/expenses/documents/",
                "/api/expenses/export/", "/api/expenses/admin/claims/", "/api/expenses/check-duplicate/"]
        for url in gets:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        for url in ("/api/expenses/", "/api/expenses/categories/", "/api/expenses/budgets/", "/api/expenses/recurring/",
                    "/api/expenses/recurring/run/"):
            self.assertEqual(self.client.post(url, {}, format="json").status_code, 403, url)

    def test_hr_and_manager_are_not_expense_admins(self):
        from apps.accounts.models import EmployeeProfile

        for role in ("HR", "MANAGER"):
            u = User.objects.create_user(role.lower(), password="x")
            EmployeeProfile.objects.create(user=u, employee_id=role, role=role)
            self.as_user(u)
            self.assertEqual(self.client.get("/api/expenses/documents/").status_code, 403, role)
            self.assertEqual(self.client.get("/api/expenses/audit/").status_code, 403, role)


# ============================================================ database storage
class DatabaseStorageTests(FinanceBase):
    """Render's disk is wiped on every deploy, so the default backend keeps file
    bytes in PostgreSQL. These run against the real configured storage."""

    def use_storage(self):
        from .storage import DatabaseStorage

        return DatabaseStorage()

    def test_upload_download_roundtrip_without_touching_disk(self):
        from .models import StoredFile

        data = png((11, 22, 33))
        self.assertEqual(self.upload("a.png", data).status_code, 201)
        self.assertEqual(self.files_on_disk(), [])
        row = StoredFile.objects.get()
        self.assertEqual((row.size, bytes(row.content)), (len(data), data))
        d = ExpenseDocument.objects.get()
        res = self.client.get(f"/api/expenses/documents/{d.id}/file/")
        self.assertEqual(b"".join(res.streaming_content), data)
        self.assertEqual(self.client.get(f"/api/expenses/documents/{d.id}/file/?download=1").status_code, 200)

    def test_replace_delete_and_cascade_clean_up_rows(self):
        from .models import StoredFile

        e = self.mk()
        self.upload("a.png", png((1, 2, 3)), expense=e.id)
        d = ExpenseDocument.objects.get()
        new = pdf(["replacement"])
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.patch(f"/api/expenses/documents/{d.id}/", {"file": up("b.pdf", new)}, format="multipart")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(StoredFile.objects.count(), 1)
        self.assertEqual(bytes(StoredFile.objects.get().content), new)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.delete(f"/api/expenses/{e.id}/")
        self.assertEqual(StoredFile.objects.count(), 0)

    def test_zip_and_signed_link_work_from_database_storage(self):
        e = self.mk(title="Laptop")
        self.upload("inv.pdf", pdf(["x"]), expense=e.id)
        z = zipfile.ZipFile(io.BytesIO(self.client.get(f"/api/expenses/documents/zip/?ids={e.id}").content))
        self.assertIn("included", z.read("manifest.csv").decode("utf-8-sig"))
        self.assertTrue(z.read([n for n in z.namelist() if n.endswith("inv.pdf")][0]).startswith(b"%PDF"))
        d = ExpenseDocument.objects.get()
        url = self.client.post("/api/expenses/link/", {"path": f"/api/expenses/documents/{d.id}/file/"},
                               format="json").data["url"].split("testserver")[1]
        self.as_user(None)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_ocr_runs_on_a_database_stored_document(self):
        self.upload("inv.pdf", pdf(INVOICE_LINES))
        d = ExpenseDocument.objects.get()
        res = self.client.post(f"/api/expenses/documents/{d.id}/extract/")
        self.assertEqual(res.data["fields"]["vendor_gstin"], GSTIN)

    def test_a_lost_file_gives_a_clear_message_and_can_be_replaced(self):
        """Exactly what happened on Render with the old disk storage."""
        from .models import StoredFile

        self.upload("a.png", png((5, 5, 5)))
        d = ExpenseDocument.objects.get()
        StoredFile.objects.all().delete()   # simulate the bytes being gone
        res = self.client.get(f"/api/expenses/documents/{d.id}/file/")
        self.assertEqual(res.status_code, 404)
        self.assertIn("no longer available", res.data["detail"])
        fix = self.client.patch(f"/api/expenses/documents/{d.id}/", {"file": up("a2.png", png((6, 6, 6)))}, format="multipart")
        self.assertEqual(fix.status_code, 200, fix.data)
        self.assertEqual(self.client.get(f"/api/expenses/documents/{d.id}/file/").status_code, 200)

    def test_storage_contract(self):
        from django.core.files.base import ContentFile

        from .storage import DatabaseStorage

        s = DatabaseStorage()
        name = s.save("x/y.bin", ContentFile(b"hello"))
        self.assertTrue(s.exists(name))
        self.assertEqual((s.size(name), s.open(name).read()), (5, b"hello"))
        self.assertNotEqual(s.save("x/y.bin", ContentFile(b"other")), name)   # never overwrites silently
        s.delete(name)
        s.delete(name)                                                       # deleting twice is fine
        self.assertFalse(s.exists(name))
        with self.assertRaises(FileNotFoundError):
            s.open(name)
        with self.assertRaises(NotImplementedError):
            s.url(name)
