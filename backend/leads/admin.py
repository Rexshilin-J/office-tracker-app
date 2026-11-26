from django.contrib import admin

from .models import Lead, LeadActivity


class LeadActivityInline(admin.TabularInline):
    model = LeadActivity
    extra = 0
    readonly_fields = ('activity_type', 'message', 'created_by', 'created_at')
    can_delete = False


@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ('name', 'company_name', 'status', 'assigned_to', 'converted_client', 'created_at')
    list_filter = ('status', 'source')
    search_fields = ('name', 'company_name', 'phone', 'email')
    inlines = [LeadActivityInline]
