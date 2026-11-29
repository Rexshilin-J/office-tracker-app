
from django.contrib import admin
from django.urls import include, path
from django.conf import settings
from django.conf.urls.static import static
from django.http import JsonResponse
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
    path('api/leads/', include('leads.urls')),
    path("api/health/", health_check, name="health-check"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
