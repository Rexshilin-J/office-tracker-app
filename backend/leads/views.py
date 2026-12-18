from django.db.models import Q
from rest_framework import status as http
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from apps.accounts.authentication import TokenAuthentication

from .models import Lead, LeadActivity
from .permissions import CanConvertLeads, CanManageLeads
from .serializers import (ActivityCreateSerializer, ConvertSerializer,
                          LeadActivitySerializer, LeadDetailSerializer,
                          LeadSerializer)
from .services import ConversionError, convert_lead


class LeadViewSet(ModelViewSet):
    # Without this DRF falls back to Session/Basic auth and ignores the app's
    # "Authorization: Token ..." header -> "Authentication credentials were not provided".
    authentication_classes = [TokenAuthentication]
    permission_classes = [CanManageLeads]

    def get_queryset(self):
        qs = (Lead.objects
              .select_related('assigned_to', 'converted_client',
                              'converted_project', 'converted_by')
              .prefetch_related('activities__created_by'))
        p = self.request.query_params
        if p.get('status'):
            qs = qs.filter(status=p['status'])
        if p.get('client'):
            qs = qs.filter(converted_client_id=p['client'])
        if p.get('assigned_to'):
            qs = qs.filter(assigned_to_id=p['assigned_to'])
        q = (p.get('q') or '').strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(company_name__icontains=q)
                           | Q(phone__icontains=q) | Q(email__icontains=q))
        return qs

    def get_serializer_class(self):
        return LeadDetailSerializer if self.action == 'retrieve' else LeadSerializer

    # ---- activity trail -------------------------------------------------
    def _log(self, lead, kind, message, **meta):
        LeadActivity.objects.create(
            lead=lead, activity_type=kind, message=message,
            created_by=self.request.user, metadata=meta)

    def perform_create(self, serializer):
        lead = serializer.save(created_by=self.request.user)
        if lead.status == Lead.Status.CONVERTED:  # defence in depth
            raise ValidationError({'status': 'Use the Convert action.'})
        self._log(lead, LeadActivity.Type.CREATED, f'Lead created by {self.request.user.get_username()}.')
        if lead.assigned_to_id:
            self._log(lead, LeadActivity.Type.ASSIGNED,
                      f'Assigned to {lead.assigned_to.get_username()}.')

    def perform_update(self, serializer):
        old = serializer.instance
        old_status, old_assignee = old.status, old.assigned_to_id
        lead = serializer.save()
        if lead.status != old_status:
            self._log(lead, LeadActivity.Type.STATUS_CHANGED,
                      f'Status changed from {old_status} to {lead.status}.')
        if lead.assigned_to_id != old_assignee:
            who = lead.assigned_to.get_username() if lead.assigned_to_id else 'nobody'
            self._log(lead, LeadActivity.Type.ASSIGNED, f'Assigned to {who}.')

    def destroy(self, request, *args, **kwargs):
        lead = self.get_object()
        if lead.is_converted:
            return Response(
                {'detail': 'A converted lead is part of the client history and cannot be deleted.'},
                status=http.HTTP_400_BAD_REQUEST)
        return super().destroy(request, *args, **kwargs)

    # ---- extra endpoints ------------------------------------------------
    @action(detail=True, methods=['post'], url_path='activities')
    def add_activity(self, request, pk=None):
        lead = self.get_object()
        s = ActivityCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        act = LeadActivity.objects.create(
            lead=lead, activity_type=s.validated_data['activity_type'],
            message=s.validated_data['message'], created_by=request.user)
        return Response(LeadActivitySerializer(act).data, status=http.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='convert',
            permission_classes=[CanConvertLeads])
    def convert(self, request, pk=None):
        lead = self.get_object()  # 404 + permission check
        s = ConvertSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            result = convert_lead(lead_id=lead.pk, user=request.user, data=s.validated_data)
        except ConversionError as exc:
            return Response(exc.payload, status=exc.status)
        lead.refresh_from_db()
        result['lead'] = LeadDetailSerializer(lead, context={'request': request}).data
        return Response(result, status=http.HTTP_200_OK)
