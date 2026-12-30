from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql=(
                "CREATE INDEX events_project_groups_gin "
                "ON events_event USING gin (groups jsonb_path_ops);"
            ),
            reverse_sql="DROP INDEX IF EXISTS events_project_groups_gin;",
        ),
    ]