import uuid
from decimal import Decimal

from django.conf import settings
from django.core.files.storage import storages
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone


def private_storage():
    """Private (never web-served) storage for expense documents.

    Configured in settings.STORAGES["expense_docs"], so it can be swapped for
    S3 / Supabase storage without touching this code.
    """
    return storages["expense_docs"]


def document_upload_path(instance, filename):
    # Random name: the original name is stored in the DB, never on disk.
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    return f"{timezone.now():%Y/%m}/{uuid.uuid4().hex}.{ext}"


class StoredFile(models.Model):
    """Bytes of a private document (see storage.DatabaseStorage)."""

    name = models.CharField(max_length=255, unique=True)
    content = models.BinaryField()
    size = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class ExpenseCategory(models.Model):
    """Admin-managed category. Expense.category stores `key`, so existing rows stay valid."""

    key = models.CharField(max_length=20, unique=True)
    label = models.CharField(max_length=60)
    is_active = models.BooleanField(default=True)
    requires_invoice = models.BooleanField(
        default=True, help_text="Expenses in this category raise a missing-invoice alert."
    )
    sort_order = models.PositiveIntegerField(default=100)

    class Meta:
        ordering = ["sort_order", "label"]
        verbose_name_plural = "expense categories"

    def __str__(self):
        return self.label


class Expense(models.Model):
    CATEGORY_CHOICES = [
        ("SALARY", "Salary"),
        ("RENT", "Rent"),
        ("UTILITIES", "Utilities"),
        ("TRAVEL", "Travel"),
        ("FOOD", "Food"),
        ("SUPPLIES", "Office Supplies"),
        ("SOFTWARE", "Software"),
        ("MARKETING", "Marketing"),
        ("MAINTENANCE", "Maintenance"),
        ("OTHER", "Other"),
    ]

    PAYMENT_CHOICES = [
        ("CASH", "Cash"),
        ("UPI", "UPI"),
        ("CARD", "Card"),
        ("BANK", "Bank Transfer"),
        ("CHEQUE", "Cheque"),
    ]

    title = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    # Validated against ExpenseCategory in the serializer (CATEGORY_CHOICES is
    # kept as the seed list and for ExpenseClaim).
    category = models.CharField(max_length=20, default="OTHER")
    payment_method = models.CharField(max_length=20, choices=PAYMENT_CHOICES, default="CASH")
    date = models.DateField(default=timezone.localdate)
    notes = models.TextField(blank=True)
    receipt = models.FileField(upload_to="expense_receipts/", null=True, blank=True)

    # GST invoice details (all optional). `amount` stays the invoice total.
    vendor_name = models.CharField(max_length=200, blank=True)
    invoice_number = models.CharField(max_length=60, blank=True)
    invoice_date = models.DateField(null=True, blank=True)
    vendor_gstin = models.CharField(max_length=15, blank=True)
    taxable_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    cgst = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    sgst = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    igst = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    recurring_source = models.ForeignKey(
        "expenses.RecurringExpense", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="generated",
    )

    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="expenses",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_expenses",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [
            models.Index(fields=["vendor_gstin", "invoice_number"]),
            models.Index(fields=["date"]),
        ]

    def __str__(self):
        return f"{self.title} - {self.amount}"

    @property
    def tax_total(self):
        return sum((v or Decimal("0")) for v in (self.cgst, self.sgst, self.igst))


class ExpenseClaim(models.Model):
    """
    An expense an employee paid for and wants reimbursed.

    Kept separate from `Expense` (the company ledger) on purpose: a pending or
    rejected claim must never change the totals the Admin Expenses screen shows.
    """

    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    ]

    title = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    category = models.CharField(
        max_length=20, choices=Expense.CATEGORY_CHOICES, default="OTHER"
    )
    payment_method = models.CharField(
        max_length=20, choices=Expense.PAYMENT_CHOICES, default="CASH"
    )
    date = models.DateField(default=timezone.localdate)
    notes = models.TextField(blank=True)
    receipt = models.FileField(upload_to="expense_claim_receipts/", null=True, blank=True)
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="expense_claims",
    )

    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="expense_claims",
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="PENDING")
    review_note = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_expense_claims",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["submitted_by", "status"])]

    def __str__(self):
        return f"{self.title} - {self.amount} ({self.status})"

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.status == "REJECTED" and not self.review_note.strip():
            raise ValidationError({"review_note": "Give a reason when rejecting."})

    def review(self, reviewer, status, note=""):
        """Approve or reject a pending claim."""
        if status not in ("APPROVED", "REJECTED"):
            raise ValueError("status must be APPROVED or REJECTED")
        if self.status != "PENDING":
            raise ValueError("Only pending claims can be reviewed.")
        self.status = status
        self.review_note = note or ""
        self.clean()
        self.reviewed_by = reviewer
        self.reviewed_at = timezone.now()
        self.save()


