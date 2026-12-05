"""
Business logic for the Expense module: document validation, GST helpers,
invoice OCR, duplicate detection, audit logging, signed download links,
recurring expenses, budgets and alerts. Views stay thin and call into here.
"""
import hashlib
import io
import os
import re
import zipfile
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, ValidationError

from .models import (
    Expense,
    ExpenseAuditLog,
    ExpenseCategory,
    ExpenseDocument,
    ProjectBudget,
    RecurringExpense,
)

# ============================================================== categories
def category_keys(active_only=True):
    qs = ExpenseCategory.objects.all()
    if active_only:
        qs = qs.filter(is_active=True)
    return set(qs.values_list("key", flat=True))


def category_label(key):
    row = ExpenseCategory.objects.filter(key=key).only("label").first()
    if row:
        return row.label
    return dict(Expense.CATEGORY_CHOICES).get(key, key.title())


# ================================================================== audit
def audit(user, entity_type, entity_id, action, summary, details=None, expense_id=None, claim_id=None):
    return ExpenseAuditLog.objects.create(
        entity_type=entity_type,
        entity_id=entity_id,
        expense_id=expense_id,
        claim_id=claim_id,
        action=action,
        summary=str(summary)[:300],
        details=details or {},
        actor=user if getattr(user, "is_authenticated", False) else None,
        actor_name=(user.get_full_name() or user.username) if getattr(user, "is_authenticated", False) else "system",
    )


TRACKED_EXPENSE_FIELDS = [
    "title", "amount", "category", "payment_method", "date", "notes", "project_id",
    "vendor_name", "invoice_number", "invoice_date", "vendor_gstin",
    "taxable_amount", "cgst", "sgst", "igst",
]


def snapshot(expense):
    return {f: ("" if getattr(expense, f) is None else str(getattr(expense, f))) for f in TRACKED_EXPENSE_FIELDS}


def diff(before, after):
    return {k: [before[k], after[k]] for k in after if before.get(k) != after[k]}


