from django.contrib import admin

from django.utils import timezone

from .models import (
    Expense, ExpenseAuditLog, ExpenseCategory, ExpenseClaim, ExpenseDocument, ProjectBudget, RecurringExpense,
)


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("title", "amount", "category", "payment_method", "date", "project")
    list_filter = ("category", "payment_method", "date")
    search_fields = ("title", "notes")


@admin.register(ExpenseClaim)
class ExpenseClaimAdmin(admin.ModelAdmin):
    """
    Where claims get approved or rejected.
    To reject: open the claim, set Status = Rejected and write the reason.
    """

    list_display = ("title", "amount", "submitted_by", "category", "date", "status")
    list_filter = ("status", "category", "date")
    search_fields = ("title", "notes", "submitted_by__username")
    readonly_fields = ("submitted_by", "reviewed_by", "reviewed_at", "created_at")
    actions = ["approve_selected"]

    @admin.action(description="Approve selected pending claims")
    def approve_selected(self, request, queryset):
        done = 0
        for claim in queryset.filter(status="PENDING"):
            claim.review(request.user, "APPROVED")
            done += 1
        self.message_user(request, f"{done} claim(s) approved.")

    def save_model(self, request, obj, form, change):
        if change and "status" in form.changed_data and obj.status != "PENDING":
            obj.reviewed_by = request.user
            obj.reviewed_at = timezone.now()
        super().save_model(request, obj, form, change)


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(admin.ModelAdmin):
    list_display = ("label", "key", "is_active", "requires_invoice", "sort_order")


@admin.register(ExpenseDocument)
class ExpenseDocumentAdmin(admin.ModelAdmin):
    list_display = ("original_name", "expense", "claim", "doc_type", "size", "uploaded_by", "uploaded_at")
    readonly_fields = ("file", "sha256", "content_type", "size", "uploaded_by")


@admin.register(ProjectBudget)
class ProjectBudgetAdmin(admin.ModelAdmin):
    list_display = ("project", "amount", "alert_percent")


@admin.register(RecurringExpense)
class RecurringExpenseAdmin(admin.ModelAdmin):
    list_display = ("title", "amount", "frequency", "next_run", "is_active")


@admin.register(ExpenseAuditLog)
class ExpenseAuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor_name", "action", "summary")
    readonly_fields = [f.name for f in ExpenseAuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
