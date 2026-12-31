from django.core.exceptions import ValidationError
from django.db import models

from analytics_platform.catalog.models import Project
from analytics_platform.common.models import UUIDTimeStampedModel
from analytics_platform.semantics.conditions import (
    ConditionConfigurationError,
    condition_paths,
    condition_predicates,
)
from analytics_platform.semantics.publish_validation import (
    validate_dashboard_references,
    validate_not_in_use,
    validate_report_references,
)
from analytics_platform.semantics.reporting_contracts import (
    ReportConfigurationError,
    reject_unknown_dashboard_fields,
    reject_unknown_report_fields,
    validate_dashboard_layout,
    validate_report_configuration,
)
from analytics_platform.semantics.validators import validate_json_object

PRODUCT_KEY_MAX_LENGTH = 80
DEFINITION_KEY_MAX_LENGTH = 120
DEFINITION_NAME_MAX_LENGTH = 160
OBJECT_TYPE_MAX_LENGTH = 80


class SemanticDefinitionStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PUBLISHED = "published", "Published"
    ARCHIVED = "archived", "Archived"


class ReportType(models.TextChoices):
    KPI = "kpi", "KPI"
    TREND = "trend", "Trend"
    RANKING = "ranking", "Ranking"
    FEATURE_ADOPTION = "feature_adoption", "Feature adoption"
    FUNNEL = "funnel", "Funnel"
    RETENTION = "retention", "Retention"
    POWER_USAGE = "power_usage", "Power usage"
    ENGAGEMENT = "engagement", "Engagement"
    PERIOD_COMPARISON = "period_comparison", "Period comparison"
    SLIPPING_AWAY = "slipping_away", "Slipping away"
    SEAT_UTILIZATION = "seat_utilization", "Seat utilization"
    ACTIVATION = "activation", "Activation"
    FEATURE_AUDIT = "feature_audit", "Feature audit"


class SemanticDefinition(UUIDTimeStampedModel):
    """Checks shared by every definition that other definitions can refer to by key."""

    class Meta:
        abstract = True

    def clean(self) -> None:
        super().clean()
        try:
            validate_not_in_use(self)
        except ReportConfigurationError as error:
            raise ValidationError(str(error)) from error


