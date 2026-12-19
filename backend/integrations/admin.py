from django.contrib import admin

from .models import ExternalLead, WebhookEvent, WhatsAppMessage


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'source', 'ok', 'summary')
    list_filter = ('source', 'ok')


@admin.register(WhatsAppMessage)
class WhatsAppMessageAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'lead', 'direction', 'status')
    list_filter = ('direction', 'status')


admin.site.register(ExternalLead)
