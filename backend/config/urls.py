
from django.contrib import admin
from django.urls import include, path, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.http import Http404, JsonResponse
from config.health_check import health_check

def api_home(request):
    return JsonResponse({
        "message": "OfficeTracker API is running",
        "endpoints": {
            "admin": "/admin/",
            "login": "/api/auth/login/",
            "register": "/api/auth/register/",
            "attendance": "/api/attendance/",
            "clients": "/api/clients/",
            "projects": "/api/projects/",
            "tasks": "/api/tasks/",
            "time_tracking": "/api/time-tracking/",
            "reports": "/api/reports/",
            "test_issues": "/api/test-issues/",
            "client_portal": "/api/client-portal/overview/",
        }
    })


urlpatterns = [
    path("", api_home, name="api-home"),
    path("admin/", admin.site.urls),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/attendance/", include("apps.attendance.urls")),
    path("api/clients/", include("apps.clients.urls")),
    path("api/projects/", include("apps.projects.urls")),
    path("api/tasks/", include("apps.tasks.urls")),
    path("api/time-tracking/", include("apps.time_tracking.urls")),
    path("api/reports/", include("apps.reports.urls")),
    path("api/expenses/", include("apps.expenses.urls")),
    path("api/notifications/", include("apps.notifications.urls")),
    path("api/test-issues/", include("apps.test_issues.urls")),
    path("api/client-portal/", include("apps.clients.portal_urls")),
    path('api/leads/', include('leads.urls')),
    path('api/integrations/', include('integrations.urls')),
    path("api/health/", health_check, name="health-check"),
]

def _media_forbidden(request, *args, **kwargs):
    raise Http404


if settings.DEBUG:
    # Expense receipts are sensitive: never serve them from the public /media/
    # route. They are only available through the authenticated expense API.
    urlpatterns += [
        re_path(r"^media/(expense_receipts|expense_claim_receipts)/", _media_forbidden),
    ]
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
