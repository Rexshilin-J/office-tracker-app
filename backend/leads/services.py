"""Lead -> Client (+ optional Project) conversion.

Everything happens inside one database transaction: if anything fails (for
example the project cannot be created) nothing is saved, so a lead is never
left half converted.
"""
import re

from django.apps import apps
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.permissions import get_role
from rest_framework.exceptions import ValidationError

from .models import CLIENT_MODEL, PROJECT_MODEL, Lead, LeadActivity


class ConversionError(Exception):
    """Carries an HTTP status and a JSON payload back to the view."""

    def __init__(self, status, payload):
        super().__init__(payload.get('message', ''))
        payload.setdefault('detail', payload.get('message', ''))
        self.status = status
        self.payload = payload


def client_model():
    return apps.get_model(CLIENT_MODEL)


def project_model():
    return apps.get_model(PROJECT_MODEL)


def _field_names(model):
    return {f.name for f in model._meta.concrete_fields}


def _digits(phone):
    d = re.sub(r'\D', '', phone or '')
    return d[-10:] if len(d) > 10 else d


def find_duplicate_clients(*, phone='', email='', company_name=''):
    """Existing clients that share a phone, email or company name."""
    Client = client_model()
    names = _field_names(Client)
    found = {}

    def hit(client, reason):
        entry = found.setdefault(client.pk, {'client': client, 'matched_on': []})
        if reason not in entry['matched_on']:
            entry['matched_on'].append(reason)

    wanted = _digits(phone)
    if wanted and len(wanted) >= 7 and 'phone' in names:
        for c in Client.objects.exclude(phone='').exclude(phone__isnull=True):
            if _digits(c.phone) == wanted:
                hit(c, 'phone')
    if email and 'email' in names:
        for c in Client.objects.filter(email__iexact=email.strip()):
            hit(c, 'email')
    if company_name and 'company_name' in names:
        for c in Client.objects.filter(company_name__iexact=company_name.strip()):
            hit(c, 'company_name')

    return [
        {
            'id': e['client'].pk,
            'company_name': getattr(e['client'], 'company_name', str(e['client'])),
            'contact_person': getattr(e['client'], 'contact_person', '') or '',
            'phone': getattr(e['client'], 'phone', '') or '',
            'email': getattr(e['client'], 'email', '') or '',
            'matched_on': e['matched_on'],
        }
        for e in found.values()
    ]


def _create(model, values, user=None, m2m=None):
    """Create a row using only the fields that exist on the model."""
    names = _field_names(model)
    kwargs = {k: v for k, v in values.items() if k in names}
    if user is not None and 'created_by' in names:
        kwargs.setdefault('created_by', user)
    obj = model(**kwargs)
    obj.save()
    for name, items in (m2m or {}).items():
        if hasattr(obj, name):
            getattr(obj, name).set(items)
    return obj


def _lead_text(lead):
    parts = []
    if lead.requirements.strip():
        parts.append(f'Requirements:\n{lead.requirements.strip()}')
    if lead.notes.strip():
        parts.append(f'Notes:\n{lead.notes.strip()}')
    return '\n\n'.join(parts)


def _client_notes(lead, data, transfer_notes, today):
    lines = [f'Converted from Lead #{lead.pk} ({lead.name}) on {today}.',
             f'Client type: {data["client_type"].title()}']
    for label, key in (('WhatsApp', 'whatsapp'), ('Industry', 'industry'),
                       ('Service type', 'service_type')):
        if data.get(key):
            lines.append(f'{label}: {data[key]}')
    if lead.source:
        lines.append(f'Lead source: {lead.get_source_display()}')
    text = '\n'.join(lines)
    if transfer_notes and _lead_text(lead):
        text += '\n\n' + _lead_text(lead)
    return text


def _project_description(lead, pdata, transfer_notes):
    head = []
    if pdata.get('project_type'):
        head.append(f'Project type: {pdata["project_type"]}')
    if pdata.get('service_category'):
        head.append(f'Service category: {pdata["service_category"]}')
    if pdata.get('budget') is not None:
        head.append(f'Estimated budget: {pdata["budget"]}')
    text = (pdata.get('description') or '').strip()
    if head:
        text = (text + '\n\n' if text else '') + '\n'.join(head)
    if transfer_notes and _lead_text(lead):
        text = (text + '\n\n' if text else '') + f'From lead #{lead.pk}:\n' + _lead_text(lead)
    return text


def _name(obj, attr):
    return getattr(obj, attr, None) or str(obj)


