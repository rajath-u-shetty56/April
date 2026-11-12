from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("semantics", "0002_dashboarddefinition_reportdefinition"),
    ]

    operations = [
        migrations.AlterField(
            model_name="reportdefinition",
            name="report_type",
            field=models.CharField(
                choices=[
                    ("kpi", "KPI"),
                    ("trend", "Trend"),
                    ("ranking", "Ranking"),
                    ("feature_adoption", "Feature adoption"),
                    ("funnel", "Funnel"),
                    ("retention", "Retention"),
                    ("engagement", "Engagement"),
                    ("period_comparison", "Period comparison"),
                ],
                max_length=32,
            ),
        ),
    ]
