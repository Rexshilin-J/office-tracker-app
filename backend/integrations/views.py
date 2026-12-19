import hashlib
import hmac
import json
import logging

from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.authentication import TokenAuthentication
from apps.accounts.permissions import get_role
from leads.models import Lead
from leads.permissions import CanManageLeads

from . import capi, graph, services
from .models import IntegrationSettings, WebhookEvent, WhatsAppMessage

logger = logging.getLogger(__name__)
WINDOW_HOURS = 24


# ----------------------------------------------------------- webhooks (Meta)
def _signature_ok(raw, header, secret):
    if not secret or not header or not header.startswith('sha256='):
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len('sha256='):])


def _event(source, ok, summary):
    WebhookEvent.objects.create(source=source, ok=ok, summary=summary[:200])


def _verify_handshake(request, cfg):
    """Meta calls this once when you press "Verify and save" on the webhook."""
    token = request.GET.get('hub.verify_token', '')
    expected = cfg.effective_verify_token
    if (request.GET.get('hub.mode') == 'subscribe' and token and expected
            and hmac.compare_digest(token, expected)):
        return HttpResponse(request.GET.get('hub.challenge', ''), content_type='text/plain')
    return HttpResponse('Verify token does not match.', status=403, content_type='text/plain')


def _signed_json(request, cfg, source):
    """(payload, error_response). Nothing unsigned is ever processed."""
    raw = request.body
    if not _signature_ok(raw, request.headers.get('X-Hub-Signature-256', ''), cfg.app_secret):
        _event(source, False, 'Rejected: bad or missing signature (check the App Secret).')
        return None, HttpResponse('Invalid signature.', status=403, content_type='text/plain')
    try:
        return json.loads(raw.decode() or '{}'), None
    except ValueError:
        return None, HttpResponse('Bad JSON.', status=400, content_type='text/plain')


@csrf_exempt
@require_http_methods(['GET', 'POST'])
def whatsapp_webhook(request):
    cfg = IntegrationSettings.load()
    if request.method == 'GET':
        return _verify_handshake(request, cfg)
    payload, error = _signed_json(request, cfg, WebhookEvent.WHATSAPP)
    if error:
        return error
    result = services.process_whatsapp_payload(payload)
    if result['messages'] or result['statuses'] or result['duplicates']:
        _event(WebhookEvent.WHATSAPP, True,
               f"{result['messages']} message(s), {result['new_leads']} new lead(s), "
               f"{result['statuses']} status update(s)")
    return JsonResponse({'ok': True, **result})


@csrf_exempt
@require_http_methods(['GET', 'POST'])
def meta_leads_webhook(request):
    cfg = IntegrationSettings.load()
    if request.method == 'GET':
        return _verify_handshake(request, cfg)
    payload, error = _signed_json(request, cfg, WebhookEvent.META_LEADS)
    if error:
        return error
    token = cfg.page_token
    if not token:
        _event(WebhookEvent.META_LEADS, False, 'Page Access Token is not set.')
        return JsonResponse({'ok': False, 'detail': 'Page access token not set.'})
    result, retry = services.process_lead_ads_payload(payload, token)
    if result['new_leads'] or result['failed'] or result['duplicates']:
        _event(WebhookEvent.META_LEADS, not result['failed'],
               f"{result['new_leads']} new lead(s), {result['failed']} failed")
    return JsonResponse({'ok': not retry, **result}, status=502 if retry else 200)


# ------------------------------------------------------------- app (staff)
class IsSuperAdmin(BasePermission):
    message = 'Only a Super Admin can manage integrations.'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated
                    and get_role(request.user) == 'SUPER_ADMIN')


def _base_url(request):
    host = request.get_host()
    scheme = 'http' if host.startswith(('127.', 'localhost')) else 'https'
    return f'{scheme}://{host}'


def _hint(secret):
    return f'\u2022\u2022\u2022\u2022{secret[-4:]}' if secret else ''


def _last_event(source):
    ev = WebhookEvent.objects.filter(source=source).first()
    if not ev:
        return None
    return {'at': ev.created_at, 'ok': ev.ok, 'summary': ev.summary}


