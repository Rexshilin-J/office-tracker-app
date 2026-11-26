from django.urls import path

from .views import (
    ExpenseDetailAPIView,
    ExpenseListCreateAPIView,
    MyClaimDetailAPIView,
    MyClaimListCreateAPIView,
    ExpenseSummaryAPIView,
    AdminClaimListAPIView, AdminClaimReviewAPIView, AdminClaimHistoryAPIView,
    ExpenseCategoriesAPIView, ExpenseExportAPIView,
)

urlpatterns = [
    path("", ExpenseListCreateAPIView.as_view(), name="expense-list-create"),
    path("claims/", MyClaimListCreateAPIView.as_view(), name="expense-claims"),
    path("admin/claims/", AdminClaimListAPIView.as_view(), name="admin-expense-claims"),
    path("admin/claims/<int:pk>/review/", AdminClaimReviewAPIView.as_view(), name="admin-expense-claim-review"),
    path("admin/claims/<int:pk>/history/", AdminClaimHistoryAPIView.as_view(), name="admin-expense-claim-history"),
    path("categories/", ExpenseCategoriesAPIView.as_view(), name="expense-categories"),
    path("export/", ExpenseExportAPIView.as_view(), name="expense-export"),
    path("claims/<int:pk>/", MyClaimDetailAPIView.as_view(), name="expense-claim-detail"),
    path("summary/", ExpenseSummaryAPIView.as_view(), name="expense-summary"),
    path("<int:pk>/", ExpenseDetailAPIView.as_view(), name="expense-detail"),
]
