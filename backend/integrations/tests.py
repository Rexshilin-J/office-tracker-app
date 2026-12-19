import hashlib
import hmac
import json
import time
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.accounts.models import EmployeeProfile
from apps.notifications.models import Notification
from leads.models import Lead

from . import crypto, graph
from .models import CapiEvent, ExternalLead, IntegrationSettings, WebhookEvent, WhatsAppMessage

User = get_user_model()
SECRET = 'app-secret-123'
WEBHOOK = '/api/integrations/whatsapp/webhook/'
ADS_WEBHOOK = '/api/integrations/meta/leads/webhook/'


def make_user(name, role):
    u = User.objects.create_user(name, f'{name}@x.com', 'pass12345')
    EmployeeProfile.objects.create(user=u, employee_id=f'ID-{name}', role=role)
    return u


def configure(**extra):
    cfg = IntegrationSettings.load()
    cfg.wa_phone_number_id = '1055'
    cfg.set_secret('app_secret', SECRET)
    cfg.set_secret('wa_access_token', 'wa-token-xyz')
    cfg.set_secret('page_token', 'page-token-xyz')
    cfg.save()
    return cfg


def sign(body, secret=SECRET):
    return 'sha256=' + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def wa_payload(wa_from='919876543210', text='Hi, need a website', msg_id='wamid.1',
               name='Ravi', ts=None, referral=None, statuses=None):
    value = {'metadata': {'phone_number_id': '1055'}}
    if wa_from:
        msg = {'from': wa_from, 'id': msg_id, 'timestamp': str(ts or int(time.time())),
               'type': 'text', 'text': {'body': text}}
        if referral:
            msg['referral'] = referral
        value['messages'] = [msg]
        value['contacts'] = [{'wa_id': wa_from, 'profile': {'name': name}}]
    if statuses:
        value['statuses'] = statuses
    return {'object': 'whatsapp_business_account',
            'entry': [{'id': '1', 'changes': [{'field': 'messages', 'value': value}]}]}


class WebhookBase(APITestCase):
    def setUp(self):
        self.admin = make_user('admin', 'SUPER_ADMIN')
        self.hr = make_user('hr', 'HR')
        self.emp = make_user('emp', 'EMPLOYEE')
        self.cfg = configure()

    def post(self, payload, url=WEBHOOK, secret=SECRET, signed=True):
        body = json.dumps(payload).encode()
        headers = {'HTTP_X_HUB_SIGNATURE_256': sign(body, secret)} if signed else {}
        return self.client.post(url, data=body, content_type='application/json', **headers)

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')


class CryptoTests(TestCase):
    def test_round_trip_and_not_plain(self):
        enc = crypto.encrypt('secret-token')
        self.assertNotIn('secret-token', enc)
        self.assertEqual(crypto.decrypt(enc), 'secret-token')
        self.assertEqual(crypto.decrypt('garbage'), '')
        self.assertEqual(crypto.decrypt(''), '')


class VerifyHandshakeTests(WebhookBase):
    def test_correct_token_returns_challenge(self):
        res = self.client.get(WEBHOOK, {
            'hub.mode': 'subscribe', 'hub.challenge': '4242',
            'hub.verify_token': self.cfg.verify_token})
        self.assertEqual((res.status_code, res.content), (200, b'4242'))
        res = self.client.get(ADS_WEBHOOK, {
            'hub.mode': 'subscribe', 'hub.challenge': '7',
            'hub.verify_token': self.cfg.verify_token})
        self.assertEqual(res.content, b'7')

    def test_wrong_or_missing_token_rejected(self):
        for params in (
            {'hub.mode': 'subscribe', 'hub.challenge': '1', 'hub.verify_token': 'nope'},
            {'hub.mode': 'subscribe', 'hub.challenge': '1'},
            {'hub.mode': 'subscribe', 'hub.challenge': '1', 'hub.verify_token': ''},
        ):
            self.assertEqual(self.client.get(WEBHOOK, params).status_code, 403)