def _settings_payload(request, cfg):
    base = _base_url(request)
    return {
        'phone_number_id': cfg.phone_number_id,
        'verify_token': cfg.effective_verify_token,
        'has_access_token': bool(cfg.wa_access_token),
        'access_token_hint': _hint(cfg.wa_access_token),
        'has_app_secret': bool(cfg.app_secret),
        'app_secret_hint': _hint(cfg.app_secret),
        'has_page_token': bool(cfg.page_token),
        'page_token_hint': _hint(cfg.page_token),
        'capi_enabled': cfg.capi_enabled,
        'capi_dataset_id': cfg.dataset_id,
        'capi_token_hint': _hint(cfg.capi_token),
        'capi_test_event_code': cfg.capi_test_event_code,
        'capi_crm_name': cfg.capi_crm_name,
        'capi_ready': cfg.capi_ready,
        'capi_stats': capi.stats(),
        'whatsapp_ready': cfg.whatsapp_ready,
        'meta_leads_ready': cfg.meta_leads_ready,
        'whatsapp_webhook_url': f'{base}/api/integrations/whatsapp/webhook/',
        'meta_leads_webhook_url': f'{base}/api/integrations/meta/leads/webhook/',
        'last_whatsapp_event': _last_event(WebhookEvent.WHATSAPP),
        'last_meta_leads_event': _last_event(WebhookEvent.META_LEADS),
    }


class IntegrationSettingsAPIView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsSuperAdmin]

    def get(self, request):
        return Response(_settings_payload(request, IntegrationSettings.load()))

    def patch(self, request):
        cfg = IntegrationSettings.load()
        data = request.data
        if 'phone_number_id' in data:
            value = str(data['phone_number_id'] or '').strip()
            if value and not value.isdigit():
                return Response({'detail': 'Phone Number ID must be digits only.'}, status=400)
            cfg.wa_phone_number_id = value
        if 'capi_dataset_id' in data:
            value = str(data['capi_dataset_id'] or '').strip()
            if value and not value.isdigit():
                return Response({'detail': 'Dataset ID must be digits only.'}, status=400)
            cfg.capi_dataset_id = value
        if 'capi_enabled' in data:
            cfg.capi_enabled = data['capi_enabled'] in (True, 'true', 'True', 1, '1')
        if 'capi_test_event_code' in data:
            code = str(data['capi_test_event_code'] or '').strip()
            if code and (len(code) > 40 or not code.replace('_', '').isalnum()):
                return Response({'detail': 'Test event code looks wrong (e.g. TEST12345).'}, status=400)
            cfg.capi_test_event_code = code
        if 'capi_crm_name' in data:
            cfg.capi_crm_name = (str(data['capi_crm_name'] or '').strip() or 'OfficeTracker')[:60]
        for field, key in (
            ('wa_access_token', 'access_token'),
            ('app_secret', 'app_secret'),
            ('page_token', 'page_token'),
            ('capi_token', 'capi_token'),
        ):
            value = str(data.get(key) or '').strip()
            if value:  # blank = leave as it is
                cfg.set_secret(field, value)
        for field in data.get('clear') or []:
            if field in ('wa_access_token', 'app_secret', 'page_token', 'capi_token'):
                cfg.set_secret(field, '')
        if data.get('regenerate_verify_token'):
            import secrets
            cfg.verify_token = secrets.token_urlsafe(24)
        cfg.updated_by = request.user
        cfg.save()
        return Response(_settings_payload(request, cfg))


class IntegrationTestAPIView(APIView):
    """POST {"target": "whatsapp" | "meta_leads"} - asks Meta if the saved token works."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsSuperAdmin]

    def post(self, request):
        cfg = IntegrationSettings.load()
        target = request.data.get('target')
        try:
            if target == 'whatsapp':
                if not (cfg.phone_number_id and cfg.wa_access_token):
                    return Response({'detail': 'Save the Phone Number ID and Access Token first.'}, status=400)
                info = graph.graph_request(
                    'GET', cfg.phone_number_id, token=cfg.wa_access_token,
                    params={'fields': 'display_phone_number,verified_name'})
                return Response({
                    'ok': True,
                    'name': info.get('verified_name', ''),
                    'number': info.get('display_phone_number', ''),
                })
            if target == 'meta_leads':
                if not cfg.page_token:
                    return Response({'detail': 'Save the Page Access Token first.'}, status=400)
                info = graph.graph_request(
                    'GET', 'me', token=cfg.page_token, params={'fields': 'id,name'})
                return Response({'ok': True, 'name': info.get('name', ''), 'number': ''})
            if target == 'capi':
                if not (cfg.dataset_id and cfg.capi_token):
                    return Response({'detail': 'Save the Dataset ID and Access Token first.'}, status=400)
                info = graph.graph_request(
                    'GET', cfg.dataset_id, token=cfg.capi_token, params={'fields': 'id,name'})
                return Response({'ok': True, 'name': info.get('name', ''), 'number': ''})
        except graph.GraphError as e:
            return Response({'detail': f'Meta says: {e}'}, status=400)
        return Response({'detail': 'target must be whatsapp, meta_leads or capi.'}, status=400)


class CapiSendAPIView(APIView):
    """POST {"retry_failed": true} - send whatever is waiting (and retry failed ones)."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsSuperAdmin]

    def post(self, request):
        cfg = IntegrationSettings.load()
        if not cfg.capi_ready:
            return Response(
                {'detail': 'Conversions API is off or not fully set (Dataset ID, Access Token).'},
                status=400)
        result = capi.retry_failed() if request.data.get('retry_failed') else capi.send_pending()
        return Response({**result, 'stats': capi.stats()})


