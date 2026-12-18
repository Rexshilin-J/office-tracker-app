from django.urls import path

from .portal import ClientOverviewAPIView, ClientProjectDetailAPIView

urlpatterns = [
    path("overview/", ClientOverviewAPIView.as_view(), name="client-portal-overview"),
    path(
        "projects/<int:pk>/",
        ClientProjectDetailAPIView.as_view(),
        name="client-portal-project",
    ),
]
