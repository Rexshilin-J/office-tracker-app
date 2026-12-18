from django.urls import path
from .views import (
    ClientDetailAPIView,
    ClientListCreateAPIView,
    ClientLoginDetailAPIView,
    ClientLoginListCreateAPIView,
)

urlpatterns = [
    path("", ClientListCreateAPIView.as_view(), name="client-list-create"),
    path("<int:pk>/", ClientDetailAPIView.as_view(), name="client-detail"),
    path(
        "<int:pk>/logins/",
        ClientLoginListCreateAPIView.as_view(),
        name="client-login-list",
    ),
    path(
        "<int:pk>/logins/<int:user_id>/",
        ClientLoginDetailAPIView.as_view(),
        name="client-login-detail",
    ),
]
