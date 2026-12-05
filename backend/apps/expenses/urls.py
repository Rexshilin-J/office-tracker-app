from django.urls import path

from .views import (
    AdminClaimHistoryAPIView,
    AdminClaimListAPIView,
    AdminClaimReviewAPIView,
    AlertsAPIView,
    AuditLogAPIView,
    BudgetDetailAPIView,
    BudgetListCreateAPIView,
    ClaimDocumentsAPIView,
    DocumentDetailAPIView,
    DocumentFileAPIView,
    DocumentListCreateAPIView,
    DocumentZipAPIView,
    DuplicateCheckAPIView,
    ExpenseCategoriesAPIView,
    ExpenseCategoryDetailAPIView,
    ExpenseDetailAPIView,
    ExpenseExportAPIView,
    ExpenseListCreateAPIView,
    ExpenseSummaryAPIView,
    InvoiceExtractAPIView,
    LegacyReceiptAPIView,
    MyClaimDetailAPIView,
    MyClaimListCreateAPIView,
    RecurringDetailAPIView,
    RecurringListCreateAPIView,
    RecurringRunAPIView,
    SignedLinkAPIView,
)

urlpatterns = [
    path("", ExpenseListCreateAPIView.as_view(), name="expense-list-create"),
    # --- staff claims (unchanged) ---
    path("claims/", MyClaimListCreateAPIView.as_view(), name="expense-claims"),
    path("claims/<int:pk>/", MyClaimDetailAPIView.as_view(), name="expense-claim-detail"),
    path("claims/<int:pk>/documents/", ClaimDocumentsAPIView.as_view(), name="expense-claim-documents"),
    path("claims/<int:pk>/receipt/", LegacyReceiptAPIView.as_view(), {"kind": "claim"}, name="expense-claim-receipt"),
    # --- admin approvals (unchanged) ---
    path("admin/claims/", AdminClaimListAPIView.as_view(), name="admin-expense-claims"),
    path("admin/claims/<int:pk>/review/", AdminClaimReviewAPIView.as_view(), name="admin-expense-claim-review"),
    path("admin/claims/<int:pk>/history/", AdminClaimHistoryAPIView.as_view(), name="admin-expense-claim-history"),
    # --- settings: categories, budgets, recurring ---
    path("categories/", ExpenseCategoriesAPIView.as_view(), name="expense-categories"),
    path("categories/<int:pk>/", ExpenseCategoryDetailAPIView.as_view(), name="expense-category-detail"),
    path("budgets/", BudgetListCreateAPIView.as_view(), name="expense-budgets"),
    path("budgets/<int:pk>/", BudgetDetailAPIView.as_view(), name="expense-budget-detail"),
    path("recurring/", RecurringListCreateAPIView.as_view(), name="expense-recurring"),
    path("recurring/run/", RecurringRunAPIView.as_view(), name="expense-recurring-run"),
    path("recurring/<int:pk>/", RecurringDetailAPIView.as_view(), name="expense-recurring-detail"),
    # --- documents ---
    path("documents/", DocumentListCreateAPIView.as_view(), name="expense-documents"),
    path("documents/zip/", DocumentZipAPIView.as_view(), name="expense-documents-zip"),
    path("documents/extract/", InvoiceExtractAPIView.as_view(), name="expense-invoice-extract"),
    path("documents/<int:pk>/", DocumentDetailAPIView.as_view(), name="expense-document-detail"),
    path("documents/<int:pk>/file/", DocumentFileAPIView.as_view(), name="expense-document-file"),
    path("documents/<int:pk>/extract/", InvoiceExtractAPIView.as_view(), name="expense-document-extract"),
    path("link/", SignedLinkAPIView.as_view(), name="expense-signed-link"),
    path("check-duplicate/", DuplicateCheckAPIView.as_view(), name="expense-check-duplicate"),
    # --- reporting ---
    path("summary/", ExpenseSummaryAPIView.as_view(), name="expense-summary"),
    path("alerts/", AlertsAPIView.as_view(), name="expense-alerts"),
    path("audit/", AuditLogAPIView.as_view(), name="expense-audit"),
    path("export/", ExpenseExportAPIView.as_view(), name="expense-export"),
    # --- one expense ---
    path("<int:pk>/", ExpenseDetailAPIView.as_view(), name="expense-detail"),
    path("<int:pk>/receipt/", LegacyReceiptAPIView.as_view(), {"kind": "expense"}, name="expense-receipt"),
]
