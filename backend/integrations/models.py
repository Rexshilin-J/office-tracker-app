import os
import secrets

from django.conf import settings
from django.db import models

from . import crypto


def _env(name):
    return (os.getenv(name) or '').strip()


class IntegrationSettings(models.Model):
    """
    One row (pk=1): how this server talks to Meta (WhatsApp Cloud API + Lead Ads).

    Secrets are stored ENCRYPTED and are never sent back to the app. An
    environment variable with the same purpose (set on Render) wins over the
    stored value:
      WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN, WHATSAPP_VERIFY_TOKEN,
      META_APP_SECRET, META_PAGE_ACCESS_TOKEN
    """

    wa_phone_number_id = models.CharField(max_length=40, blank=True)
    verify_token = models.CharField(max_length=64, blank=True)
    wa_access_token_enc = models.TextField(blank=True)
    app_secret_enc = models.TextField(blank=True)
    page_token_enc = models.TextField(blank=True)

    # Conversions API for CRM (tell Meta how each Lead Ads lead progresses).
    capi_enabled = models.BooleanField(default=False)
    capi_dataset_id = models.CharField(max_length=40, blank=True)
    capi_token_enc = models.TextField(blank=True)
    capi_test_event_code = models.CharField(max_length=40, blank=True)
    capi_crm_name = models.CharField(max_length=60, default='OfficeTracker')

    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='+')

    class Meta:
        verbose_name_plural = 'integration settings'

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(
            pk=1, defaults={'verify_token': secrets.token_urlsafe(24)})
        if not obj.verify_token:
            obj.verify_token = secrets.token_urlsafe(24)
            obj.save(update_fields=['verify_token'])
        return obj

    # --- values the server actually uses (env first, then the stored one) ---
    @property
    def phone_number_id(self):
        return _env('WHATSAPP_PHONE_NUMBER_ID') or self.wa_phone_number_id

    @property
    def effective_verify_token(self):
        return _env('WHATSAPP_VERIFY_TOKEN') or self.verify_token

    @property
    def wa_access_token(self):
        return _env('WHATSAPP_ACCESS_TOKEN') or crypto.decrypt(self.wa_access_token_enc)

    @property
    def app_secret(self):
        return _env('META_APP_SECRET') or crypto.decrypt(self.app_secret_enc)

    @property
    def page_token(self):
        return _env('META_PAGE_ACCESS_TOKEN') or crypto.decrypt(self.page_token_enc)

    @property
    def dataset_id(self):
        return _env('META_DATASET_ID') or self.capi_dataset_id

    @property
    def capi_token(self):
        return _env('CAPI_ACCESS_TOKEN') or crypto.decrypt(self.capi_token_enc)

    @property
    def capi_ready(self):
        return bool(self.capi_enabled and self.dataset_id and self.capi_token)

    def set_secret(self, name, value):
        """name: wa_access_token | app_secret | page_token | capi_token ('' clears it)."""
        setattr(self, f'{name}_enc', crypto.encrypt(value) if value else '')

    @property
    def whatsapp_ready(self):
        return bool(self.phone_number_id and self.wa_access_token and self.app_secret)

    @property
    def meta_leads_ready(self):
        return bool(self.page_token and self.app_secret)


class WhatsAppMessage(models.Model):
    IN, OUT = 'IN', 'OUT'
    DIRECTION_CHOICES = [(IN, 'Received'), (OUT, 'Sent')]
    RECEIVED, SENT, DELIVERED, READ, FAILED = (
        'RECEIVED', 'SENT', 'DELIVERED', 'READ', 'FAILED')
    STATUS_CHOICES = [
        (RECEIVED, 'Received'), (SENT, 'Sent'), (DELIVERED, 'Delivered'),
        (READ, 'Read'), (FAILED, 'Failed'),
    ]

    lead = models.ForeignKey(
        'leads.Lead', on_delete=models.CASCADE, related_name='whatsapp_messages')
    wa_message_id = models.CharField(max_length=128, unique=True)
    phone = models.CharField(max_length=20)  # digits only, with country code
    direction = models.CharField(max_length=3, choices=DIRECTION_CHOICES)
    msg_type = models.CharField(max_length=20, default='text')
    text = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=RECEIVED)
    sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField()

    class Meta:
        ordering = ['created_at', 'id']
        indexes = [models.Index(fields=['lead', 'created_at'])]

    def __str__(self):
        return f'{self.direction} {self.phone}: {self.text[:30]}'


class ExternalLead(models.Model):
    """Remembers which Meta lead-form entry became which Lead (no duplicates on retry)."""

    provider = models.CharField(max_length=20, default='META_LEAD_ADS')
    external_id = models.CharField(max_length=64)
    lead = models.ForeignKey(
        'leads.Lead', on_delete=models.CASCADE, related_name='external_refs')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['provider', 'external_id'], name='unique_external_lead'),
        ]


class WebhookEvent(models.Model):
    """One line per webhook call, so the app can show "last event received". No payloads (they hold phone numbers)."""

    WHATSAPP, META_LEADS = 'whatsapp', 'meta_leads'
    source = models.CharField(max_length=12)
    ok = models.BooleanField(default=True)
    summary = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['source', '-created_at'])]


class CapiEvent(models.Model):
    """
    Outbox for Conversions API events: one row per lead-stage change. A failed
    send stays here and is retried (the app has a "Send pending" button).
    """

    PENDING, SENT, FAILED, SKIPPED = 'PENDING', 'SENT', 'FAILED', 'SKIPPED'
    STATUS_CHOICES = [
        (PENDING, 'Pending'), (SENT, 'Sent'), (FAILED, 'Failed'), (SKIPPED, 'Skipped'),
    ]
    MAX_ATTEMPTS = 5

    lead = models.ForeignKey(
        'leads.Lead', on_delete=models.CASCADE, related_name='capi_events')
    meta_lead_id = models.CharField(max_length=32)  # the leadgen_id Meta gave us
    event_id = models.CharField(max_length=120, unique=True)
    event_name = models.CharField(max_length=60)
    event_time = models.DateTimeField()
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default=PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=300, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']
        indexes = [models.Index(fields=['status', 'created_at'])]
