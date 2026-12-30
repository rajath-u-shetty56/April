from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("group_analytics", "0002_grouppropertydefinition"),
    ]

    operations = [
        migrations.AddField(
            model_name="groupprofile",
            name="property_timestamps",
            field=models.JSONField(default=dict),
        ),
    ]