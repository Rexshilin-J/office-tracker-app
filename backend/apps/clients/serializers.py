
from django.contrib.auth.models import User
from rest_framework import serializers

from apps.accounts.models import EmployeeProfile

from .models import Client


class ClientSerializer(serializers.ModelSerializer):
    created_by_username = serializers.CharField(
        source="created_by.username",
        read_only=True,
        default=None,
    )
    # How many client logins this company has (the list view annotates it).
    logins_count = serializers.SerializerMethodField()

    class Meta:
        model = Client
        fields = [
            "id",
            "company_name",
            "contact_person",
            "email",
            "phone",
            "address",
            "website",
            "notes",
            "is_active",
            "created_by",
            "created_by_username",
            "logins_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "created_by",
            "created_by_username",
            "logins_count",
            "created_at",
            "updated_at",
        ]

    def get_logins_count(self, obj):
        value = getattr(obj, "logins_count_n", None)
        return value if value is not None else obj.accounts.count()


# ------------------------------------------------------------ client logins
class ClientLoginSerializer(serializers.Serializer):
    """Read-only view of one client login (what the admin screen lists)."""

    id = serializers.IntegerField(source="user.id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.CharField(source="user.email", read_only=True)
    is_active = serializers.BooleanField(source="user.is_active", read_only=True)
    last_login = serializers.DateTimeField(source="user.last_login", read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


def _taken_by_someone_else(username, exclude_pk=None):
    """Would this login name collide with another user name or an Employee ID?"""
    users = User.objects.filter(username__iexact=username)
    if exclude_pk:
        users = users.exclude(pk=exclude_pk)
    # Employees may also log in with their Employee ID, so a client must not
    # pick a name that an employee could type.
    return users.exists() or EmployeeProfile.objects.filter(
        employee_id__iexact=username
    ).exists()


class ClientLoginCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8, trim_whitespace=False)
    email = serializers.EmailField(required=False, allow_blank=True)

    def validate_username(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Username is required.")
        if _taken_by_someone_else(value):
            raise serializers.ValidationError("This username is already in use.")
        return value

    def validate_email(self, value):
        if value and User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("This email is already in use.")
        return value


class ClientLoginUpdateSerializer(serializers.Serializer):
    """Reset the password, enable/disable the login, or change its email."""

    password = serializers.CharField(
        write_only=True, min_length=8, required=False, trim_whitespace=False
    )
    is_active = serializers.BooleanField(required=False)
    email = serializers.EmailField(required=False, allow_blank=True)

    def validate_email(self, value):
        user = self.context["user"]
        if value and User.objects.filter(email__iexact=value).exclude(pk=user.pk).exists():
            raise serializers.ValidationError("This email is already in use.")
        return value