class WhatsAppWebhookTests(WebhookBase):
    def test_unsigned_or_wrongly_signed_is_rejected_and_saves_nothing(self):
        self.assertEqual(self.post(wa_payload(), signed=False).status_code, 403)
        self.assertEqual(self.post(wa_payload(), secret='wrong').status_code, 403)
        self.assertEqual(Lead.objects.count(), 0)
        self.assertEqual(WhatsAppMessage.objects.count(), 0)
        self.assertTrue(WebhookEvent.objects.filter(ok=False).exists())

    def test_no_app_secret_configured_means_nothing_is_accepted(self):
        self.cfg.set_secret('app_secret', '')
        self.cfg.save()
        self.assertEqual(self.post(wa_payload()).status_code, 403)
        self.assertEqual(Lead.objects.count(), 0)

    def test_new_number_becomes_a_lead_with_the_message(self):
        res = self.post(wa_payload())
        self.assertEqual(res.status_code, 200, res.content)
        lead = Lead.objects.get()
        self.assertEqual(lead.name, 'Ravi')
        self.assertEqual(lead.whatsapp, '+919876543210')
        self.assertEqual(lead.source, 'WHATSAPP')
        self.assertEqual(lead.status, 'NEW')
        msg = WhatsAppMessage.objects.get()
        self.assertEqual((msg.lead_id, msg.direction, msg.text),
                         (lead.id, 'IN', 'Hi, need a website'))
        self.assertTrue(lead.activities.filter(activity_type='CREATED').exists())
        # super admin was told
        self.assertTrue(Notification.objects.filter(recipient=self.admin).exists())

    def test_meta_retry_does_not_duplicate(self):
        self.post(wa_payload())
        again = self.post(wa_payload())
        self.assertEqual(again.json()['duplicates'], 1)
        self.assertEqual((Lead.objects.count(), WhatsAppMessage.objects.count()), (1, 1))

    def test_existing_lead_is_matched_by_number_whatever_the_format(self):
        lead = Lead.objects.create(name='Known', phone='98765 43210')
        self.post(wa_payload(msg_id='wamid.9'))
        self.assertEqual(Lead.objects.count(), 1)
        self.assertEqual(WhatsAppMessage.objects.get().lead_id, lead.id)
        other = Lead.objects.create(name='Other', whatsapp='+91 99999 12345')
        self.post(wa_payload(wa_from='919999912345', msg_id='wamid.10'))
        self.assertEqual(WhatsAppMessage.objects.get(wa_message_id='wamid.10').lead_id, other.id)
        self.assertEqual(Lead.objects.count(), 2)

    def test_click_to_whatsapp_ad_is_marked_as_meta_ads(self):
        self.post(wa_payload(referral={'headline': 'Diwali offer', 'source_url': 'https://fb.me/x'}))
        lead = Lead.objects.get()
        self.assertEqual(lead.source, 'META_ADS')
        self.assertIn('Diwali offer', lead.notes)

    def test_status_updates_only_move_forward(self):
        lead = Lead.objects.create(name='L', whatsapp='919876543210')
        msg = WhatsAppMessage.objects.create(
            lead=lead, wa_message_id='wamid.out', phone='919876543210',
            direction='OUT', text='hello', status='SENT', created_at=timezone.now())
        self.post(wa_payload(wa_from=None, statuses=[{'id': 'wamid.out', 'status': 'read'}]))
        msg.refresh_from_db()
        self.assertEqual(msg.status, 'READ')
        self.post(wa_payload(wa_from=None, statuses=[{'id': 'wamid.out', 'status': 'delivered'}]))
        msg.refresh_from_db()
        self.assertEqual(msg.status, 'READ')

    def test_media_message_is_stored_as_a_label(self):
        payload = wa_payload()
        payload['entry'][0]['changes'][0]['value']['messages'][0] = {
            'from': '919876543210', 'id': 'wamid.img', 'timestamp': '1', 'type': 'image',
            'image': {'caption': 'my logo', 'id': 'm1'}}
        self.post(payload)
        self.assertEqual(WhatsAppMessage.objects.get().text, '[Image] my logo')


