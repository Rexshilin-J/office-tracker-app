"""WhatsApp message + Meta Lead Ads -> Leads. Everything here is idempotent: Meta retries."""
import logging
import os
import re
from datetime import datetime, timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.notifications.signals import notify
from leads.models import Lead, LeadActivity

from . import capi, graph
from .models import ExternalLead, WhatsAppMessage

logger = logging.getLogger(__name__)
User = get_user_model()

STATUS_RANK = {'SENT': 1, 'DELIVERED': 2, 'READ': 3}


# ----------------------------------------------------------------- phones
def digits(value):
    return re.sub(r'\D', '', value or '')


def wa_number(value):
    """Digits with country code. A bare 10-digit number gets the default code (India: 91)."""
    d = digits(value)
    if len(d) == 10:
        d = os.getenv('WHATSAPP_DEFAULT_COUNTRY_CODE', '91') + d
    return d


def find_lead_by_number(number):
    """The existing Lead whose phone / whatsapp ends with the same 10 digits."""
    d = digits(number)
    tail = d[-10:]
    if len(tail) < 7:
        return None
    last4 = tail[-4:]
    for lead in Lead.objects.filter(
        Q(phone__endswith=last4) | Q(whatsapp__endswith=last4)
    ).order_by('-created_at'):
        if tail in (digits(lead.phone)[-10:], digits(lead.whatsapp)[-10:]):
            return lead
    return None


def _super_admin_ids():
    return list(
        User.objects.filter(
            is_active=True, employee_profile__role='SUPER_ADMIN'
        ).values_list('pk', flat=True)
    )


def _tell_team(lead, title, message):
    ids = set(_super_admin_ids())
    if lead.assigned_to_id:
        ids.add(lead.assigned_to_id)
    notify(ids, 'ANNOUNCEMENT', title, message)


def _log(lead, message, **meta):
    LeadActivity.objects.create(
        lead=lead, activity_type=LeadActivity.Type.NOTE, message=message, metadata=meta)


# --------------------------------------------------------------- WhatsApp
def _message_text(msg):
    kind = msg.get('type', 'text')
    if kind == 'text':
        return (msg.get('text') or {}).get('body', '')
    if kind == 'interactive':
        inter = msg.get('interactive') or {}
        reply = inter.get('button_reply') or inter.get('list_reply') or {}
        return reply.get('title', '[Interactive reply]')
    if kind == 'button':
        return (msg.get('button') or {}).get('text', '[Button]')
    inner = msg.get(kind) or {}
    caption = inner.get('caption', '') if isinstance(inner, dict) else ''
    label = f'[{kind.capitalize()}]'
    return f'{label} {caption}'.strip()


def _when(ts):
    try:
        return datetime.fromtimestamp(int(ts), tz=dt_timezone.utc)
    except (TypeError, ValueError, OSError):
        return timezone.now()


def _lead_for_incoming(wa_id, name, first_text, referral):
    lead = find_lead_by_number(wa_id)
    if lead:
        return lead, False
    notes = []
    if first_text:
        notes.append(f'First WhatsApp message: {first_text[:300]}')
    if referral:
        ad = ' / '.join(
            str(referral.get(k)) for k in ('headline', 'source_url') if referral.get(k))
        if ad:
            notes.append(f'Came from a Click-to-WhatsApp ad: {ad}')
    lead = Lead.objects.create(
        name=(name or f'WhatsApp +{wa_id}')[:200],
        phone=f'+{wa_id}',
        whatsapp=f'+{wa_id}',
        source=Lead.Source.META_ADS if referral else Lead.Source.WHATSAPP,
        status=Lead.Status.NEW,
        client_type=Lead.ClientType.INDIVIDUAL,
        notes='\n'.join(notes),
    )
    LeadActivity.objects.create(
        lead=lead, activity_type=LeadActivity.Type.CREATED,
        message='Lead created automatically from a WhatsApp message.',
        metadata={'provider': 'whatsapp'})
    return lead, True


def process_whatsapp_payload(payload):
    """Handle one webhook body. Returns counters for the event log."""
    out = {'messages': 0, 'new_leads': 0, 'statuses': 0, 'duplicates': 0}
    for entry in payload.get('entry') or []:
        for change in entry.get('changes') or []:
            value = change.get('value') or {}
            names = {
                c.get('wa_id'): (c.get('profile') or {}).get('name', '')
                for c in value.get('contacts') or []
            }
            for msg in value.get('messages') or []:
                try:
                    _handle_incoming(msg, names, out)
                except Exception:  # noqa: BLE001 - one bad message must not drop the rest
                    logger.exception('WhatsApp message could not be saved')
            for st in value.get('statuses') or []:
                new = (st.get('status') or '').upper()
                if new not in STATUS_RANK and new != 'FAILED':
                    continue
                row = WhatsAppMessage.objects.filter(
                    wa_message_id=st.get('id'), direction=WhatsAppMessage.OUT).first()
                if row and (new == 'FAILED' or STATUS_RANK[new] > STATUS_RANK.get(row.status, 0)):
                    row.status = new
                    row.save(update_fields=['status'])
                    out['statuses'] += 1
    return out


