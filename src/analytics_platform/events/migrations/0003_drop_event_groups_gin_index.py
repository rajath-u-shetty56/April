from django.db import migrations


class Migration(migrations.Migration):
    """Drop an index that the ->> group-key lookups used by reports cannot use."""

    dependencies = [
        ("events", "0002_event_groups_gin_index"),
    ]

    operations = [
        migrations.RunSQL(
            sql="DROP INDEX IF EXISTS events_project_groups_gin;",
            reverse_sql=(
                "CREATE INDEX events_project_groups_gin "
                "ON events_event USING gin (groups jsonb_path_ops);"
            ),
        ),
    ]
