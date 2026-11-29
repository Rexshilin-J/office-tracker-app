from django.urls import path

from .views import (
    TestIssueDetailAPIView,
    TestIssueListCreateAPIView,
    TestIssueScreenshotAPIView,
)

urlpatterns = [
    path("", TestIssueListCreateAPIView.as_view(), name="test-issue-list"),
    path("<int:pk>/", TestIssueDetailAPIView.as_view(), name="test-issue-detail"),
    path(
        "<int:pk>/screenshot/",
        TestIssueScreenshotAPIView.as_view(),
        name="test-issue-screenshot",
    ),
]