def _handle_incoming(msg, names, out):
    wa_id = digits(msg.get('from'))
    msg_id = msg.get('id')
    if not wa_id or not msg_id:
        return
    if WhatsAppMessage.objects.filter(wa_message_id=msg_id).exists():
        out['duplicates'] += 1
        return
    text = _message_text(msg)
    with transaction.atomic():
        lead, created = _lead_for_incoming(
            wa_id, names.get(msg.get('from')) or names.get(wa_id),
            text, msg.get('referral'))
        try:
            WhatsAppMessage.objects.create(
                lead=lead, wa_message_id=msg_id, phone=wa_id,
                direction=WhatsAppMessage.IN, msg_type=msg.get('type', 'text')[:20],
                text=text, status=WhatsAppMessage.RECEIVED,
                created_at=_when(msg.get('timestamp')))
        except IntegrityError:  # same message arrived twice at once
            out['duplicates'] += 1
            return
    out['messages'] += 1
    if created:
        out['new_leads'] += 1
        _tell_team(lead, 'New WhatsApp lead', f'{lead.name}: {text[:120]}')
    else:
        _tell_team(lead, f'WhatsApp from {lead.name}', text[:140])


# ------------------------------------------------------------- Lead Ads
FIELD_ALIASES = {
    'name': ('full_name', 'name'),
    'first': ('first_name',),
    'last': ('last_name',),
    'email': ('email', 'work_email'),
    'phone': ('phone_number', 'phone', 'mobile_number', 'work_phone_number'),
    'company': ('company_name', 'company'),
    'city': ('city', 'street_address'),
}


def _answers(field_data):
    return {
        (f.get('name') or '').lower(): ', '.join(str(v) for v in (f.get('values') or []))
        for f in field_data or []
    }


def _pick(answers, key):
    for alias in FIELD_ALIASES[key]:
        if answers.get(alias):
            return answers[alias]
    return ''


def lead_from_form(leadgen_id, details, change_value):
    """Create (or reuse by phone) the Lead for one Lead Ads form entry."""
    answers = _answers(details.get('field_data'))
    name = _pick(answers, 'name') or ' '.join(
        x for x in (_pick(answers, 'first'), _pick(answers, 'last')) if x)
    phone = _pick(answers, 'phone')
    known = {a for k in FIELD_ALIASES for a in FIELD_ALIASES[k]}
    extra = [f'{k}: {v}' for k, v in answers.items() if k not in known and v]
    notes = '\n'.join(
        [f'Meta Lead Ad form {change_value.get("form_id", "")}'.strip()] + extra)

    existing = find_lead_by_number(phone) if phone else None
    if existing:
        _log(existing, 'Filled another Meta Lead Ad form.', leadgen_id=leadgen_id)
        return existing, False
    lead = Lead.objects.create(
        name=(name or f'Meta lead {leadgen_id[-6:]}')[:200],
        company_name=_pick(answers, 'company')[:200],
        phone=phone[:30], whatsapp=phone[:30],
        email=_pick(answers, 'email')[:254],
        address=_pick(answers, 'city'),
        source=Lead.Source.META_ADS, status=Lead.Status.NEW,
        client_type=(Lead.ClientType.COMPANY if _pick(answers, 'company')
                     else Lead.ClientType.INDIVIDUAL),
        notes=notes,
    )
    LeadActivity.objects.create(
        lead=lead, activity_type=LeadActivity.Type.CREATED,
        message='Lead created automatically from a Meta Lead Ad.',
        metadata={'provider': 'meta_lead_ads', 'leadgen_id': leadgen_id})
    return lead, True


def process_lead_ads_payload(payload, page_token):
    """Returns (counters, retry). retry=True -> answer 5xx so Meta sends it again."""
    out = {'new_leads': 0, 'duplicates': 0, 'failed': 0}
    retry = False
    for entry in payload.get('entry') or []:
        for change in entry.get('changes') or []:
            if change.get('field') != 'leadgen':
                continue
            value = change.get('value') or {}
            leadgen_id = str(value.get('leadgen_id') or '')
            if not leadgen_id:
                continue
            if ExternalLead.objects.filter(
                    provider='META_LEAD_ADS', external_id=leadgen_id).exists():
                out['duplicates'] += 1
                continue
            try:
                details = graph.graph_request('GET', leadgen_id, token=page_token)
                with transaction.atomic():
                    lead, created = lead_from_form(leadgen_id, details, value)
                    ExternalLead.objects.create(
                        provider='META_LEAD_ADS', external_id=leadgen_id, lead=lead)
                    capi.enqueue(lead, 'Lead')  # the raw lead = first funnel stage
            except graph.GraphError as e:
                logger.warning('Lead Ads fetch failed for %s: %s', leadgen_id, e)
                out['failed'] += 1
                retry = retry or e.retryable
                continue
            except IntegrityError:
                out['duplicates'] += 1
                continue
            if created:
                out['new_leads'] += 1
                _tell_team(lead, 'New Meta Ads lead', f'{lead.name} {lead.phone}'.strip())
    capi.send_pending()  # also retries anything that failed earlier
    return out, retry