class BehaviorDefinition(SemanticDefinition):
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="behavior_definitions",
    )
    product_key = models.CharField(max_length=PRODUCT_KEY_MAX_LENGTH, blank=True, default="")
    key = models.SlugField(max_length=DEFINITION_KEY_MAX_LENGTH)
    name = models.CharField(max_length=DEFINITION_NAME_MAX_LENGTH)
    description = models.TextField(blank=True)
    status = models.CharField(
        max_length=16,
        choices=SemanticDefinitionStatus.choices,
        default=SemanticDefinitionStatus.DRAFT,
    )
    condition = models.JSONField(validators=[validate_json_object])

    class Meta:
        ordering = ("project_id", "product_key", "key")
        constraints = [
            models.UniqueConstraint(
                fields=("project", "product_key", "key"),
                name="sem_behavior_scope_key_unique",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.status == SemanticDefinitionStatus.PUBLISHED:
            _validate_published_condition(self.condition, target="event")

    def __str__(self) -> str:
        namespace = f"{self.product_key}/" if self.product_key else ""
        return f"{self.project}:{namespace}{self.key}"


class AudienceDefinition(SemanticDefinition):
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="audience_definitions",
    )
    product_key = models.CharField(max_length=PRODUCT_KEY_MAX_LENGTH, blank=True, default="")
    key = models.SlugField(max_length=DEFINITION_KEY_MAX_LENGTH)
    name = models.CharField(max_length=DEFINITION_NAME_MAX_LENGTH)
    description = models.TextField(blank=True)
    status = models.CharField(
        max_length=16,
        choices=SemanticDefinitionStatus.choices,
        default=SemanticDefinitionStatus.DRAFT,
    )
    object_type = models.CharField(max_length=OBJECT_TYPE_MAX_LENGTH)
    condition = models.JSONField(validators=[validate_json_object])

    class Meta:
        ordering = ("project_id", "product_key", "key")
        constraints = [
            models.UniqueConstraint(
                fields=("project", "product_key", "key"),
                name="sem_audience_scope_key_unique",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.status == SemanticDefinitionStatus.PUBLISHED:
            _validate_published_condition(self.condition, target="group")

    def __str__(self) -> str:
        namespace = f"{self.product_key}/" if self.product_key else ""
        return f"{self.project}:{namespace}{self.key}"


class FeatureDefinition(SemanticDefinition):
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="feature_definitions",
    )
    product_key = models.CharField(max_length=PRODUCT_KEY_MAX_LENGTH, blank=True, default="")
    key = models.SlugField(max_length=DEFINITION_KEY_MAX_LENGTH)
    name = models.CharField(max_length=DEFINITION_NAME_MAX_LENGTH)
    description = models.TextField(blank=True)
    status = models.CharField(
        max_length=16,
        choices=SemanticDefinitionStatus.choices,
        default=SemanticDefinitionStatus.DRAFT,
    )
    behavior = models.ForeignKey(
        BehaviorDefinition,
        on_delete=models.PROTECT,
        related_name="features",
    )

    class Meta:
        ordering = ("project_id", "product_key", "key")
        constraints = [
            models.UniqueConstraint(
                fields=("project", "product_key", "key"),
                name="sem_feature_scope_key_unique",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.behavior_id is None:
            return
        if self.project_id != self.behavior.project_id:
            raise ValidationError({"behavior": "Feature and behavior must belong to one project."})
        if self.behavior.product_key and self.product_key != self.behavior.product_key:
            raise ValidationError(
                {"behavior": "Feature and behavior must belong to one product scope."}
            )
        if (
            self.status == SemanticDefinitionStatus.PUBLISHED
            and self.behavior.status != SemanticDefinitionStatus.PUBLISHED
        ):
            raise ValidationError(
                {"behavior": "A published feature requires a published behavior."}
            )

    def __str__(self) -> str:
        namespace = f"{self.product_key}/" if self.product_key else ""
        return f"{self.project}:{namespace}{self.key}"


class ReportDefinition(SemanticDefinition):
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="report_definitions",
    )
    product_key = models.CharField(max_length=PRODUCT_KEY_MAX_LENGTH, blank=True, default="")
    key = models.SlugField(max_length=DEFINITION_KEY_MAX_LENGTH)
    name = models.CharField(max_length=DEFINITION_NAME_MAX_LENGTH)
    description = models.TextField(blank=True)
    status = models.CharField(
        max_length=16,
        choices=SemanticDefinitionStatus.choices,
        default=SemanticDefinitionStatus.DRAFT,
    )
    report_type = models.CharField(max_length=32, choices=ReportType.choices)
    configuration = models.JSONField(validators=[validate_json_object])

    class Meta:
        ordering = ("project_id", "product_key", "key")
        constraints = [
            models.UniqueConstraint(
                fields=("project", "product_key", "key"),
                name="sem_report_scope_key_unique",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.status == SemanticDefinitionStatus.PUBLISHED:
            try:
                validate_report_configuration(self.report_type, self.configuration)
                reject_unknown_report_fields(self.report_type, self.configuration)
                validate_report_references(
                    self.project,
                    product_key=self.product_key,
                    configuration=self.configuration,
                )
            except ReportConfigurationError as error:
                raise ValidationError({"configuration": str(error)}) from error

    def __str__(self) -> str:
        namespace = f"{self.product_key}/" if self.product_key else ""
        return f"{self.project}:{namespace}{self.key}"


class DashboardDefinition(SemanticDefinition):
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="dashboard_definitions",
    )
    product_key = models.CharField(max_length=PRODUCT_KEY_MAX_LENGTH, blank=True, default="")
    key = models.SlugField(max_length=DEFINITION_KEY_MAX_LENGTH)
    name = models.CharField(max_length=DEFINITION_NAME_MAX_LENGTH)
    description = models.TextField(blank=True)
    status = models.CharField(
        max_length=16,
        choices=SemanticDefinitionStatus.choices,
        default=SemanticDefinitionStatus.DRAFT,
    )
    layout = models.JSONField(validators=[validate_json_object])

    class Meta:
        ordering = ("project_id", "product_key", "key")
        constraints = [
            models.UniqueConstraint(
                fields=("project", "product_key", "key"),
                name="sem_dashboard_scope_key_unique",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.status == SemanticDefinitionStatus.PUBLISHED:
            try:
                validate_dashboard_layout(self.layout)
                reject_unknown_dashboard_fields(self.layout)
                validate_dashboard_references(
                    self.project,
                    product_key=self.product_key,
                    layout=self.layout,
                )
            except ReportConfigurationError as error:
                raise ValidationError({"layout": str(error)}) from error

    def __str__(self) -> str:
        namespace = f"{self.product_key}/" if self.product_key else ""
        return f"{self.project}:{namespace}{self.key}"


def _validate_published_condition(condition: object, *, target: str) -> None:
    try:
        paths = condition_paths(condition)
    except ConditionConfigurationError as error:
        raise ValidationError({"condition": str(error)}) from error
    if target == "event":
        invalid = [
            path
            for path in paths
            if path not in {"event", "distinct_id"}
            and not path.startswith(("properties.", "groups."))
        ]
    else:
        invalid = [path for path in paths if not path.startswith("group.")]
    if invalid:
        raise ValidationError(
            {"condition": f"{target} definitions cannot use path {invalid[0]!r}."}
        )
    if target == "event":
        _validate_direct_event_predicates(condition)


def _validate_direct_event_predicates(condition: dict[str, object]) -> None:
    numeric_operators = {
        "greater_than",
        "greater_than_or_equal",
        "less_than",
        "less_than_or_equal",
    }
    for predicate in condition_predicates(condition):
        path = predicate["path"]
        if path not in {"event", "distinct_id"} or predicate["operator"] == "exists":
            continue
        operator = predicate["operator"]
        if operator in numeric_operators:
            raise ValidationError(
                {"condition": f"Numeric comparison is not supported for {path}."}
            )
        values = predicate["value"] if operator == "in" else [predicate["value"]]
        if any(not isinstance(value, str) for value in values):
            raise ValidationError({"condition": f"{path} conditions require string values."})

