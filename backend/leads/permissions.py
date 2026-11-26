from django.conf import settings
from rest_framework.permissions import BasePermission

# Roles live in user.role (EMPLOYEE / MANAGER / HR / SUPER_ADMIN).
# Override in settings.py if you want a different split.
LEAD_ROLES = set(getattr(settings, 'LEADS_ROLES', ['SUPER_ADMIN', 'HR', 'MANAGER']))
CONVERT_ROLES = set(getattr(settings, 'LEADS_CONVERT_ROLES', ['SUPER_ADMIN']))


def _role(request):
    return getattr(request.user, 'role', None)


class CanManageLeads(BasePermission):
    message = 'You do not have access to leads.'

    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and _role(request) in LEAD_ROLES)


class CanConvertLeads(BasePermission):
    message = 'Only an admin can convert a lead.'

    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and _role(request) in CONVERT_ROLES)
