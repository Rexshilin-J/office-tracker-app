import logging

from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from leads.models import Lead

logger = logging.getLogger(__name__)


@receiver(pre_save, sender=Lead)
def remember_old_status(sender, instance, **kwargs):
    instance._old_status = (
        Lead.objects.filter(pk=instance.pk).values_list('status', flat=True).first()
        if instance.pk else None
    )


@receiver(post_save, sender=Lead)
def report_status_change(sender, instance, created, **kwargs):
    old = getattr(instance, '_old_status', None)
    if created or not old or old == instance.status:
        return

    def _go():
        try:
            from . import capi
            capi.on_status_change(instance)
        except Exception:  # noqa: BLE001
            logger.exception('Could not report the lead stage to Meta')

    transaction.on_commit(_go)