class LeadAdsWebhookTests(WebhookBase):
    def payload(self, leadgen_id='555'):
        return {'object': 'page', 'entry': [{'id': 'p1', 'changes': [{
            'field': 'leadgen',
            'value': {'leadgen_id': leadgen_id, 'form_id': 'f9', 'page_id': 'p1'}}]}]}

    def details(self):
        return {'id': '555', 'field_data': [
            {'name': 'full_name', 'values': ['Anita Rao']},
            {'name': 'email', 'values': ['anita@acme.com']},
            {'name': 'phone_number', 'values': ['+919123456780']},
            {'name': 'company_name', 'values': ['Acme']},
            {'name': 'budget', 'values': ['50000']},
        ]}

    def test_form_becomes_a_lead_once(self):
        with mock.patch('integrations.graph.graph_request', return_value=self.details()) as g:
            self.assertEqual(self.post(self.payload(), ADS_WEBHOOK).status_code, 200)
            self.assertEqual(g.call_args.kwargs['token'], 'page-token-xyz')
            self.post(self.payload(), ADS_WEBHOOK)  # Meta retry
        lead = Lead.objects.get()
        self.assertEqual((lead.name, lead.email, lead.company_name, lead.source),
                         ('Anita Rao', 'anita@acme.com', 'Acme', 'META_ADS'))
        self.assertIn('budget: 50000', lead.notes)
        self.assertEqual(ExternalLead.objects.count(), 1)

    def test_same_phone_reuses_the_existing_lead(self):
        Lead.objects.create(name='Old', phone='9123456780')
        with mock.patch('integrations.graph.graph_request', return_value=self.details()):
            self.post(self.payload(), ADS_WEBHOOK)
        self.assertEqual(Lead.objects.count(), 1)
        self.assertEqual(ExternalLead.objects.count(), 1)

    def test_temporary_meta_error_asks_meta_to_retry(self):
        err = graph.GraphError('boom', status=503, retryable=True)
        with mock.patch('integrations.graph.graph_request', side_effect=err):
            res = self.post(self.payload(), ADS_WEBHOOK)
        self.assertEqual(res.status_code, 502)
        self.assertEqual(Lead.objects.count(), 0)
        self.assertEqual(ExternalLead.objects.count(), 0)

    def test_permanent_error_is_logged_not_retried(self):
        err = graph.GraphError('bad token', status=400, retryable=False)
        with mock.patch('integrations.graph.graph_request', side_effect=err):
            res = self.post(self.payload(), ADS_WEBHOOK)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(WebhookEvent.objects.filter(source='meta_leads', ok=False).exists())

    def test_unsigned_rejected(self):
        self.assertEqual(self.post(self.payload(), ADS_WEBHOOK, signed=False).status_code, 403)


