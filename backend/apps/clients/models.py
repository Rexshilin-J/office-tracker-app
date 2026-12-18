
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver


class Client(models.Model):
    company_name = models.CharField(max_length=200)
    contact_person = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    website = models.URLField(blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_clients",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["company_name"]

    def __str__(self):
        return self.company_name


class ClientAccount(models.Model):
    """
    A login for a client (customer). One Client company can have several
    logins (e.g. the owner and a project coordinator); each login belongs to
    exactly one company.

    The login is an ordinary Django User with NO EmployeeProfile. It is created
    and managed by a Super Admin (see views.ClientLoginListCreateAPIView).
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="client_account",
    )
    client = models.ForeignKey(
        Client,
        on_delete=models.CASCADE,
        related_name="accounts",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_client_accounts",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["client__company_name", "user__username"]

    def __str__(self):
        return f"{self.user.username} ({self.client.company_name})"


@receiver(post_delete, sender=ClientAccount)
def delete_login_with_account(sender, instance, **kwargs):
    """
    Removing a client company (or an account) must also remove the login.
    Otherwise the leftover User - no profile, no client account - would be
    treated as an ordinary employee.
    """
    get_user_model().objects.filter(
        pk=instance.user_id, employee_profile__isnull=True
    ).delete()
