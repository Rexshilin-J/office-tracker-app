"""
Token authentication used by every API view.

Two things differ from rest_framework's TokenAuthentication:

1. SPEED - one database query instead of three. The token, its user, the
   user's employee profile and (for clients) the client account are fetched
   together, so `get_role()` never has to go back to the database.

2. CLIENT ACCOUNTS ARE DENY-BY-DEFAULT. A client (customer) login may only call
   the endpoints listed in CLIENT_ALLOWED_PREFIXES. Every other URL answers
   403 for them, even if a view forgot to check the role. New endpoints are
   therefore closed to clients unless you deliberately add them here.
"""
from django.utils.translation import gettext_lazy as _
from rest_framework import exceptions
from rest_framework.authentication import TokenAuthentication as DRFTokenAuthentication

CLIENT_ALLOWED_PREFIXES = (
    "/api/auth/me/",
    "/api/auth/logout/",
    "/api/client-portal/",
)


class TokenAuthentication(DRFTokenAuthentication):
    def authenticate_credentials(self, key):
        model = self.get_model()
        try:
            token = model.objects.select_related(
                "user__employee_profile",
                "user__client_account__client",
            ).get(key=key)
        except model.DoesNotExist:
            raise exceptions.AuthenticationFailed(_("Invalid token."))

        if not token.user.is_active:
            raise exceptions.AuthenticationFailed(_("User inactive or deleted."))
        return (token.user, token)

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None

        user, _token = result
        account = getattr(user, "client_account", None)
        if account is not None:
            if not account.client.is_active:
                raise exceptions.AuthenticationFailed(
                    _("This client account has been disabled.")
                )
            if not request.path.startswith(CLIENT_ALLOWED_PREFIXES):
                raise exceptions.PermissionDenied(
                    _("Client accounts can only use the client portal.")
                )
        return result
