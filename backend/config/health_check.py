from django.http import JsonResponse
from django.db import connection
from django.utils import timezone


def health_check(request):
    database_status = "connected"

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        database_status = "disconnected"

    return JsonResponse({
        "status": "online",
        "service": "OfficeTracker API",
        "database": database_status,
        "timestamp": timezone.now().isoformat(),
    })