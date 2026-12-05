from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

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


class ExpenseDocumentSerializer(serializers.ModelSerializer):
    """Metadata only. The file itself is served by an authenticated endpoint."""

    uploaded_by_name = serializers.CharField(source="uploaded_by.username", read_only=True, default=None)
    doc_type_label = serializers.CharField(source="get_doc_type_display", read_only=True)
    previewable = serializers.SerializerMethodField()
    is_image = serializers.SerializerMethodField()

    class Meta:
        model = ExpenseDocument
        fields = ["id", "expense", "claim", "original_name", "content_type", "size", "sha256",
                  "doc_type", "doc_type_label", "previewable", "is_image",
                  "uploaded_by_name", "uploaded_at", "updated_at"]
        read_only_fields = fields

    def get_previewable(self, obj):
        return obj.content_type in services.INLINE_PREVIEW_TYPES

    def get_is_image(self, obj):
        return obj.content_type.startswith("image/")


class DocumentDetailSerializer(ExpenseDocumentSerializer):
    """Document + a little context about what it is attached to (Documents tab)."""

    expense_title = serializers.CharField(source="expense.title", read_only=True, default=None)
    claim_title = serializers.CharField(source="claim.title", read_only=True, default=None)
    vendor_name = serializers.CharField(source="expense.vendor_name", read_only=True, default=None)
    invoice_number = serializers.CharField(source="expense.invoice_number", read_only=True, default=None)

    class Meta(ExpenseDocumentSerializer.Meta):
        fields = ExpenseDocumentSerializer.Meta.fields + ["expense_title", "claim_title", "vendor_name", "invoice_number"]
        read_only_fields = fields


class ExpenseSerializer(serializers.ModelSerializer):
    category_label = serializers.CharField(source="get_category_display", read_only=True)
    payment_method_label = serializers.CharField(
        source="get_payment_method_display", read_only=True
    )
    project_name = serializers.CharField(source="project.name", read_only=True, default=None)
    created_by_name = serializers.CharField(
        source="created_by.username", read_only=True, default=None
    )
    document_count = serializers.SerializerMethodField()
    tax_total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    recurring_source_title = serializers.CharField(source="recurring_source.title", read_only=True, default=None)

    class Meta:
        model = Expense
        fields = [
            "id",
            "title",
            "amount",
            "category",
            "category_label",
            "payment_method",
            "payment_method_label",
            "date",
            "notes",
            "receipt",
            "project",
            "project_name",
            "created_by",
            "created_by_name",
            "created_at",
            "updated_at",
            "vendor_name",
            "invoice_number",
            "invoice_date",
            "vendor_gstin",
            "taxable_amount",
            "cgst",
            "sgst",
            "igst",
            "tax_total",
            "document_count",
            "recurring_source",
            "recurring_source_title",
        ]
        read_only_fields = ["id", "created_by", "created_at", "updated_at", "recurring_source"]

    def get_document_count(self, obj):
        # `doc_count` is annotated by list views to avoid one query per row.
        return getattr(obj, "doc_count", None) if hasattr(obj, "doc_count") else obj.documents.count()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Never expose the raw /media/ path - receipts are served via the API.
        data["receipt"] = f"/api/expenses/{instance.pk}/receipt/" if instance.receipt else None
        return data

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Title is required.")
        return value

    def validate_category(self, value):
        value = (value or "").strip().upper()
        if self.instance is not None and self.instance.category == value:
            return value  # unchanged legacy/inactive category is fine
        if value not in services.category_keys(active_only=True):
            raise serializers.ValidationError("Choose one of the active expense categories.")
        return value

    def validate_vendor_gstin(self, value):
        value = (value or "").strip().upper()
        if not value:
            return ""
        err = services.gstin_error(value)
        if err:
            raise serializers.ValidationError(err)
        return value

    def validate_invoice_number(self, value):
        return (value or "").strip()

    def validate(self, attrs):
        for f in ("taxable_amount", "cgst", "sgst", "igst"):
            v = attrs.get(f)
            if v is not None and v < 0:
                raise serializers.ValidationError({f: "Cannot be negative."})
        merged = {k: attrs.get(k, getattr(self.instance, k, None)) for k in
                  ("amount", "taxable_amount", "cgst", "sgst", "igst")}
        errs = services.gst_errors(merged)
        if errs:
            raise serializers.ValidationError(errs)
        return attrs

    def validate_amount(self, value):
        if value <= Decimal("0"):
            raise serializers.ValidationError("Amount must be greater than 0.")
        return value

    def validate_receipt(self, value):
        if value in (None, ""):
            return value
        allowed = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
        if getattr(value, "content_type", "") not in allowed:
            raise serializers.ValidationError("Receipt must be a PDF, JPG, PNG or WEBP file.")
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Receipt must be 5 MB or smaller.")
        return value


