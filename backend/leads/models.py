from django.conf import settings
from django.db import models

# Existing models this app links to. If your app labels differ, set
# LEADS_CLIENT_MODEL / LEADS_PROJECT_MODEL in settings.py (e.g. 'crm.Client').
CLIENT_MODEL = getattr(settings, 'LEADS_CLIENT_MODEL', 'clients.Client')
PROJECT_MODEL = getattr(settings, 'LEADS_PROJECT_MODEL', 'projects.Project')


class Lead(models.Model):
    class Status(models.TextChoices):
        NEW = 'NEW', 'New'
        CONTACTED = 'CONTACTED', 'Contacted'
        FOLLOW_UP = 'FOLLOW_UP', 'Follow-up'
        PROPOSAL_SENT = 'PROPOSAL_SENT', 'Proposal sent'
        WON = 'WON', 'Won'
        LOST = 'LOST', 'Lost'
        CONVERTED = 'CONVERTED', 'Converted'

    class Source(models.TextChoices):
        WEBSITE = 'WEBSITE', 'Website'
        REFERRAL = 'REFERRAL', 'Referral'
        SOCIAL_MEDIA = 'SOCIAL_MEDIA', 'Social media'
        COLD_CALL = 'COLD_CALL', 'Cold call'
        WALK_IN = 'WALK_IN', 'Walk-in'
        ADVERTISEMENT = 'ADVERTISEMENT', 'Advertisement'
        WHATSAPP = 'WHATSAPP', 'WhatsApp'
        META_ADS = 'META_ADS', 'Meta Ads'
        OTHER = 'OTHER', 'Other'

    class ClientType(models.TextChoices):
        INDIVIDUAL = 'INDIVIDUAL', 'Individual'
        COMPANY = 'COMPANY', 'Company'

    name = models.CharField(max_length=200)
    company_name = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    whatsapp = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    website = models.CharField(max_length=200, blank=True)
    address = models.TextField(blank=True)
    industry = models.CharField(max_length=120, blank=True)
    client_type = models.CharField(
        max_length=12, choices=ClientType.choices, default=ClientType.COMPANY)
    source = models.CharField(
        max_length=20, choices=Source.choices, default=Source.OTHER)
    interested_service = models.CharField(max_length=200, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='assigned_leads')
    estimated_budget = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True)
    requirements = models.TextField(blank=True)
    notes = models.TextField(blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Conversion result
    converted_client = models.ForeignKey(
        CLIENT_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='leads')
    converted_project = models.ForeignKey(
        PROJECT_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='source_leads')
    converted_at = models.DateTimeField(null=True, blank=True)
    converted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='converted_leads')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name} ({self.status})'

    @property
    def is_converted(self):
        return self.status == self.Status.CONVERTED or self.converted_client_id is not None


class LeadActivity(models.Model):
    class Type(models.TextChoices):
        CREATED = 'CREATED', 'Lead created'
        ASSIGNED = 'ASSIGNED', 'Lead assigned'
        FOLLOW_UP = 'FOLLOW_UP', 'Follow-up'
        NOTE = 'NOTE', 'Note'
        STATUS_CHANGED = 'STATUS_CHANGED', 'Status changed'
        UPDATED = 'UPDATED', 'Lead updated'
        CONVERTED_TO_CLIENT = 'CONVERTED_TO_CLIENT', 'Converted to client'
        LINKED_TO_CLIENT = 'LINKED_TO_CLIENT', 'Linked to existing client'
        PROJECT_CREATED = 'PROJECT_CREATED', 'Project created'

    lead = models.ForeignKey(
        Lead, on_delete=models.CASCADE, related_name='activities')
    activity_type = models.CharField(max_length=24, choices=Type.choices)
    message = models.TextField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['created_at', 'id']
        verbose_name_plural = 'lead activities'

    def __str__(self):
        return f'{self.lead_id}: {self.activity_type}'