class ExpenseClaimReview(models.Model):
    """Immutable audit entry for every claim decision."""
    claim = models.ForeignKey(ExpenseClaim, on_delete=models.CASCADE, related_name="history")
    status = models.CharField(max_length=10, choices=ExpenseClaim.STATUS_CHOICES)
    note = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="expense_claim_review_history")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


# ------------------------------------------------------------------ documents
class ExpenseDocument(models.Model):
    """
    One uploaded file. Belongs to an expense (admin ledger), to a staff claim,
    or is standalone (uploaded in the Documents tab, linked later).
    Files live in private storage and are only served through the API.
    """

    TYPE_CHOICES = [
        ("INVOICE", "Invoice"),
        ("RECEIPT", "Receipt"),
        ("OTHER", "Other"),
    ]

    expense = models.ForeignKey(Expense, on_delete=models.CASCADE, null=True, blank=True, related_name="documents")
    claim = models.ForeignKey(ExpenseClaim, on_delete=models.CASCADE, null=True, blank=True, related_name="documents")
    file = models.FileField(upload_to=document_upload_path, storage=private_storage, max_length=255)
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64, db_index=True)
    doc_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default="INVOICE")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="expense_documents")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-uploaded_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(expense__isnull=False, claim__isnull=False),
                name="expense_document_single_parent",
            )
        ]

    def __str__(self):
        return self.original_name


# ------------------------------------------------------------ budgets / recurring
class ProjectBudget(models.Model):
    project = models.OneToOneField("projects.Project", on_delete=models.CASCADE, related_name="expense_budget")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    alert_percent = models.PositiveSmallIntegerField(default=80, help_text="Warn when spend reaches this % of budget.")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.project} budget {self.amount}"


class RecurringExpense(models.Model):
    FREQUENCY_CHOICES = [
        ("WEEKLY", "Weekly"),
        ("MONTHLY", "Monthly"),
        ("QUARTERLY", "Quarterly"),
        ("YEARLY", "Yearly"),
    ]

    title = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    category = models.CharField(max_length=20, default="OTHER")
    payment_method = models.CharField(max_length=20, choices=Expense.PAYMENT_CHOICES, default="BANK")
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="recurring_expenses")
    notes = models.TextField(blank=True)
    vendor_name = models.CharField(max_length=200, blank=True)
    frequency = models.CharField(max_length=10, choices=FREQUENCY_CHOICES, default="MONTHLY")
    start_date = models.DateField(default=timezone.localdate)
    end_date = models.DateField(null=True, blank=True)
    next_run = models.DateField()
    last_run = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="recurring_expenses")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["next_run", "id"]

    def __str__(self):
        return f"{self.title} ({self.frequency})"

    def advance(self, d):
        """The run date after `d`."""
        import calendar
        from datetime import timedelta

        if self.frequency == "WEEKLY":
            return d + timedelta(days=7)
        months = {"MONTHLY": 1, "QUARTERLY": 3, "YEARLY": 12}[self.frequency]
        idx = d.year * 12 + (d.month - 1) + months
        y, m = divmod(idx, 12)
        m += 1
        # Anchor on the start day so Jan 31 -> Feb 28 -> Mar 31 (not Mar 28).
        day = min(self.start_date.day, calendar.monthrange(y, m)[1])
        return d.replace(year=y, month=m, day=day)


# ---------------------------------------------------------------------- audit
class ExpenseAuditLog(models.Model):
    """Append-only history of every expense activity. Deliberately no FKs to the
    subject, so history survives deleting the expense."""

    ENTITY_CHOICES = [
        ("EXPENSE", "Expense"),
        ("CLAIM", "Claim"),
        ("DOCUMENT", "Document"),
        ("BUDGET", "Budget"),
        ("RECURRING", "Recurring"),
        ("CATEGORY", "Category"),
    ]

    entity_type = models.CharField(max_length=10, choices=ENTITY_CHOICES)
    entity_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    # For documents/claims: the expense or claim they belong to (for per-record history).
    expense_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    claim_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    action = models.CharField(max_length=30)
    summary = models.CharField(max_length=300)
    details = models.JSONField(default=dict, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    actor_name = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["entity_type", "entity_id"])]

    def __str__(self):
        return f"{self.action}: {self.summary}"


@receiver(post_delete, sender=ExpenseDocument)
def _remove_document_file(sender, instance, **kwargs):
    """Delete the stored file once the row is gone (also on cascade from an expense/claim)."""
    name, storage = instance.file.name, instance.file.storage
    if name:
        transaction.on_commit(lambda: storage.delete(name))
