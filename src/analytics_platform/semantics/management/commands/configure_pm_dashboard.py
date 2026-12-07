import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from pydantic import ValidationError as TemplateValidationError

from analytics_platform.analytics.contracts import AnalyticsInputError
from analytics_platform.catalog.models import Project
from analytics_platform.semantics.pm_template import (
    PMTemplate,
    prepare_pm_dashboard,
    publish_pm_dashboard,
)


class Command(BaseCommand):
    help = "Preview a PM dashboard template and publish it with --apply."

    def add_arguments(self, parser):
        parser.add_argument("--project-id", required=True)
        parser.add_argument("--config", required=True, type=Path)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            project = Project.objects.get(
                pk=options["project_id"], is_active=True, workspace__is_active=True
            )
        except (Project.DoesNotExist, ValidationError) as error:
            raise CommandError("--project-id must identify an active project") from error
        try:
            config = Path(options["config"]).read_text(encoding="utf-8")
            template = PMTemplate.model_validate_json(config)
            preview = prepare_pm_dashboard(project, template)
            if options["apply"]:
                publish_pm_dashboard(project, template, preview)
        except (
            OSError,
            UnicodeError,
            ValidationError,
            TemplateValidationError,
            AnalyticsInputError,
        ) as error:
            raise CommandError(str(error)) from error
        return json.dumps(
            {"product_key": template.product_key, "published": options["apply"], **preview},
            indent=2,
        )
