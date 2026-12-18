from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("tasks", "0003_seed_task_options"),
    ]

    operations = [
        migrations.AddField(
            model_name="task",
            name="show_to_client",
            field=models.BooleanField(default=False),
        ),
    ]
