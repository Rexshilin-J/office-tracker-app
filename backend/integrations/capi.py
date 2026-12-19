"""
Conversions API for CRM: tells Meta how every Lead Ads lead moves through our
funnel (Lead -> Contacted -> ... -> Won / Lost) so Meta can find more leads
like the good ones. Only leads that came from a Meta Lead Ad have the
`lead_id` Meta needs, so only those are reported.

Payload format: Meta "Conversions API for CRM" payload specification.
"""
import hashlib
import logging
from datetime import timedelta

from django.utils import timezone

from leads.models import Lead

from . import graph
from .models import CapiEvent, ExternalLead, IntegrationSettings

logger = logging.getLogger(__name__)
MAX_AGE = timedelta(days=7)  # Meta ignores events older than 7 days


def _sha256(value):
    return hashlib.sha256(value.encode()).hexdigest()


def hashed_email(email):
    e = (email or '').strip().lower()
    return _sha256(e) if '@' in e else None


def hashed_phone(phone):
    from .services import wa_number  # late: services imports this module

    d = wa_number(phone)  # digits only, country code, no "+"
    return _sha256(d) if len(d) >= 8 else None


def enqueue(lead, event_name, when=None):
    """Queue one event per Meta lead form this lead came from. No-op when switched off."""
    cfg = IntegrationSettings.load()
    if not cfg.capi_enabled:
        return 0
    when = when or timezone.now()
    made = 0
    for ref in ExternalLead.objects.filter(lead=lead, provider='META_LEAD_ADS'):
        event_id = f'ot-{ref.external_id}-{event_name.lower().replace(" ", "_")}-{int(when.timestamp())}'
        _, created = CapiEvent.objects.get_or_create(
            event_id=event_id,
            defaults={
                'lead': lead, 'meta_lead_id': ref.external_id,
                'event_name': event_name, 'event_time': when,
            })
        made += int(created)
    return made


def _payload(cfg, ev):
    user = {'lead_id': int(ev.meta_lead_id) if ev.meta_lead_id.isdigit() else ev.meta_lead_id}
    em = hashed_email(ev.lead.email)
    ph = hashed_phone(ev.lead.whatsapp or ev.lead.phone)
    if em:
        user['em'] = [em]
    if ph:
        user['ph'] = [ph]
    body = {
        'access_token': cfg.capi_token,
        'data': [{
            'event_name': ev.event_name,
            'event_time': int(ev.event_time.timestamp()),
            'event_id': ev.event_id,
            'action_source': 'system_generated',
            'user_data': user,
            'custom_data': {
                'lead_event_source': cfg.capi_crm_name or 'OfficeTracker',
                'event_source': 'crm',
            },
        }],
    }
    if cfg.capi_test_event_code:
        body['test_event_code'] = cfg.capi_test_event_code
    return body


def send_pending(limit=25):
    """Send queued events. Never raises. Returns {'sent','failed','skipped'}."""
    out = {'sent': 0, 'failed': 0, 'skipped': 0}
    try:
        cfg = IntegrationSettings.load()
        if not cfg.capi_ready:
            return out
        now = timezone.now()
        rows = (CapiEvent.objects
                .filter(status__in=[CapiEvent.PENDING, CapiEvent.FAILED],
                        attempts__lt=CapiEvent.MAX_ATTEMPTS)
                .select_related('lead').order_by('created_at', 'id')[:limit])
        for ev in rows:
            if now - ev.event_time > MAX_AGE:
                ev.status, ev.last_error = CapiEvent.SKIPPED, 'Older than 7 days - Meta ignores it.'
                ev.save(update_fields=['status', 'last_error'])
                out['skipped'] += 1
                continue
            ev.attempts += 1
            try:
                graph.graph_request(
                    'POST', f'{cfg.dataset_id}/events', token=cfg.capi_token,
                    json_body=_payload(cfg, ev), timeout=8)
            except graph.GraphError as e:
                ev.status = CapiEvent.FAILED
                ev.last_error = str(e)[:300]
                if not e.retryable:
                    ev.attempts = CapiEvent.MAX_ATTEMPTS  # a bad request will not fix itself
                ev.save(update_fields=['status', 'attempts', 'last_error'])
                out['failed'] += 1
                continue
            ev.status, ev.last_error, ev.sent_at = CapiEvent.SENT, '', timezone.now()
            ev.save(update_fields=['status', 'attempts', 'last_error', 'sent_at'])
            out['sent'] += 1
    except Exception:  # noqa: BLE001 - reporting to Meta must never break the app
        logger.exception('Conversions API send failed')
    return out


def retry_failed():
    """Give failed events (younger than 7 days) another chance, then send."""
    CapiEvent.objects.filter(
        status=CapiEvent.FAILED, event_time__gte=timezone.now() - MAX_AGE
    ).update(attempts=0)
    return send_pending()


def on_status_change(lead):
    """Called after a Lead's status really changed."""
    if lead.status == Lead.Status.NEW:
        return
    if enqueue(lead, Lead.Status(lead.status).label):
        send_pending()


def stats():
    rows = {s: CapiEvent.objects.filter(status=s).count()
            for s in (CapiEvent.PENDING, CapiEvent.SENT, CapiEvent.FAILED, CapiEvent.SKIPPED)}
    last = CapiEvent.objects.exclude(last_error='').order_by('-id').first()
    return {
        'sent': rows['SENT'], 'pending': rows['PENDING'],
        'failed': rows['FAILED'], 'skipped': rows['SKIPPED'],
        'last_error': last.last_error if last else '',
    }
