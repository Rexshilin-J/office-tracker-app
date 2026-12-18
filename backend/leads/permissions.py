from django.conf import settings
from rest_framework.permissions import BasePermission

from apps.accounts.permissions import get_role

# The role comes from apps.accounts (EmployeeProfile): EMPLOYEE / MANAGER / HR / SUPER_ADMIN.
# (Django's User has no `role` attribute - reading it made every request 403.)
# Override in settings.py if you want a different split.
LEAD_ROLES = set(getattr(settings, 'LEADS_ROLES', ['SUPER_ADMIN', 'HR', 'MANAGER']))
CONVERT_ROLES = set(getattr(settings, 'LEADS_CONVERT_ROLES', ['SUPER_ADMIN']))


def _role(request):
    return get_role(request.user)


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
