from datetime import date

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from apps.accounts.models import EmployeeProfile

from .models import Lead, LeadActivity
from .services import client_model, project_model

User = get_user_model()


def make_user(username, role):
    # The role lives in EmployeeProfile (Django's User has no `role` field).
    user = User.objects.create_user(
        username=username, password='pass12345',
        email=f'{username}@example.com')
    EmployeeProfile.objects.create(user=user, employee_id=f'ID-{username}', role=role)
    return user


class ConvertLeadTests(APITestCase):
    def setUp(self):
        self.admin = make_user('admin', 'SUPER_ADMIN')
        self.hr = make_user('hr', 'HR')
        self.emp = make_user('emp', 'EMPLOYEE')
        self.manager = make_user('mgr', 'MANAGER')
        self.client.force_authenticate(self.admin)
        self.Client = client_model()
        self.Project = project_model()

    def lead(self, **kw):
        data = dict(name='Ravi', company_name='Acme Pvt', phone='+91 98765 43210',
                    email='ravi@acme.com', status=Lead.Status.WON,
                    requirements='Build a website', notes='Call after 5pm',
                    created_by=self.admin)
        data.update(kw)
        return Lead.objects.create(**data)

    def body(self, **over):
        b = {'client': {'company_name': 'Acme Pvt', 'contact_person': 'Ravi',
                        'phone': '+91 98765 43210', 'email': 'ravi@acme.com',
                        'client_type': 'COMPANY', 'industry': 'Retail',
                        'whatsapp': '9876543210', 'website': 'acme.com'},
             'options': {'create_project': False, 'transfer_notes': True}}
        b.update(over)
        return b

    def url(self, lead):
        return f'/api/leads/{lead.pk}/convert/'

    # 1
    def test_client_only(self):
        lead = self.lead()
        r = self.client.post(self.url(lead), self.body(), format='json')
        self.assertEqual(r.status_code, 200, r.data)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'CONVERTED')
        self.assertIsNotNone(lead.converted_client)
        self.assertIsNone(lead.converted_project)
        self.assertEqual(self.Project.objects.count(), 0)
        c = lead.converted_client
        self.assertEqual(c.website, 'https://acme.com')
        self.assertIn('Build a website', c.notes)
        self.assertEqual(lead.converted_by, self.admin)
        self.assertIsNone(r.data['project'])

    # 2
    def test_client_and_project(self):
        lead = self.lead()
        b = self.body(options={'create_project': True, 'transfer_notes': True},
                      project={'name': 'Acme website', 'priority': 'HIGH',
                               'budget': '50000', 'project_type': 'Web',
                               'start_date': '2026-12-01', 'deadline': '2026-12-31',
                               'project_manager': self.manager.pk,
                               'team_members': [self.emp.pk]})
        r = self.client.post(self.url(lead), b, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        lead.refresh_from_db()
        p = lead.converted_project
        self.assertEqual(p.client_id, lead.converted_client_id)
        self.assertEqual(p.project_manager, self.manager)
        self.assertEqual(list(p.team_members.all()), [self.emp])
        self.assertIn('Estimated budget', p.description)
        self.assertIn('Build a website', p.description)
        self.assertEqual(r.data['project']['id'], p.pk)

    # 3
    def test_incomplete_optional_fields(self):
        lead = self.lead(phone='', email='', company_name='')
        b = {'client': {'company_name': 'Solo Co'},
             'options': {'create_project': True},
             'project': {'name': 'P1'}}
        r = self.client.post(self.url(lead), b, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.Project.objects.get().priority, 'MEDIUM')

    # 4 + 5
    def test_duplicate_phone_and_email(self):
        self.Client.objects.create(company_name='Other', phone='09876543210')
        lead = self.lead()
        r = self.client.post(self.url(lead), self.body(), format='json')
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.data['code'], 'duplicate_found')
        self.assertEqual(r.data['duplicates'][0]['matched_on'], ['phone'])
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'WON')

        self.Client.objects.all().delete()
        self.Client.objects.create(company_name='Another', email='RAVI@acme.com')
        r = self.client.post(self.url(lead), self.body(), format='json')
        self.assertEqual(r.data['duplicates'][0]['matched_on'], ['email'])
        self.Client.objects.all().delete()
        self.Client.objects.create(company_name='acme pvt')
        r = self.client.post(self.url(lead), self.body(), format='json')
        self.assertEqual(r.data['duplicates'][0]['matched_on'], ['company_name'])

    def test_create_new_despite_duplicate(self):
        self.Client.objects.create(company_name='Acme Pvt')
        lead = self.lead()
        b = self.body(allow_duplicate=True)
        r = self.client.post(self.url(lead), b, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.Client.objects.count(), 2)

    # 6
    def test_link_existing_client(self):
        existing = self.Client.objects.create(
            company_name='Acme Pvt', notes='original notes', phone='9876543210')
        lead = self.lead()
        b = {'existing_client_id': existing.pk,
             'options': {'create_project': True},
             'project': {'name': 'Linked project'}}
        r = self.client.post(self.url(lead), b, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        lead.refresh_from_db()
        existing.refresh_from_db()
        self.assertEqual(lead.converted_client, existing)
        self.assertEqual(existing.notes, 'original notes')  # untouched
        self.assertEqual(self.Client.objects.count(), 1)
        self.assertFalse(r.data['client']['created'])
        self.assertTrue(LeadActivity.objects.filter(
            lead=lead, activity_type='LINKED_TO_CLIENT').exists())

    def test_link_missing_client(self):
        lead = self.lead()
        r = self.client.post(self.url(lead), {'existing_client_id': 9999}, format='json')
        self.assertEqual(r.status_code, 400)

    # 7
    def test_project_failure_rolls_back(self):
        lead = self.lead()
        b = self.body(options={'create_project': True},
                      project={'name': 'x' * 10})
        from unittest import mock
        from . import services
        real_create = services._create

        def flaky(model, values, **kw):
            if model is self.Project:      # client is created for real first,
                raise ValueError('boom')   # then the project step fails
            return real_create(model, values, **kw)

        with mock.patch('leads.services._create', side_effect=flaky):
            r = self.client.post(self.url(lead), b, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['code'], 'project_failed')
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'WON')
        self.assertIsNone(lead.converted_client)
        self.assertEqual(self.Client.objects.count(), 0)  # rolled back
        self.assertEqual(self.Project.objects.count(), 0)

    def test_invalid_project_dates(self):
        lead = self.lead()
        b = self.body(options={'create_project': True},
                      project={'name': 'P', 'start_date': '2026-12-10', 'deadline': '2026-12-01'})
        r = self.client.post(self.url(lead), b, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.Client.objects.count(), 0)

    def test_project_manager_must_be_manager(self):
        lead = self.lead()
        b = self.body(options={'create_project': True},
                      project={'name': 'P', 'project_manager': self.emp.pk})
        r = self.client.post(self.url(lead), b, format='json')
        self.assertEqual(r.status_code, 400)

    # 8
    def test_repeated_conversion_blocked(self):
        lead = self.lead()
        self.assertEqual(self.client.post(self.url(lead), self.body(), format='json').status_code, 200)
        r = self.client.post(self.url(lead), self.body(allow_duplicate=True), format='json')
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.data['code'], 'already_converted')
        self.assertEqual(self.Client.objects.count(), 1)

    def test_only_won_leads(self):
        lead = self.lead(status='NEW')
        r = self.client.post(self.url(lead), self.body(), format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['code'], 'not_won')

    # 9
    def test_unauthorized(self):
        lead = self.lead()
        for u in (self.emp, self.hr, self.manager):
            self.client.force_authenticate(u)
            self.assertEqual(self.client.post(self.url(lead), self.body(), format='json').status_code, 403)
        self.client.force_authenticate(None)
        self.assertIn(self.client.post(self.url(lead), self.body(), format='json').status_code, (401, 403))
        self.assertEqual(self.Client.objects.count(), 0)

    def test_employee_cannot_see_leads(self):
        self.client.force_authenticate(self.emp)
        self.assertEqual(self.client.get('/api/leads/').status_code, 403)

    # 10
    def test_history_preserved(self):
        r = self.client.post('/api/leads/', {'name': 'Lead A', 'phone': '1234567890',
                                             'assigned_to': self.manager.pk}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        lead = Lead.objects.get(pk=r.data['id'])
        self.client.patch(f'/api/leads/{lead.pk}/', {'status': 'WON'}, format='json')
        self.client.post(f'/api/leads/{lead.pk}/activities/',
                         {'activity_type': 'FOLLOW_UP', 'message': 'Called client'}, format='json')
        self.client.post(self.url(lead), {'client': {'company_name': 'Lead A Co'},
                                          'options': {'create_project': True},
                                          'project': {'name': 'LA'}}, format='json')
        d = self.client.get(f'/api/leads/{lead.pk}/').data
        types = [a['activity_type'] for a in d['activities']]
        self.assertEqual(types, ['CREATED', 'ASSIGNED', 'STATUS_CHANGED', 'FOLLOW_UP',
                                 'STATUS_CHANGED', 'CONVERTED_TO_CLIENT', 'PROJECT_CREATED'])
        self.assertEqual(d['status'], 'CONVERTED')
        # converted lead cannot be deleted or reopened
        self.assertEqual(self.client.delete(f'/api/leads/{lead.pk}/').status_code, 400)
        self.assertEqual(self.client.patch(f'/api/leads/{lead.pk}/', {'status': 'NEW'}, format='json').status_code, 400)
        self.assertTrue(Lead.objects.filter(pk=lead.pk).exists())

    def test_cannot_set_converted_via_patch(self):
        lead = self.lead(status='NEW')
        r = self.client.patch(f'/api/leads/{lead.pk}/', {'status': 'CONVERTED'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_client_filter(self):
        lead = self.lead()
        self.client.post(self.url(lead), self.body(), format='json')
        lead.refresh_from_db()
        r = self.client.get('/api/leads/', {'client': lead.converted_client_id})
        self.assertEqual(len(r.data), 1)


class LeadsTokenAuthTests(APITestCase):
    """The mobile app sends `Authorization: Token ...` (force_authenticate in the
    tests above skips authentication, so it could not catch a missing auth class)."""

    def call(self, role):
        from rest_framework.authtoken.models import Token

        user = make_user(f'u_{role.lower()}', role)
        token = Token.objects.create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
        return self.client.get('/api/leads/')

    def test_roles_with_access_can_list_leads(self):
        for role in ('SUPER_ADMIN', 'HR', 'MANAGER'):
            self.assertEqual(self.call(role).status_code, 200, role)

    def test_employee_is_refused(self):
        self.assertEqual(self.call('EMPLOYEE').status_code, 403)

    def test_no_token_is_refused(self):
        self.client.credentials()
        self.assertIn(self.client.get('/api/leads/').status_code, (401, 403))
