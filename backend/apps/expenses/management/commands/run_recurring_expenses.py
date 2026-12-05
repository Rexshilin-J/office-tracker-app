from django.core.management.base import BaseCommand

from apps.expenses import services


class Command(BaseCommand):
    help = (
        "Create ledger entries for every due recurring expense. Safe to run as often "
        "as you like (e.g. daily from cron / a Render cron job): each scheduled date "
        "is only ever generated once."
    )

    def handle(self, *args, **options):
        created = services.run_recurring()
        self.stdout.write(self.style.SUCCESS(f"{len(created)} recurring expense(s) created."))
        for e in created:
            self.stdout.write(f"  - {e.date} {e.title} {e.amount}")