class ExpenseClaimSerializer(serializers.ModelSerializer):
    """What an employee sends (title, amount, ...) and sees (plus status)."""

    category_label = serializers.CharField(source="get_category_display", read_only=True)
    payment_method_label = serializers.CharField(
        source="get_payment_method_display", read_only=True
    )
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    project_name = serializers.CharField(source="project.name", read_only=True, default=None)
    reviewed_by_name = serializers.CharField(
        source="reviewed_by.username", read_only=True, default=None
    )
    submitted_by_name = serializers.CharField(
        source="submitted_by.username", read_only=True, default=None
    )
    documents = ExpenseDocumentSerializer(many=True, read_only=True)

    class Meta:
        model = ExpenseClaim
        fields = [
            "id",
            "title",
            "amount",
            "category",
            "category_label",
            "payment_method",
            "payment_method_label",
            "date",
            "notes",
            "receipt",
            "project",
            "project_name",
            "status",
            "status_label",
            "review_note",
            "reviewed_by_name",
            "submitted_by_name",
            "reviewed_at",
            "created_at",
            "documents",
        ]
        # status and everything about the review are decided by the approver.
        read_only_fields = [
            "id",
            "status",
            "review_note",
            "reviewed_at",
            "created_at",
        ]

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Title is required.")
        return value

    def validate_amount(self, value):
        if value <= Decimal("0"):
            raise serializers.ValidationError("Amount must be greater than 0.")
        return value

    def validate_receipt(self, value):
        if value in (None, ""):
            return value
        allowed = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
        if getattr(value, "content_type", "") not in allowed:
            raise serializers.ValidationError("Receipt must be a PDF, JPG, PNG or WEBP file.")
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Receipt must be 5 MB or smaller.")
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["receipt"] = f"/api/expenses/claims/{instance.pk}/receipt/" if instance.receipt else None
        return data

    def validate_date(self, value):
        from django.utils import timezone

        if value > timezone.localdate():
            raise serializers.ValidationError("Date cannot be in the future.")
        return value

    def validate_project(self, value):
        # Only projects the employee can actually see.
        if value is None:
            return value
        from apps.accounts.permissions import visible_projects

        user = self.context["request"].user
        if not visible_projects(user).filter(pk=value.pk).exists():
            raise serializers.ValidationError("You are not a member of this project.")
        return value


class ExpenseCategorySerializer(serializers.ModelSerializer):
    expense_count = serializers.SerializerMethodField()

    class Meta:
        model = ExpenseCategory
        fields = ["id", "key", "label", "is_active", "requires_invoice", "sort_order", "expense_count"]
        read_only_fields = ["id", "expense_count"]

    def get_expense_count(self, obj):
        counts = self.context.get("counts")
        return counts.get(obj.key, 0) if counts is not None else Expense.objects.filter(category=obj.key).count()

    def validate_key(self, value):
        import re

        value = (value or "").strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,19}", value):
            raise serializers.ValidationError("Use 2-20 letters/digits/underscores, starting with a letter.")
        if self.instance is not None and self.instance.key != value:
            raise serializers.ValidationError("A category key cannot be changed once created (existing expenses use it).")
        return value

    def validate_label(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Label is required.")
        return value


class ProjectBudgetSerializer(serializers.ModelSerializer):
    project_name = serializers.CharField(source="project.name", read_only=True)

    class Meta:
        model = ProjectBudget
        fields = ["id", "project", "project_name", "amount", "alert_percent", "updated_at"]
        read_only_fields = ["id", "updated_at"]

    def validate_amount(self, value):
        if value <= Decimal("0"):
            raise serializers.ValidationError("Budget must be greater than 0.")
        return value

    def validate_alert_percent(self, value):
        if not 1 <= value <= 100:
            raise serializers.ValidationError("Use a value between 1 and 100.")
        return value


class RecurringExpenseSerializer(serializers.ModelSerializer):
    frequency_label = serializers.CharField(source="get_frequency_display", read_only=True)
    project_name = serializers.CharField(source="project.name", read_only=True, default=None)
    category_label = serializers.SerializerMethodField()

    class Meta:
        model = RecurringExpense
        fields = ["id", "title", "amount", "category", "category_label", "payment_method", "project", "project_name",
                  "notes", "vendor_name", "frequency", "frequency_label", "start_date", "end_date", "next_run",
                  "last_run", "is_active", "created_at"]
        read_only_fields = ["id", "last_run", "created_at", "next_run"]

    def get_category_label(self, obj):
        return services.category_label(obj.category)

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Title is required.")
        return value

    def validate_amount(self, value):
        if value <= Decimal("0"):
            raise serializers.ValidationError("Amount must be greater than 0.")
        return value

    def validate_category(self, value):
        value = (value or "").strip().upper()
        if value not in services.category_keys(active_only=True):
            raise serializers.ValidationError("Choose one of the active expense categories.")
        return value

    def validate(self, attrs):
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and end < start:
            raise serializers.ValidationError({"end_date": "End date cannot be before the start date."})
        return attrs

    def create(self, validated):
        validated["next_run"] = validated.get("start_date") or timezone.localdate()
        return super().create(validated)

    def update(self, instance, validated):
        inst = super().update(instance, validated)
        # Moving the start date of a template that never ran re-aligns its schedule.
        if "start_date" in validated and inst.last_run is None:
            inst.next_run = inst.start_date
            inst.save(update_fields=["next_run"])
        return inst


class AuditLogSerializer(serializers.ModelSerializer):
    entity_label = serializers.CharField(source="get_entity_type_display", read_only=True)

    class Meta:
        model = ExpenseAuditLog
        fields = ["id", "entity_type", "entity_label", "entity_id", "expense_id", "claim_id", "action",
                  "summary", "details", "actor_name", "created_at"]
        read_only_fields = fields