def _window_open(lead):
    last_in = (WhatsAppMessage.objects.filter(lead=lead, direction=WhatsAppMessage.IN)
               .order_by('-created_at').values_list('created_at', flat=True).first())
    return bool(last_in and (timezone.now() - last_in).total_seconds() < WINDOW_HOURS * 3600)


class WhatsAppMessagesAPIView(APIView):
    """GET ?lead=<id> - the chat with one lead."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [CanManageLeads]

    def get(self, request):
        lead = get_object_or_404(Lead, pk=request.query_params.get('lead') or 0)
        rows = WhatsAppMessage.objects.filter(lead=lead).order_by('-created_at', '-id')[:200]
        items = [
            {
                'id': m.id,
                'direction': m.direction,
                'text': m.text,
                'msg_type': m.msg_type,
                'status': m.status,
                'created_at': m.created_at,
            }
            for m in reversed(list(rows))
        ]
        cfg = IntegrationSettings.load()
        return Response({
            'configured': cfg.whatsapp_ready,
            'can_reply': cfg.whatsapp_ready and _window_open(lead),
            'has_number': bool(services.wa_number(lead.whatsapp or lead.phone)),
            'messages': items,
        })


class WhatsAppSendAPIView(APIView):
    """POST {"lead": id, "text": "..."} - free-form reply, only inside Meta's 24-hour window."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [CanManageLeads]

    def post(self, request):
        cfg = IntegrationSettings.load()
        if not cfg.whatsapp_ready:
            return Response({'detail': 'WhatsApp is not connected yet.'}, status=400)
        lead = get_object_or_404(Lead, pk=request.data.get('lead') or 0)
        text = str(request.data.get('text') or '').strip()
        if not text:
            return Response({'detail': 'Message is empty.'}, status=400)
        if len(text) > 4096:
            return Response({'detail': 'Message is too long (max 4096 characters).'}, status=400)
        number = services.wa_number(lead.whatsapp or lead.phone)
        if not number:
            return Response({'detail': 'This lead has no WhatsApp / phone number.'}, status=400)
        if not _window_open(lead):
            return Response({
                'detail': 'Customer replied illa (last 24 hours). Meta rule: antha neram '
                          'approved template message thaan anuppa mudiyum.'}, status=400)
        try:
            res = graph.graph_request(
                'POST', f'{cfg.phone_number_id}/messages', token=cfg.wa_access_token,
                json_body={
                    'messaging_product': 'whatsapp', 'to': number,
                    'type': 'text', 'text': {'body': text, 'preview_url': False},
                })
        except graph.GraphError as e:
            return Response({'detail': f'WhatsApp send failed: {e}'}, status=502)
        wa_id = ((res.get('messages') or [{}])[0]).get('id') or f'local-{timezone.now().timestamp()}'
        msg = WhatsAppMessage.objects.create(
            lead=lead, wa_message_id=wa_id, phone=number,
            direction=WhatsAppMessage.OUT, msg_type='text', text=text,
            status=WhatsAppMessage.SENT, sent_by=request.user,
            created_at=timezone.now())
        return Response({
            'id': msg.id, 'direction': 'OUT', 'text': msg.text,
            'msg_type': 'text', 'status': msg.status, 'created_at': msg.created_at,
        }, status=201)
