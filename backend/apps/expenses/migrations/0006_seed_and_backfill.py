"""Data migration: nothing is deleted or rewritten.

1. Seed ExpenseCategory with the 10 categories that already existed, so every
   existing Expense.category / ExpenseClaim.category value stays valid.
2. Copy each legacy single `receipt` file into the new private document store.
   The original field and file are left untouched (reversible, non-destructive).
3. Backfill the audit log from existing claim decisions.
"""
import hashlib
import os
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.db import migrations

SEED = [
    ("SALARY", "Salary", False),
    ("RENT", "Rent", True),
    ("UTILITIES", "Utilities", True),
    ("TRAVEL", "Travel", True),
    ("FOOD", "Food", True),
    ("SUPPLIES", "Office Supplies", True),
    ("SOFTWARE", "Software", True),
    ("MARKETING", "Marketing", True),
    ("MAINTENANCE", "Maintenance", True),
    ("OTHER", "Other", False),
]
EXT_TYPES = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "pdf": "application/pdf",
    "webp": "image/webp",  # accepted by the old receipt validator
}


def forwards(apps, schema_editor):
    Category = apps.get_model("expenses", "ExpenseCategory")
    for i, (key, label, needs_invoice) in enumerate(SEED):
        Category.objects.get_or_create(
            key=key, defaults={"label": label, "requires_invoice": needs_invoice, "sort_order": (i + 1) * 10}
        )

    Expense = apps.get_model("expenses", "Expense")
    Claim = apps.get_model("expenses", "ExpenseClaim")
    Document = apps.get_model("expenses", "ExpenseDocument")

    # Always the local private folder here; 0007 then imports these into the
    # database store when that backend is active.
    fs = FileSystemStorage(location=str(settings.PRIVATE_MEDIA_ROOT))

    def copy(obj, parent_field, owner_field):
        name = obj.receipt.name
        base = os.path.basename(name)
        ext = base.rsplit(".", 1)[-1].lower() if "." in base else ""
        if ext not in EXT_TYPES:
            return
        try:
            with obj.receipt.open("rb") as fh:
                data = fh.read()
        except (FileNotFoundError, OSError, ValueError):
            return  # file already gone (e.g. ephemeral disk) - keep the DB row as is
        if Document.objects.filter(**{parent_field: obj, "original_name": base}).exists():
            return  # re-runnable
        stored = fs.save(f"legacy/{uuid.uuid4().hex}.{ext}", ContentFile(data))
        Document.objects.create(
            original_name=base[:200], content_type=EXT_TYPES[ext], size=len(data),
            sha256=hashlib.sha256(data).hexdigest(), doc_type="RECEIPT", file=stored,
            uploaded_by_id=getattr(obj, owner_field, None), **{parent_field: obj},
        )

    for e in Expense.objects.exclude(receipt="").exclude(receipt__isnull=True):
        copy(e, "expense", "created_by_id")
    for c in Claim.objects.exclude(receipt="").exclude(receipt__isnull=True):
        copy(c, "claim", "submitted_by_id")

    Review = apps.get_model("expenses", "ExpenseClaimReview")
    Audit = apps.get_model("expenses", "ExpenseAuditLog")
    for r in Review.objects.select_related("claim", "reviewed_by"):
        if Audit.objects.filter(entity_type="CLAIM", entity_id=r.claim_id, action=f"CLAIM_{r.status}",
                                details__backfill_review_id=r.id).exists():
            continue
        who = r.reviewed_by.username if r.reviewed_by else "unknown"
        a = Audit.objects.create(
            entity_type="CLAIM", entity_id=r.claim_id, claim_id=r.claim_id, action=f"CLAIM_{r.status}",
            summary=f'{r.status.title()} claim "{r.claim.title}" ({r.claim.amount})',
            details={"note": r.note, "backfill_review_id": r.id}, actor_id=r.reviewed_by_id, actor_name=who,
        )
        Audit.objects.filter(pk=a.pk).update(created_at=r.created_at)  # keep the original timestamp


class Migration(migrations.Migration):
    dependencies = [("expenses", "0005_finance_models")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