def convert_lead(*, lead_id, user, data):
    try:
        with transaction.atomic():
            return _convert(lead_id=lead_id, user=user, data=data)
    except IntegrityError as exc:  # rolled back by the atomic block
        raise ConversionError(400, {
            'code': 'conversion_failed',
            'message': f'Conversion failed and nothing was saved: {exc}',
        })


def _convert(*, lead_id, user, data):
    # Row lock: two admins pressing Confirm at once can only convert once.
    lead = Lead.objects.select_for_update().get(pk=lead_id)
    opts = data['options']
    create_project = opts['create_project']
    transfer_notes = opts['transfer_notes']

    if lead.is_converted:
        raise ConversionError(409, {
            'code': 'already_converted',
            'message': 'This lead has already been converted.',
        })
    if lead.status != Lead.Status.WON:
        raise ConversionError(400, {
            'code': 'not_won',
            'message': 'Only leads with status WON can be converted.',
        })

    Client = client_model()
    now = timezone.now()
    today = timezone.localdate().isoformat()
    who = user.get_username()
    client_created = False

    existing_id = data.get('existing_client_id')
    if existing_id:
        try:
            client = Client.objects.get(pk=existing_id)
        except Client.DoesNotExist:
            raise ValidationError({'existing_client_id': 'That client does not exist.'})
    else:
        cdata = data['client']
        duplicates = find_duplicate_clients(
            phone=cdata.get('phone', ''), email=cdata.get('email', ''),
            company_name=cdata['company_name'])
        if duplicates:
            if not data.get('allow_duplicate'):
                raise ConversionError(409, {
                    'code': 'duplicate_found',
                    'message': 'A client with the same phone, email or company name already exists.',
                    'duplicates': duplicates,
                })
            if get_role(user) != 'SUPER_ADMIN':
                raise ConversionError(403, {
                    'code': 'duplicate_not_allowed',
                    'message': 'You are not allowed to create a duplicate client.',
                })
        website = (cdata.get('website') or '').strip()
        if website and not re.match(r'^https?://', website, re.I):
            website = 'https://' + website
        client = _create(Client, {
            'company_name': cdata['company_name'],
            'contact_person': cdata.get('contact_person') or lead.name,
            'email': cdata.get('email', ''),
            'phone': cdata.get('phone', ''),
            'website': website,
            'address': cdata.get('address', ''),
            'notes': _client_notes(lead, cdata, transfer_notes, today),
        }, user=user)
        client_created = True

    project = None
    if create_project:
        pdata = data['project']
        Project = project_model()
        try:
            project = _create(Project, {
                'name': pdata['name'],
                'description': _project_description(lead, pdata, transfer_notes),
                'client': client,
                'project_manager': pdata.get('project_manager'),
                'start_date': pdata.get('start_date'),
                'deadline': pdata.get('deadline'),
                'status': 'PLANNING',
                'priority': pdata.get('priority', 'MEDIUM'),
                'budget': pdata.get('budget'),
            }, user=user, m2m={'team_members': pdata.get('team_members', [])})
        except (IntegrityError, ValueError, TypeError) as exc:
            # Raising inside the atomic block rolls the client back too.
            raise ConversionError(400, {
                'code': 'project_failed',
                'message': f'Project could not be created, so nothing was saved: {exc}',
            })

    previous = lead.status
    lead.status = Lead.Status.CONVERTED
    lead.converted_client = client
    lead.converted_project = project
    lead.converted_at = now
    lead.converted_by = user
    lead.save()

    client_label = _name(client, 'company_name')
    acts = [
        (LeadActivity.Type.STATUS_CHANGED,
         f'Status changed from {previous} to CONVERTED.', {}),
        (LeadActivity.Type.CONVERTED_TO_CLIENT if client_created
         else LeadActivity.Type.LINKED_TO_CLIENT,
         (f'Converted to client "{client_label}" (ID {client.pk}).' if client_created
          else f'Linked to existing client "{client_label}" (ID {client.pk}).')
         + f' Converted by {who} on {now:%Y-%m-%d %H:%M}.',
         {'client_id': client.pk}),
    ]
    if project:
        acts.append((LeadActivity.Type.PROJECT_CREATED,
                     f'Project "{_name(project, "name")}" (ID {project.pk}) created.',
                     {'project_id': project.pk}))
    for kind, msg, meta in acts:
        LeadActivity.objects.create(
            lead=lead, activity_type=kind, message=msg, created_by=user, metadata=meta)

    return {
        'lead_id': lead.pk,
        'client': {'id': client.pk, 'name': client_label, 'created': client_created},
        'project': ({'id': project.pk, 'name': _name(project, 'name')}
                    if project else None),
        'converted_at': now,
        'converted_by': who,
    }
