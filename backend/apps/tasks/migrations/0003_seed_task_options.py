from django.db import migrations

TITLES = ["Feature", "Bug", "Improvement", "Testing", "Design", "Support", "Documentation"]
SUBS = ["Frontend", "Backend", "UI / UX", "API", "Database"]


def seed(apps, schema_editor):
    TaskOption = apps.get_model("tasks", "TaskOption")
    for kind, names in (("TITLE", TITLES), ("SUB", SUBS)):
        for name in names:
            if not TaskOption.objects.filter(kind=kind, name__iexact=name).exists():
                TaskOption.objects.create(kind=kind, name=name)


class Migration(migrations.Migration):
    dependencies = [("tasks", "0002_task_sub_title_and_options")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
