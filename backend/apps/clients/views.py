from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.authentication import TokenAuthentication
from apps.accounts.permissions import SUPER_ADMIN, capability, get_role

from .models import Client, ClientAccount
from .serializers import (
    ClientLoginCreateSerializer,
    ClientLoginSerializer,
    ClientLoginUpdateSerializer,
    ClientSerializer,
)


def client_queryset(user):
    queryset = Client.objects.annotate(logins_count_n=Count("accounts"))
    if get_role(user) != SUPER_ADMIN:
        queryset = queryset.filter(is_active=True)
    return queryset


class ClientListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = ClientSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return client_queryset(self.request.user)

    def get_permissions(self):
        if self.request.method == "POST":
            return [capability("manage_clients")()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class ClientDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ClientSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return client_queryset(self.request.user)

    def get_permissions(self):
        if self.request.method in ["PUT", "PATCH", "DELETE"]:
            return [capability("manage_clients")()]
        return [IsAuthenticated()]


# ------------------------------------------------------------ client logins
class ClientLoginBase(APIView):
    """Super Admin only: manage the logins that belong to one client company."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [capability("manage_clients")]

    def get_client(self, pk):
        return get_object_or_404(Client, pk=pk)

    def get_account(self, client, user_id):
        return get_object_or_404(
            ClientAccount.objects.select_related("user"), client=client, user_id=user_id
        )


class ClientLoginListCreateAPIView(ClientLoginBase):
    """
    GET  /api/clients/<id>/logins/   logins of this client
    POST /api/clients/<id>/logins/   {username, password, email?} create one
    """

    def get(self, request, pk):
        client = self.get_client(pk)
        accounts = client.accounts.select_related("user").order_by("user__username")
        return Response(ClientLoginSerializer(accounts, many=True).data)

    @transaction.atomic
    def post(self, request, pk):
        client = self.get_client(pk)
        serializer = ClientLoginCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        user = User.objects.create_user(
            username=data["username"],
            email=data.get("email", ""),
            password=data["password"],
            first_name=client.contact_person[:150],
        )
        account = ClientAccount.objects.create(
            user=user, client=client, created_by=request.user
        )
        return Response(
            ClientLoginSerializer(account).data, status=status.HTTP_201_CREATED
        )


class ClientLoginDetailAPIView(ClientLoginBase):
    """
    PATCH  /api/clients/<id>/logins/<user_id>/   {password?, is_active?, email?}
    DELETE /api/clients/<id>/logins/<user_id>/
    """

    @transaction.atomic
    def patch(self, request, pk, user_id):
        client = self.get_client(pk)
        account = self.get_account(client, user_id)
        user = account.user

        serializer = ClientLoginUpdateSerializer(
            data=request.data, partial=True, context={"user": user}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if "email" in data:
            user.email = data["email"]
        if "is_active" in data:
            user.is_active = data["is_active"]
        if "password" in data:
            user.set_password(data["password"])
        user.save()

        # A new password or a disabled login ends every session it has.
        if "password" in data or data.get("is_active") is False:
            Token.objects.filter(user=user).delete()

        return Response(ClientLoginSerializer(account).data)

    @transaction.atomic
    def delete(self, request, pk, user_id):
        client = self.get_client(pk)
        account = self.get_account(client, user_id)
        account.user.delete()  # cascades to the ClientAccount
        return Response(status=status.HTTP_204_NO_CONTENT)