# ================================================== document validation
ALLOWED_EXTENSIONS = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "pdf": "application/pdf",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
}
INLINE_PREVIEW_TYPES = {"image/jpeg", "image/png", "application/pdf"}
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def safe_name(name):
    name = os.path.basename((name or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    return (name or "document")[:200]


def _looks_like_xlsx(head, f):
    if not head.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(f) as z:
            names = z.namelist()
            if "[Content_Types].xml" not in names or not any(n.startswith("xl/") for n in names):
                return False
            # zip-bomb guard
            if sum(i.file_size for i in z.infolist()) > 150 * 1024 * 1024:
                return False
        return True
    except zipfile.BadZipFile:
        return False


def validate_document(upload):
    """Validate an uploaded file by name, size AND content (magic bytes).

    The client-supplied Content-Type is never trusted. Returns
    (clean_name, content_type, sha256). Raises DRF ValidationError.
    """
    max_bytes = settings.EXPENSE_DOCUMENT_MAX_BYTES
    name = safe_name(getattr(upload, "name", ""))
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError({"file": "Allowed file types: JPG, PNG, PDF, XLS, XLSX, CSV."})
    if upload.size == 0:
        raise ValidationError({"file": "The file is empty."})
    if upload.size > max_bytes:
        raise ValidationError({"file": f"File must be {max_bytes // (1024 * 1024)} MB or smaller."})

    upload.seek(0)
    head = upload.read(8192)
    upload.seek(0)
    ok = False
    if ext in ("jpg", "jpeg"):
        ok = head.startswith(b"\xff\xd8\xff")
    elif ext == "png":
        ok = head.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext == "pdf":
        ok = b"%PDF-" in head[:1024]
    elif ext == "xls":
        ok = head.startswith(_OLE_MAGIC)
    elif ext == "xlsx":
        ok = _looks_like_xlsx(head, upload)
        upload.seek(0)
    elif ext == "csv":
        ok = b"\x00" not in head
        if ok:
            try:
                head.decode("utf-8-sig")
            except UnicodeDecodeError:
                try:
                    head.decode("cp1252")
                except UnicodeDecodeError:
                    ok = False
    if not ok:
        raise ValidationError({"file": f"This file's contents do not match a valid .{ext} file."})

    if ext in ("jpg", "jpeg", "png"):
        try:
            from PIL import Image

            Image.open(upload).verify()
        except Exception:
            raise ValidationError({"file": "The image is corrupt or unreadable."})
        finally:
            upload.seek(0)

    h = hashlib.sha256()
    for chunk in upload.chunks():
        h.update(chunk)
    upload.seek(0)
    return name, ALLOWED_EXTENSIONS[ext], h.hexdigest()


def create_document(user, upload, *, expense=None, claim=None, doc_type="INVOICE"):
    cap = settings.EXPENSE_DOCUMENT_MAX_PER_RECORD
    parent = expense or claim
    if parent is not None and parent.documents.count() >= cap:
        raise ValidationError({"file": f"At most {cap} documents per record."})
    name, ctype, digest = validate_document(upload)
    doc = ExpenseDocument.objects.create(
        expense=expense, claim=claim, file=upload, original_name=name, content_type=ctype,
        size=upload.size, sha256=digest, doc_type=doc_type, uploaded_by=user,
    )
    audit(user, "DOCUMENT", doc.id, "DOC_UPLOAD", f"Uploaded {name}",
          {"size": doc.size, "sha256": digest},
          expense_id=expense.id if expense else None, claim_id=claim.id if claim else None)
    return doc


def replace_document_file(user, doc, upload):
    name, ctype, digest = validate_document(upload)
    old_name, old_path = doc.original_name, doc.file.name
    doc.file.save(upload.name, upload, save=False)
    doc.original_name, doc.content_type, doc.size, doc.sha256 = name, ctype, upload.size, digest
    doc.save()
    try:
        doc.file.storage.delete(old_path)
    except Exception:  # pragma: no cover - best effort cleanup
        pass
    audit(user, "DOCUMENT", doc.id, "DOC_REPLACE", f"Replaced {old_name} with {name}",
          {"sha256": digest}, expense_id=doc.expense_id, claim_id=doc.claim_id)
    return doc


def delete_document(user, doc):
    name, path = doc.original_name, doc.file.name
    expense_id, claim_id, pk = doc.expense_id, doc.claim_id, doc.id
    doc.delete()
    try:
        doc.file.storage.delete(path)
    except Exception:  # pragma: no cover
        pass
    audit(user, "DOCUMENT", pk, "DOC_DELETE", f"Deleted {name}", expense_id=expense_id, claim_id=claim_id)


# ================================================================== GST
_GST_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def gstin_checksum(first14):
    total = 0
    for i, ch in enumerate(first14):
        f = _GST_CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += f // 36 + f % 36
    return _GST_CHARS[(36 - total % 36) % 36]


def gstin_error(value):
    """None if `value` is a valid GSTIN, otherwise a message."""
    v = (value or "").strip().upper()
    if not GSTIN_RE.match(v):
        return "GSTIN must be 15 characters, e.g. 27AAPFU0939F1ZV."
    if not (1 <= int(v[:2]) <= 38 or v[:2] in ("97", "99")):
        return "GSTIN has an invalid state code."
    if gstin_checksum(v[:14]) != v[14]:
        return "GSTIN check digit is wrong - please re-check it."
    return None


def money(v):
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def gst_errors(data):
    """Cross-field GST rules. `data` has Decimal/None values. Returns {field: msg}."""
    errs = {}
    cgst, sgst, igst = data.get("cgst"), data.get("sgst"), data.get("igst")
    taxable, total = data.get("taxable_amount"), data.get("amount")
    if igst and (cgst or sgst):
        errs["igst"] = "IGST cannot be combined with CGST/SGST (inter-state vs intra-state)."
    if (cgst or sgst) and abs(money(cgst) - money(sgst)) > Decimal("0.02"):
        errs["sgst"] = "CGST and SGST must be equal."
    has_tax_breakup = taxable is not None and any(v is not None for v in (cgst, sgst, igst))
    if has_tax_breakup and total is not None:
        calc = money(taxable) + money(cgst) + money(sgst) + money(igst)
        if abs(calc - money(total)) > Decimal("1.00"):
            errs["amount"] = f"Amount should equal taxable + taxes ({calc})."
    return errs


# ============================================================ duplicates
def norm_invoice_no(v):
    return re.sub(r"[^A-Z0-9]", "", (v or "").upper())


def find_duplicate_expenses(*, invoice_number="", vendor_gstin="", vendor_name="", amount=None,
                            on_date=None, title="", exclude_id=None):
    """Return [{'reason', 'strength', expense fields}] for likely duplicates."""
    out, seen = [], set()

    def add(e, reason, strength):
        if e.id in seen:
            return
        seen.add(e.id)
        out.append({"expense_id": e.id, "title": e.title, "amount": str(e.amount), "date": e.date.isoformat(),
                    "invoice_number": e.invoice_number, "vendor_name": e.vendor_name,
                    "reason": reason, "strength": strength})

    base = Expense.objects.all()
    if exclude_id:
        base = base.exclude(pk=exclude_id)

    n = norm_invoice_no(invoice_number)
    if n:
        cand = base.exclude(invoice_number="")
        gst = (vendor_gstin or "").strip().upper()
        if gst:
            cand = cand.filter(vendor_gstin__iexact=gst)
        elif vendor_name:
            cand = cand.filter(vendor_name__iexact=vendor_name.strip())
        else:
            cand = cand.none()
        for e in cand:
            if norm_invoice_no(e.invoice_number) == n:
                add(e, "Same vendor and invoice number", "STRONG")

    if amount is not None and on_date:
        soft = base.filter(amount=amount, date=on_date)
        if vendor_name:
            soft = soft.filter(Q(vendor_name__iexact=vendor_name.strip()) | Q(title__iexact=title.strip()))
        elif title:
            soft = soft.filter(title__iexact=title.strip())
        else:
            soft = soft.none()
        for e in soft:
            add(e, "Same amount, date and vendor/title", "POSSIBLE")
    return out


def find_duplicate_files(sha256, exclude_doc_id=None):
    qs = ExpenseDocument.objects.filter(sha256=sha256).select_related("expense", "claim")
    if exclude_doc_id:
        qs = qs.exclude(pk=exclude_doc_id)
    return [{"document_id": d.id, "name": d.original_name,
             "expense_id": d.expense_id, "claim_id": d.claim_id,
             "reason": "Identical file already uploaded", "strength": "STRONG"} for d in qs[:5]]


# ================================================================== OCR
class OCRUnavailable(Exception):
    pass


def extract_text(upload, ext):
    """Raw text from a document. Images need the Tesseract binary."""
    upload.seek(0)
    data = upload.read()
    upload.seek(0)
    if ext == "pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
            return "\n".join((p.extract_text() or "") for p in reader.pages[:5])
        except Exception:
            return ""
    if ext in ("jpg", "jpeg", "png"):
        try:
            import pytesseract
            from PIL import Image, ImageOps

            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("L")
            if max(img.size) < 1400:  # small photos OCR far better when upscaled
                img = img.resize((img.width * 2, img.height * 2))
            return pytesseract.image_to_string(img, config="--psm 6")
        except ImportError:
            raise OCRUnavailable("OCR is not installed on this server.")
        except Exception as e:
            if e.__class__.__name__ == "TesseractNotFoundError":
                raise OCRUnavailable("Tesseract is not installed on this server.")
            raise
    if ext == "csv":
        return data[:200000].decode("utf-8-sig", errors="replace")
    if ext == "xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        lines = []
        for ws in wb.worksheets[:2]:
            for row in ws.iter_rows(max_row=200, values_only=True):
                lines.append("  ".join(str(c) for c in row if c is not None))
        return "\n".join(lines)
    return ""


_NUM = r"\d[\d,]*(?:\.\d{1,2})?"
_MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_INV_RE = re.compile(
    r"(?:tax\s+invoice|invoice|inv|bill)\s*(?:no\.?|number|num|#)\s*[:.\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,24})", re.I)
_GSTIN_FIND = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b"), "dmy"),
    (re.compile(r"\b(\d{1,2})[ \-]([A-Za-z]{3})[a-z]*[ \-,]+(\d{4})\b"), "dMy"),
]


_TO_DIGIT = str.maketrans("OQDIlSBZ", "00011582")
_TO_LETTER = {ord("0"): "O", ord("1"): "I", ord("5"): "S", ord("8"): "B", ord("2"): "Z"}
_DIGIT_SLOTS = {0, 1, 7, 8, 9, 10}
_LETTER_SLOTS = {2, 3, 4, 5, 6, 11}


def repair_gstin(token):
    """Fix typical OCR confusions (O/0, I/1, S/5, B/8, Z/2) using the GSTIN layout.
    Returns a GSTIN only if the repaired value passes the check digit, else None."""
    t = token.upper()
    if len(t) != 15:
        return None
    out = []
    for i, ch in enumerate(t):
        if i in _DIGIT_SLOTS:
            ch = ch.translate(_TO_DIGIT)
        elif i in _LETTER_SLOTS:
            ch = ch.translate(_TO_LETTER)
        out.append(ch)
    cand = "".join(out)
    return cand if gstin_error(cand) is None else None


def _line_amounts(line):
    """Numbers on a line, ignoring percentages (e.g. '@9%')."""
    out = []
    for m in re.finditer(_NUM, line):
        after = line[m.end():m.end() + 2].strip()
        if after.startswith("%"):
            continue
        try:
            out.append(Decimal(m.group().replace(",", "")))
        except Exception:
            pass
    return out


def _find_amount(lines, labels, exclude=()):
    for line in reversed(lines):
        low = line.lower()
        if any(re.search(l, low) for l in labels) and not any(re.search(x, low) for x in exclude):
            nums = _line_amounts(line)
            if nums:
                return nums[-1]
    return None


def _parse_dates(text):
    found = []
    for rx, kind in _DATE_PATTERNS:
        for m in rx.finditer(text):
            try:
                if kind == "ymd":
                    d = date(int(m[1]), int(m[2]), int(m[3]))
                elif kind == "dmy":
                    d = date(int(m[3]), int(m[2]), int(m[1]))
                else:
                    d = date(int(m[3]), _MONTHS[m[2][:3].lower()], int(m[1]))
                found.append((m.start(), d))
            except (ValueError, KeyError):
                continue
    return sorted(found)


def parse_invoice_text(text):
    """Heuristic extraction of invoice fields from OCR/PDF text.

    Always returns a dict; fields it cannot find are simply absent. Callers must
    treat the result as SUGGESTIONS for the user to confirm.
    """
    text = text or ""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    fields, warnings = {}, []

    gstins = [g for g in dict.fromkeys(_GSTIN_FIND.findall(text.upper()))]
    valid = [g for g in gstins if gstin_error(g) is None]
    for tok in re.findall(r"\b[0-9A-Za-z]{15}\b", text):
        fixed = repair_gstin(tok)
        if fixed and fixed not in valid and tok.upper() not in gstins:
            valid.append(fixed)
            warnings.append(f"GSTIN was corrected from OCR text ({tok.upper()} -> {fixed}) - please verify.")
    if valid:
        fields["vendor_gstin"] = valid[0]
    elif gstins:
        fields["vendor_gstin"] = gstins[0]
        warnings.append("GSTIN found but its check digit is invalid - verify it (OCR may have misread a character).")
    if len(valid) > 1:
        fields["buyer_gstin"] = valid[1]

    m = _INV_RE.search(text)
    if m:
        fields["invoice_number"] = m.group(1).strip(".-/")

    dates = _parse_dates(text)
    if dates:
        kw = [mm.start() for mm in re.finditer(r"(invoice\s*)?date", text, re.I)]
        pick = next((d for pos, d in dates if any(0 <= pos - k <= 40 for k in kw)), dates[0][1])
        fields["invoice_date"] = pick.isoformat()

    taxable = _find_amount(lines, [r"taxable", r"sub\s*-?total", r"net\s+amount"])
    cgst = _find_amount(lines, [r"\bcgst"])
    sgst = _find_amount(lines, [r"\bsgst", r"\butgst"])
    igst = _find_amount(lines, [r"\bigst"])
    total = _find_amount(lines, [r"grand\s+total", r"total\s+amount", r"invoice\s+total", r"amount\s+payable",
                                 r"net\s+payable", r"total\s+payable", r"^total\b"],
                         exclude=[r"taxable", r"total\s+(?:tax|gst)"])
    for key, val in (("taxable_amount", taxable), ("cgst", cgst), ("sgst", sgst), ("igst", igst), ("amount", total)):
        if val is not None:
            fields[key] = str(val)
    if "amount" not in fields:
        nums = [n for l in lines for n in _line_amounts(l)]
        if nums:
            fields["amount"] = str(max(nums))
            warnings.append("Total not labelled - used the largest amount on the page.")

    skip = re.compile(r"invoice|bill|gstin|date|original|duplicate|copy|cash\s*memo|^\W*$", re.I)
    for l in lines[:8]:
        if len(l) >= 3 and re.search(r"[A-Za-z]{3}", l) and not skip.search(l):
            fields["vendor_name"] = l[:200]
            break

    if all(k in fields for k in ("taxable_amount", "amount")) and any(k in fields for k in ("cgst", "sgst", "igst")):
        calc = sum(Decimal(fields.get(k, "0")) for k in ("taxable_amount", "cgst", "sgst", "igst"))
        if abs(calc - Decimal(fields["amount"])) > Decimal("1.00"):
            warnings.append("Taxable + taxes does not equal the total - please check the amounts.")
    return {"fields": fields, "warnings": warnings, "found": sorted(fields)}


# ============================================================ signed links
LINK_SALT = "expenses.download"


def make_link_token(user, path):
    return signing.dumps({"u": user.pk, "p": path}, salt=LINK_SALT)


def signed_url(request, user, path):
    token = make_link_token(user, path)
    return request.build_absolute_uri(path) + f"?t={token}"


class SignedLinkAuthentication(BaseAuthentication):
    """Lets a browser open a download using a short-lived, path-bound `?t=` token
    (so the app can hand a file to the OS viewer without exposing the API token).
    Roles are re-checked on every request, so revoking access works immediately."""

    def authenticate(self, request):
        token = request.query_params.get("t")
        if not token:
            return None
        try:
            payload = signing.loads(token, salt=LINK_SALT, max_age=settings.EXPENSE_LINK_TTL_SECONDS)
        except signing.BadSignature:
            raise AuthenticationFailed("This download link is invalid or has expired.")
        if payload.get("p") != request.path:
            raise AuthenticationFailed("This download link is not valid for this file.")
        user = get_user_model().objects.filter(pk=payload.get("u"), is_active=True).first()
        if not user:
            raise AuthenticationFailed("User not found.")
        return (user, None)


# ========================================================== recurring
def _clean_category(key):
    return key if key in category_keys(active_only=False) else "OTHER"


@transaction.atomic
def run_recurring(today=None, user=None):
    """Create ledger entries for every due recurring expense. Safe to call
    repeatedly: a (template, date) pair is only ever generated once."""
    today = today or timezone.localdate()
    created = []
    due = RecurringExpense.objects.select_for_update().filter(is_active=True, next_run__lte=today)
    for r in due:
        for _ in range(60):  # catch up missed periods, bounded
            if r.next_run > today or (r.end_date and r.next_run > r.end_date):
                break
            if not Expense.objects.filter(recurring_source=r, date=r.next_run).exists():
                e = Expense.objects.create(
                    title=r.title, amount=r.amount, category=_clean_category(r.category),
                    payment_method=r.payment_method, date=r.next_run, notes=r.notes,
                    project=r.project, vendor_name=r.vendor_name, recurring_source=r, created_by=r.created_by,
                )
                audit(user, "EXPENSE", e.id, "RECURRING_GENERATED",
                      f"Auto-created from recurring '{r.title}' for {r.next_run}",
                      {"recurring_id": r.id}, expense_id=e.id)
                created.append(e)
            r.last_run = r.next_run
            r.next_run = r.advance(r.next_run)
        if r.end_date and r.next_run > r.end_date:
            r.is_active = False
        r.save(update_fields=["last_run", "next_run", "is_active"])
    return created


# ======================================================== budgets / alerts
def budget_rows(expense_qs=None):
    """Project-wise spend vs budget (ledger expenses only)."""
    expense_qs = Expense.objects.all() if expense_qs is None else expense_qs
    spent = {r["project"]: r for r in expense_qs.filter(project__isnull=False)
             .values("project").annotate(total=Sum("amount"), count=Count("id"))}
    budgets = {b.project_id: b for b in ProjectBudget.objects.select_related("project")}
    from apps.projects.models import Project

    names = dict(Project.objects.filter(pk__in=set(spent) | set(budgets)).values_list("id", "name"))
    rows = []
    for pid in set(spent) | set(budgets):
        s = float(spent.get(pid, {}).get("total") or 0)
        b = budgets.get(pid)
        budget = float(b.amount) if b else None
        pct = round(s / budget * 100, 1) if budget else None
        if budget is None:
            status = "NO_BUDGET"
        elif s > budget:
            status = "OVER"
        elif pct >= b.alert_percent:
            status = "WARNING"
        else:
            status = "OK"
        rows.append({"project": pid, "budget_id": b.id if b else None,
                     "project_name": names.get(pid, f"Project {pid}"), "spent": s,
                     "count": spent.get(pid, {}).get("count", 0), "budget": budget, "percent": pct,
                     "remaining": None if budget is None else round(budget - s, 2),
                     "alert_percent": b.alert_percent if b else None, "status": status})
    rows.sort(key=lambda r: (-(r["percent"] or -1), -r["spent"]))
    return rows


def missing_invoice_qs():
    """Ledger expenses that should have an invoice but have no document/receipt."""
    exempt = set(ExpenseCategory.objects.filter(requires_invoice=False).values_list("key", flat=True))
    return (Expense.objects.annotate(doc_count=Count("documents"))
            .filter(doc_count=0).filter(Q(receipt="") | Q(receipt__isnull=True))
            .exclude(category__in=exempt))


def duplicate_groups():
    rows = (Expense.objects.exclude(invoice_number="").exclude(vendor_gstin="")
            .values("vendor_gstin", "invoice_number").annotate(n=Count("id")).filter(n__gt=1))
    return list(rows)