class SettingsAPITests(WebhookBase):
    URL = '/api/integrations/settings/'

    def test_only_super_admin(self):
        for user in (self.hr, self.emp):
            self.auth(user)
            self.assertEqual(self.client.get(self.URL).status_code, 403)
        self.client.credentials()
        self.assertEqual(self.client.get(self.URL).status_code, 401)
        self.auth(self.admin)
        self.assertEqual(self.client.get(self.URL).status_code, 200)

    def test_secrets_are_never_returned_only_a_hint(self):
        self.auth(self.admin)
        res = self.client.get(self.URL)
        blob = json.dumps(res.json())
        for secret in (SECRET, 'wa-token-xyz', 'page-token-xyz'):
            self.assertNotIn(secret, blob)
        self.assertEqual(res.json()['access_token_hint'], '\u2022\u2022\u2022\u2022-xyz')
        self.assertTrue(res.json()['whatsapp_ready'])
        self.assertTrue(res.json()['whatsapp_webhook_url'].endswith('/api/integrations/whatsapp/webhook/'))

    def test_saved_encrypted_and_blank_keeps_old_value(self):
        self.auth(self.admin)
        res = self.client.patch(self.URL, {
            'phone_number_id': '777', 'access_token': 'NEW-TOKEN-9999', 'app_secret': ''},
            format='json')
        self.assertEqual(res.status_code, 200, res.content)
        cfg = IntegrationSettings.load()
        self.assertEqual(cfg.phone_number_id, '777')
        self.assertEqual(cfg.wa_access_token, 'NEW-TOKEN-9999')
        self.assertNotIn('NEW-TOKEN-9999', cfg.wa_access_token_enc)
        self.assertEqual(cfg.app_secret, SECRET)  # blank = unchanged
        self.client.patch(self.URL, {'clear': ['page_token']}, format='json')
        self.assertFalse(IntegrationSettings.load().page_token)

    def test_bad_phone_number_id_and_regenerate(self):
        self.auth(self.admin)
        self.assertEqual(
            self.client.patch(self.URL, {'phone_number_id': 'abc'}, format='json').status_code, 400)
        old = IntegrationSettings.load().verify_token
        self.client.patch(self.URL, {'regenerate_verify_token': True}, format='json')
        self.assertNotEqual(IntegrationSettings.load().verify_token, old)

    def test_connection_test_calls_meta(self):
        self.auth(self.admin)
        with mock.patch('integrations.graph.graph_request',
                        return_value={'verified_name': 'Quantix', 'display_phone_number': '+91 98'}) as g:
            res = self.client.post(self.URL + 'test/', {'target': 'whatsapp'}, format='json')
        self.assertEqual(res.json()['name'], 'Quantix')
        self.assertEqual(g.call_args.args[1], '1055')
        with mock.patch('integrations.graph.graph_request',
                        side_effect=graph.GraphError('Invalid OAuth access token.')):
            res = self.client.post(self.URL + 'test/', {'target': 'whatsapp'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('Invalid OAuth', res.json()['detail'])

    def test_environment_variable_wins(self):
        with mock.patch.dict('os.environ', {'META_APP_SECRET': 'from-env'}):
            self.assertEqual(IntegrationSettings.load().app_secret, 'from-env')


class ChatAndSendTests(WebhookBase):
    def setUp(self):
        super().setUp()
        self.lead = Lead.objects.create(name='Ravi', whatsapp='+919876543210')

    def inbound(self, minutes_ago):
        WhatsAppMessage.objects.create(
            lead=self.lead, wa_message_id=f'in{minutes_ago}', phone='919876543210',
            direction='IN', text='hello', created_at=timezone.now() - timedelta(minutes=minutes_ago))

    def send(self, text='Sure!'):
        return self.client.post('/api/integrations/whatsapp/send/',
                                {'lead': self.lead.id, 'text': text}, format='json')

    def test_reply_inside_24h_is_sent_and_stored(self):
        self.inbound(30)
        self.auth(self.hr)
        reply = {'messages': [{'id': 'wamid.sent1'}]}
        with mock.patch('integrations.graph.graph_request', return_value=reply) as g:
            res = self.send()
        self.assertEqual(res.status_code, 201, res.content)
        body = g.call_args.kwargs['json_body']
        self.assertEqual((body['to'], body['text']['body']), ('919876543210', 'Sure!'))
        out = WhatsAppMessage.objects.get(direction='OUT')
        self.assertEqual((out.wa_message_id, out.sent_by_id), ('wamid.sent1', self.hr.id))

    def test_bare_ten_digit_number_gets_country_code(self):
        self.lead.whatsapp = '98765 43210'
        self.lead.save()
        self.inbound(5)
        self.auth(self.hr)
        with mock.patch('integrations.graph.graph_request',
                        return_value={'messages': [{'id': 'x1'}]}) as g:
            self.send()
        self.assertEqual(g.call_args.kwargs['json_body']['to'], '919876543210')

    def test_no_free_text_after_24h_or_without_inbound(self):
        self.auth(self.hr)
        with mock.patch('integrations.graph.graph_request') as g:
            self.assertEqual(self.send().status_code, 400)
            self.inbound(60 * 25)
            self.assertEqual(self.send().status_code, 400)
        g.assert_not_called()

    def test_validation_and_meta_failure(self):
        self.inbound(1)
        self.auth(self.hr)
        self.assertEqual(self.send('   ').status_code, 400)
        self.assertEqual(self.send('x' * 5000).status_code, 400)
        with mock.patch('integrations.graph.graph_request',
                        side_effect=graph.GraphError('nope')):
            self.assertEqual(self.send().status_code, 502)
        self.assertEqual(WhatsAppMessage.objects.filter(direction='OUT').count(), 0)

    def test_employee_cannot_use_chat(self):
        self.inbound(1)
        self.auth(self.emp)
        self.assertEqual(self.send().status_code, 403)
        self.assertEqual(self.client.get(
            f'/api/integrations/whatsapp/messages/?lead={self.lead.id}').status_code, 403)

    def test_messages_list_and_can_reply(self):
        self.inbound(10)
        self.auth(self.hr)
        res = self.client.get(f'/api/integrations/whatsapp/messages/?lead={self.lead.id}')
        d = res.json()
        self.assertTrue(d['configured'] and d['can_reply'] and d['has_number'])
        self.assertEqual([m['text'] for m in d['messages']], ['hello'])
        WhatsAppMessage.objects.all().update(created_at=timezone.now() - timedelta(days=2))
        self.assertFalse(self.client.get(
            f'/api/integrations/whatsapp/messages/?lead={self.lead.id}').json()['can_reply'])

    def test_not_connected(self):
        IntegrationSettings.objects.update(wa_access_token_enc='')
        self.auth(self.hr)
        self.assertEqual(self.send().status_code, 400)


# ------------------------------------------------- Conversions API for CRM
class ConversionsAPITests(WebhookBase):
    def setUp(self):
        super().setUp()
        self.cfg.capi_enabled = True
        self.cfg.capi_dataset_id = '1480273590062120'
        self.cfg.set_secret('capi_token', 'capi-token-abcd')
        self.cfg.save()
        self.lead = Lead.objects.create(
            name='Anita', email='  Anita@Acme.com ', phone='9123456780',
            source='META_ADS', status='NEW')
        ExternalLead.objects.create(
            provider='META_LEAD_ADS', external_id='1234567890123456', lead=self.lead)

    def graph_calls(self, mocked):
        return [c for c in mocked.call_args_list if c.args[0] == 'POST']

    def test_status_change_sends_a_crm_event_with_the_right_shape(self):
        self.auth(self.hr)
        with mock.patch('integrations.graph.graph_request', return_value={'events_received': 1}) as g:
            with self.captureOnCommitCallbacks(execute=True):
                res = self.client.patch(
                    f'/api/leads/{self.lead.id}/', {'status': 'CONTACTED'}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        (call,) = self.graph_calls(g)
        self.assertEqual(call.args[1], '1480273590062120/events')
        self.assertEqual(call.kwargs['token'], 'capi-token-abcd')
        body = call.kwargs['json_body']
        ev = body['data'][0]
        self.assertEqual(ev['event_name'], 'Contacted')
        self.assertEqual(ev['action_source'], 'system_generated')
        self.assertEqual(ev['custom_data'], {'lead_event_source': 'OfficeTracker', 'event_source': 'crm'})
        self.assertEqual(ev['user_data']['lead_id'], 1234567890123456)
        self.assertEqual(ev['user_data']['em'], [hashlib.sha256(b'anita@acme.com').hexdigest()])
        self.assertEqual(ev['user_data']['ph'], [hashlib.sha256(b'919123456780').hexdigest()])
        self.assertIsInstance(ev['event_time'], int)
        self.assertNotIn('test_event_code', body)
        row = CapiEvent.objects.get()
        self.assertEqual((row.status, row.attempts), ('SENT', 1))

    def test_switched_off_or_not_meta_or_unchanged_sends_nothing(self):
        self.auth(self.hr)
        with mock.patch('integrations.graph.graph_request') as g:
            with self.captureOnCommitCallbacks(execute=True):
                # same status again
                Lead.objects.filter(pk=self.lead.pk).update(status='CONTACTED')
                lead = Lead.objects.get(pk=self.lead.pk)
                lead.save()
                # a lead that did not come from a Meta form
                other = Lead.objects.create(name='Web', status='NEW')
                other.status = 'WON'
                other.save()
                # back to NEW is never reported
                lead.status = 'NEW'
                lead.save()
                # switched off
                self.cfg.capi_enabled = False
                self.cfg.save()
                lead.status = 'LOST'
                lead.save()
        g.assert_not_called()
        self.assertEqual(CapiEvent.objects.count(), 0)

    def test_test_mode_code_is_sent(self):
        self.cfg.capi_test_event_code = 'TEST123'
        self.cfg.save()
        with mock.patch('integrations.graph.graph_request', return_value={}) as g:
            with self.captureOnCommitCallbacks(execute=True):
                self.lead.status = 'WON'
                self.lead.save()
        self.assertEqual(self.graph_calls(g)[0].kwargs['json_body']['test_event_code'], 'TEST123')
        self.assertEqual(CapiEvent.objects.get().event_name, 'Won')

    def test_failed_send_is_kept_and_retried(self):
        err = graph.GraphError('temporary', status=503, retryable=True)
        with mock.patch('integrations.graph.graph_request', side_effect=err):
            with self.captureOnCommitCallbacks(execute=True):
                self.lead.status = 'CONTACTED'
                self.lead.save()
        ev = CapiEvent.objects.get()
        self.assertEqual((ev.status, ev.attempts), ('FAILED', 1))
        self.assertIn('temporary', ev.last_error)
        self.auth(self.admin)
        with mock.patch('integrations.graph.graph_request', return_value={}):
            res = self.client.post('/api/integrations/capi/send/', {}, format='json')
        self.assertEqual(res.json()['sent'], 1)
        ev.refresh_from_db()
        self.assertEqual(ev.status, 'SENT')

    def test_permanent_error_stops_auto_retry_until_manual_retry(self):
        err = graph.GraphError('invalid lead_id', status=400, retryable=False)
        with mock.patch('integrations.graph.graph_request', side_effect=err):
            with self.captureOnCommitCallbacks(execute=True):
                self.lead.status = 'CONTACTED'
                self.lead.save()
            ev = CapiEvent.objects.get()
            self.assertEqual(ev.attempts, CapiEvent.MAX_ATTEMPTS)
            self.auth(self.admin)
            self.client.post('/api/integrations/capi/send/', {}, format='json')
            ev.refresh_from_db()
            self.assertEqual(ev.attempts, CapiEvent.MAX_ATTEMPTS)  # not retried automatically
        with mock.patch('integrations.graph.graph_request', return_value={}):
            res = self.client.post(
                '/api/integrations/capi/send/', {'retry_failed': True}, format='json')
        self.assertEqual(res.json()['sent'], 1)

    def test_events_older_than_7_days_are_skipped(self):
        CapiEvent.objects.create(
            lead=self.lead, meta_lead_id='1234567890123456', event_id='old1',
            event_name='Contacted', event_time=timezone.now() - timedelta(days=8))
        with mock.patch('integrations.graph.graph_request') as g:
            out = capi_send()
        g.assert_not_called()
        self.assertEqual(out['skipped'], 1)
        self.assertEqual(CapiEvent.objects.get().status, 'SKIPPED')

    def test_a_new_lead_ads_form_sends_the_first_Lead_event(self):
        def fake(method, path, **kw):
            if method == 'GET':
                return {'field_data': [
                    {'name': 'full_name', 'values': ['Ravi']},
                    {'name': 'phone_number', 'values': ['+919000011111']}]}
            return {'events_received': 1}
        payload = {'object': 'page', 'entry': [{'id': 'p', 'changes': [{
            'field': 'leadgen', 'value': {'leadgen_id': '999000111222333', 'form_id': 'f'}}]}]}
        with mock.patch('integrations.graph.graph_request', side_effect=fake) as g:
            self.post(payload, ADS_WEBHOOK)
        posts = self.graph_calls(g)
        self.assertEqual(len(posts), 1)
        ev = posts[0].kwargs['json_body']['data'][0]
        self.assertEqual(ev['event_name'], 'Lead')
        self.assertEqual(ev['user_data']['lead_id'], 999000111222333)

    def test_no_event_for_leads_when_capi_is_off(self):
        self.cfg.capi_enabled = False
        self.cfg.save()
        payload = {'object': 'page', 'entry': [{'id': 'p', 'changes': [{
            'field': 'leadgen', 'value': {'leadgen_id': '999000111222333', 'form_id': 'f'}}]}]}
        with mock.patch('integrations.graph.graph_request',
                        return_value={'field_data': []}) as g:
            self.post(payload, ADS_WEBHOOK)
        self.assertEqual(self.graph_calls(g), [])
        self.assertEqual(Lead.objects.filter(source='META_ADS').count(), 2)

    def test_settings_hide_the_token_and_validate(self):
        self.auth(self.admin)
        res = self.client.get('/api/integrations/settings/')
        d = res.json()
        self.assertNotIn('capi-token-abcd', json.dumps(d))
        self.assertEqual(d['capi_token_hint'], '\u2022\u2022\u2022\u2022abcd')
        self.assertTrue(d['capi_ready'])
        self.assertEqual(d['capi_dataset_id'], '1480273590062120')
        bad = self.client.patch('/api/integrations/settings/', {'capi_dataset_id': 'x1'}, format='json')
        self.assertEqual(bad.status_code, 400)
        ok = self.client.patch('/api/integrations/settings/', {
            'capi_enabled': False, 'capi_test_event_code': 'TEST9', 'capi_crm_name': ''},
            format='json')
        cfg = IntegrationSettings.load()
        self.assertEqual((cfg.capi_enabled, cfg.capi_test_event_code, cfg.capi_crm_name),
                         (False, 'TEST9', 'OfficeTracker'))
        self.assertEqual(ok.json()['capi_ready'], False)

    def test_connection_test_and_permissions(self):
        self.auth(self.admin)
        with mock.patch('integrations.graph.graph_request', return_value={'name': 'My dataset'}) as g:
            res = self.client.post('/api/integrations/settings/test/', {'target': 'capi'}, format='json')
        self.assertEqual(res.json()['name'], 'My dataset')
        self.assertEqual(g.call_args.args[1], '1480273590062120')
        for user in (self.hr, self.emp):
            self.auth(user)
            self.assertEqual(
                self.client.post('/api/integrations/capi/send/', {}, format='json').status_code, 403)


def capi_send():
    from . import capi
    return capi.send_pending()
