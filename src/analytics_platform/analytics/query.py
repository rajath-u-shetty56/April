from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from django.db.models import (
    Avg,
    Case,
    Count,
    F,
    FloatField,
    JSONField,
    Max,
    Min,
    Q,
    QuerySet,
    Sum,
    TextField,
    Value,
    When,
)
from django.db.models.expressions import BaseExpression
from django.db.models.fields.json import KeyTextTransform, KeyTransform
from django.db.models.functions import Cast, Coalesce, JSONObject, TruncDay, TruncMonth, TruncWeek

from analytics_platform.analytics.arguments import (
    choice,
    label,
    mapping,
    nonblank,
    reject_extra_keys,
)
from analytics_platform.analytics.comparisons import QuerySnapshot, compare_snapshots
from analytics_platform.analytics.contracts import (
    MAX_ANALYSIS_GROUPS,
    AnalyticsInputError,
    BoundedList,
    Scope,
    TimeRange,
    iso_utc,
    validate_limit,
)
from analytics_platform.catalog.models import Project
from analytics_platform.common.property_observations import observed_non_null_type
from analytics_platform.event_catalog.models import (
    EventDefinition,
    EventDefinitionStatus,
    EventPropertyDefinition,
    PropertyDefinitionStatus,
)
from analytics_platform.events.models import GROUP_IDENTIFY_EVENT, Event

MAX_FILTERS = 20
MAX_DIMENSIONS = 4
MAX_AGGREGATIONS = 8
MAX_COMPARISON_GROUPS = MAX_ANALYSIS_GROUPS
MAX_MATCHING_EVENT_ROWS = 100_000
MAX_FILTER_VALUES = 100
FILTER_OPERATORS = frozenset({"eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "exists"})
PROPERTY_RANGE_OPERATORS = frozenset({"gt", "gte", "lt", "lte"})
PROPERTY_FIELDS = ("event", "product", "property_name")
NUMERIC_AGGREGATIONS = {
    "sum_property": Sum,
    "avg_property": Avg,
    "min_property": Min,
    "max_property": Max,
}
VISIBLE_DEFINITION_STATUSES = (EventDefinitionStatus.VISIBLE, EventDefinitionStatus.VERIFIED)
VISIBLE_PROPERTY_STATUSES = (PropertyDefinitionStatus.VISIBLE, PropertyDefinitionStatus.VERIFIED)


@dataclass(frozen=True)
class Dimension:
    label: str
    alias: str
    expression: BaseExpression
    prerequisites: tuple[tuple[str, BaseExpression], ...] = ()
    property_reference: PropertyReference | None = None


@dataclass(frozen=True)
class Aggregation:
    label: str
    alias: str
    expression: BaseExpression
    empty_value: object
    property_reference: PropertyReference | None = None


@dataclass(frozen=True)
class PropertyPopulation:
    event: str
    product: str
    observed_non_null_types: tuple[str, ...]
    has_type_conflict: bool
    nullable: bool


@dataclass(frozen=True)
class PropertyReference:
    property_name: str
    requested_event: str | None
    requested_product: str | None
    populations: tuple[PropertyPopulation, ...]


@dataclass(frozen=True)
class CompiledQuery:
    filters: tuple[dict[str, object], ...]
    dimensions: tuple[Dimension, ...]
    aggregations: tuple[Aggregation, ...]
    property_references: tuple[PropertyReference, ...]
    definition_scopes: tuple[tuple[str, str], ...] | None
    limit: int


@dataclass(frozen=True)
class EventQueryResult:
    scope: Scope
    period: TimeRange
    rows: BoundedList[dict[str, object]]
    dimension_labels: tuple[str, ...]
    aggregation_labels: tuple[str, ...]
    comparison: dict[str, object] | None
    property_coverage: dict[str, BoundedList[dict[str, object]] | None] | None

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "scope": self.scope.to_dict(),
            "period": self.period.as_dict(),
            "dimensions": list(self.dimension_labels),
            "aggregations": list(self.aggregation_labels),
            "rows": self.rows.to_dict(),
            "identifier_semantics": "exact_distinct_id_equality",
        }
        if self.comparison is not None:
            result["comparison"] = self.comparison
        if self.property_coverage is not None:
            result["property_coverage"] = {
                name: coverage.to_dict() if coverage is not None else None
                for name, coverage in self.property_coverage.items()
            }
        return result


def query_events(
    project: Project,
    *,
    period: TimeRange,
    filters: Sequence[Mapping[str, object]] = (),
    group_by: Sequence[Mapping[str, object]] = (),
    aggregations: Sequence[Mapping[str, object]],
    limit: int = 50,
    comparison_period: TimeRange | None = None,
) -> EventQueryResult:
    """Run a bounded, catalog-validated event query using structured inputs only."""
    if comparison_period is not None and period.end - period.start != (
        comparison_period.end - comparison_period.start
    ):
        raise AnalyticsInputError("current and comparison periods must have equal duration")
    compiled = _compile_query(
        project,
        filters=filters,
        group_by=group_by,
        aggregations=aggregations,
        limit=limit,
    )
    current_snapshot = _run_snapshot(
        project, period, compiled, include_all=comparison_period is not None
    )
    comparison = None
    if comparison_period is not None:
        baseline_snapshot = _run_snapshot(project, comparison_period, compiled, include_all=True)
        comparison = compare_snapshots(
            current_snapshot,
            baseline_snapshot,
            current_period=period,
            baseline_period=comparison_period,
            dimension_labels=tuple(dimension.label for dimension in compiled.dimensions),
            aggregation_labels=tuple(aggregation.label for aggregation in compiled.aggregations),
            aggregation_empty_values={
                aggregation.label: aggregation.empty_value for aggregation in compiled.aggregations
            },
            limit=compiled.limit,
        )
    property_coverage = None
    if compiled.property_references:
        property_coverage = {
            "current": _property_coverage(project, period, compiled),
            "baseline": (
                _property_coverage(project, comparison_period, compiled)
                if comparison_period is not None
                else None
            ),
        }
    return EventQueryResult(
        scope=Scope(project.pk),
        period=period,
        rows=current_snapshot.rows,
        dimension_labels=tuple(dimension.label for dimension in compiled.dimensions),
        aggregation_labels=tuple(aggregation.label for aggregation in compiled.aggregations),
        comparison=comparison,
        property_coverage=property_coverage,
    )


def _compile_query(
    project: Project,
    *,
    filters: Sequence[Mapping[str, object]],
    group_by: Sequence[Mapping[str, object]],
    aggregations: Sequence[Mapping[str, object]],
    limit: int,
) -> CompiledQuery:
    filters = _bounded_sequence(filters, "filters", MAX_FILTERS)
    group_by = _bounded_sequence(group_by, "group_by", MAX_DIMENSIONS)
    aggregations = _bounded_sequence(aggregations, "aggregations", MAX_AGGREGATIONS)
    if not aggregations:
        raise AnalyticsInputError("at least one aggregation is required")
    limit = validate_limit(limit)

    compiled_filters = [_compile_filter(project, item, i) for i, item in enumerate(filters)]
    dimensions = [_compile_dimension(project, item, i) for i, item in enumerate(group_by)]
    measures = [_compile_aggregation(project, item, i) for i, item in enumerate(aggregations)]
    labels = [item.label for item in (*dimensions, *measures)]
    if len(set(labels)) != len(labels):
        raise AnalyticsInputError("dimension and aggregation labels must be unique")

    # A property filter or dimension limits the query to events that define the property.
    # A property aggregation limits only itself, so it cannot change the other aggregations.
    narrowing = _unique_references(
        [item.get("property_reference") for item in compiled_filters]
        + [item.property_reference for item in dimensions]
    )
    definition_scopes = {
        (population.event, population.product)
        for reference in narrowing
        for population in reference.populations
    } or None
    selectors = [item for item in compiled_filters if item["field"] in {"event", "product"}]
    if selectors:
        selected = _visible_selector_scopes(project, selectors)
        definition_scopes = selected & definition_scopes if definition_scopes else selected
    return CompiledQuery(
        filters=tuple(compiled_filters),
        dimensions=tuple(dimensions),
        aggregations=tuple(measures),
        property_references=_unique_references(
            [*narrowing, *(item.property_reference for item in measures)]
        ),
        definition_scopes=(
            tuple(sorted(definition_scopes)) if definition_scopes is not None else None
        ),
        limit=limit,
    )


def _unique_references(references) -> tuple[PropertyReference, ...]:
    return tuple(dict.fromkeys(item for item in references if item is not None))


def _compile_filter(project, raw_filter, index) -> dict[str, object]:
    name = f"filters[{index}]"
    item = mapping(raw_filter, name)
    field = choice(
        item.get("field"),
        {"event", "product", "distinct_id", "group_key", "property"},
        "filter field",
    )
    operator = choice(item.get("operator"), FILTER_OPERATORS, "filter operator")
    allowed = {"field", "operator", "value"}
    if field == "group_key":
        allowed.add("group_type")
    if field == "property":
        allowed.update(("event", "product", "property_name"))
    reject_extra_keys(item, allowed, name)
    if operator != "exists" and "value" not in item:
        raise AnalyticsInputError(f"{name}.value is required")
    if operator == "exists" and "value" in item:
        raise AnalyticsInputError(f"{name} must omit value for exists")
    value = item.get("value")
    compiled = {"field": field, "operator": operator, "value": value}
    if field == "property":
        reference = _property_reference(project, item)
        _validate_property_operator(reference, operator, value)
        return {**compiled, "property_reference": reference}
    if field == "group_key":
        compiled["group_type"] = nonblank(item.get("group_type"), f"{name}.group_type")
    elif operator in PROPERTY_RANGE_OPERATORS:
        raise AnalyticsInputError(f"{operator} is not supported for {field} filters")
    _validate_simple_operator(operator, value, index)
    if field in {"event", "product"} and operator != "exists":
        _validate_catalog_selector(project, field, operator, value, index)
    return compiled


def _compile_dimension(project, raw_dimension, index) -> Dimension:
    name = f"group_by[{index}]"
    item = mapping(raw_dimension, name)
    kind = choice(
        item.get("kind"),
        {"event", "product", "group_key", "property", "day", "week", "month"},
        "dimension kind",
    )
    dimension_label = label(item.get("label"), f"{name}.label")
    alias = f"_aq_dimension_{index}"
    if kind == "property":
        reject_extra_keys(item, {"kind", "label", *PROPERTY_FIELDS}, name)
        reference = _property_reference(project, item)
        _require_scalar_property(reference, "property dimensions")
        text_alias = f"_aq_property_text_{index}"
        present = Q(properties__has_key=reference.property_name)
        return Dimension(
            label=dimension_label,
            alias=alias,
            prerequisites=((text_alias, KeyTextTransform(reference.property_name, "properties")),),
            expression=Case(
                When(
                    condition=present & Q(**{f"{text_alias}__isnull": True}),
                    then=JSONObject(kind=Value("null")),
                ),
                When(
                    condition=present,
                    then=JSONObject(
                        kind=Value("value"),
                        value=KeyTransform(reference.property_name, "properties"),
                    ),
                ),
                default=JSONObject(kind=Value("missing")),
                output_field=JSONField(),
            ),
            property_reference=reference,
        )
    if kind == "group_key":
        reject_extra_keys(item, {"kind", "label", "group_type"}, name)
        group_type = nonblank(item.get("group_type"), f"{name}.group_type")
        return Dimension(dimension_label, alias, KeyTextTransform(group_type, "groups"))
    reject_extra_keys(item, {"kind", "label"}, name)
    expression = {
        "event": F("event"),
        "product": KeyTextTransform("product", "properties"),
        "day": TruncDay("timestamp", tzinfo=UTC),
        "week": TruncWeek("timestamp", tzinfo=UTC),
        "month": TruncMonth("timestamp", tzinfo=UTC),
    }[kind]
    return Dimension(dimension_label, alias, expression)


def _compile_aggregation(project, raw_aggregation, index) -> Aggregation:
    name = f"aggregations[{index}]"
    item = mapping(raw_aggregation, name)
    kind = choice(
        item.get("kind"),
        {
            "event_count",
            "distinct_id_count",
            "distinct_group_count",
            "count_property",
            *NUMERIC_AGGREGATIONS,
        },
        "aggregation kind",
    )
    aggregation_label = label(item.get("label"), f"{name}.label")
    alias = f"_aq_aggregation_{index}"
    if kind in {"event_count", "distinct_id_count"}:
        reject_extra_keys(item, {"kind", "label"}, name)
        expression = Count("id") if kind == "event_count" else Count("distinct_id", distinct=True)
        return Aggregation(aggregation_label, alias, expression, empty_value=0)
    if kind == "distinct_group_count":
        reject_extra_keys(item, {"kind", "label", "group_type"}, name)
        group_type = nonblank(item.get("group_type"), f"{name}.group_type")
        expression = Count(KeyTextTransform(group_type, "groups"), distinct=True)
        return Aggregation(aggregation_label, alias, expression, empty_value=0)

    reject_extra_keys(item, {"kind", "label", *PROPERTY_FIELDS}, name)
    reference = _property_reference(project, item)
    property_text = KeyTextTransform(reference.property_name, "properties")
    property_scope = _property_scope_query(reference)
    if kind == "count_property":
        expression = Count(property_text, filter=property_scope)
    else:
        _require_numeric_property(reference, kind)
        expression = NUMERIC_AGGREGATIONS[kind](
            Cast(property_text, FloatField()), filter=property_scope
        )
    return Aggregation(
        aggregation_label,
        alias,
        expression,
        empty_value=0 if kind in {"count_property", "sum_property"} else None,
        property_reference=reference,
    )


def _property_reference(project, item) -> PropertyReference:
    return _resolve_property(
        project,
        event=item.get("event"),
        product=item.get("product"),
        property_name=item.get("property_name"),
    )


def _run_snapshot(
    project: Project,
    period: TimeRange,
    compiled: CompiledQuery,
    *,
    include_all: bool,
) -> QuerySnapshot:
    query = _filtered_event_queryset(project, period, compiled)

    dimension_aliases = [dimension.alias for dimension in compiled.dimensions]
    for dimension in compiled.dimensions:
        for alias, expression in dimension.prerequisites:
            query = query.alias(**{alias: expression})
        query = query.annotate(**{dimension.alias: dimension.expression})
    aggregation_map = {
        aggregation.alias: aggregation.expression for aggregation in compiled.aggregations
    }
    if not compiled.dimensions:
        values = query.aggregate(**aggregation_map)
        row = _format_row({}, values, compiled)
        return QuerySnapshot(
            rows=BoundedList.from_items([row], limit=compiled.limit, total_count=1),
            all_rows=(row,),
        )

    grouped = (
        query.values(*dimension_aliases).annotate(**aggregation_map).order_by(*dimension_aliases)
    )
    total_count = grouped.count()
    if include_all and total_count > MAX_COMPARISON_GROUPS:
        raise AnalyticsInputError(
            f"query is limited to {MAX_COMPARISON_GROUPS} grouped rows; add filters"
        )
    raw_rows = (
        list(grouped[:MAX_COMPARISON_GROUPS]) if include_all else list(grouped[: compiled.limit])
    )
    all_rows = tuple(_format_row(row, row, compiled) for row in raw_rows)
    return QuerySnapshot(
        rows=BoundedList.from_items(all_rows, limit=compiled.limit, total_count=total_count),
        all_rows=all_rows,
    )


def _scoped_events(project: Project, period: TimeRange) -> QuerySet:
    return (
        Event.objects.filter(
            project=project,
            timestamp__gte=period.start,
            timestamp__lt=period.end,
        )
        .exclude(event=GROUP_IDENTIFY_EVENT)
        .alias(
            _aq_scope_product=Coalesce(
                KeyTextTransform("product", "properties"),
                Value("", output_field=TextField()),
                output_field=TextField(),
            )
        )
    )


def _filtered_event_queryset(project: Project, period: TimeRange, compiled: CompiledQuery):
    query = _scoped_events(project, period)
    if compiled.definition_scopes is not None:
        query = query.filter(_definition_scope_query(compiled.definition_scopes))
    return _apply_filters(query, compiled.filters)


def _apply_filters(query: QuerySet, conditions: Sequence[Mapping[str, object]]) -> QuerySet:
    for index, condition in enumerate(conditions):
        field = condition["field"]
        reference = condition.get("property_reference")
        if reference is not None:
            expression = KeyTransform(reference.property_name, "properties")
        elif field == "product" and condition["operator"] in {"eq", "in"}:
            # The catalog lists events without a product under an empty product key.
            expression = F("_aq_scope_product")
        elif field == "product":
            expression = KeyTextTransform("product", "properties")
        elif field == "group_key":
            expression = KeyTextTransform(condition["group_type"], "groups")
        else:
            expression = F(field)
        alias = f"_aq_filter_{index}"
        matches = _value_query(alias, condition["operator"], condition["value"])
        if reference is not None:
            present = Q(properties__has_key=reference.property_name)
            if condition["operator"] in PROPERTY_RANGE_OPERATORS:
                # JSON null sorts below every other value; only its text form is SQL NULL.
                text_alias = f"_aq_filter_text_{index}"
                query = query.alias(
                    **{text_alias: KeyTextTransform(reference.property_name, "properties")}
                )
                present &= Q(**{f"{text_alias}__isnull": False})
            matches = (
                _property_scope_query(reference)
                & present
                & (Q() if condition["operator"] == "exists" else matches)
            )
        query = query.alias(**{alias: expression}).filter(matches)
    return query


def _value_query(alias: str, operator: str, value: object) -> Q:
    present = Q(**{f"{alias}__isnull": False})
    if operator == "exists":
        return present
    if operator in {"ne", "not_in"}:
        lookup = "in" if operator == "not_in" else "exact"
        return present & ~Q(**{f"{alias}__{lookup}": value})
    lookup = "exact" if operator == "eq" else operator
    return Q(**{f"{alias}__{lookup}": value})


def query_group_buckets(
    project: Project,
    *,
    period: TimeRange,
    group_type: str,
    filters: Sequence[Mapping[str, object]],
) -> tuple[dict[str, object], ...]:
    """Return bounded, structured per-group counts for a validated activity rule."""
    compiled = _compile_query(
        project,
        filters=(*filters, {"field": "group_key", "group_type": group_type, "operator": "exists"}),
        group_by=({"kind": "group_key", "label": "group_key", "group_type": group_type},),
        aggregations=(
            {"kind": "event_count", "label": "events"},
            {"kind": "distinct_id_count", "label": "distinct_ids"},
        ),
        limit=200,
    )
    return _run_snapshot(project, period, compiled, include_all=True).all_rows


def query_matching_event_rows(
    project: Project,
    *,
    period: TimeRange,
    filters: Sequence[Mapping[str, object]],
    group_type: str | None,
    correlation_property_name: str | None = None,
    maximum_rows: int = MAX_MATCHING_EVENT_ROWS,
) -> tuple[dict[str, object], ...]:
    """Return scoped event evidence for ordered or event-time group analyses."""
    if correlation_property_name is not None:
        event_name = next(
            (item.get("value") for item in filters if item.get("field") == "event"), None
        )
        product = next(
            (item.get("value") for item in filters if item.get("field") == "product"), None
        )
        if not isinstance(event_name, str) or not isinstance(product, str):
            raise AnalyticsInputError(
                "event-property funnel correlation requires event and product selectors per step"
            )
        _resolve_property(
            project,
            event=event_name,
            product=product,
            property_name=correlation_property_name,
        )
    compiled_filters = list(filters)
    if group_type is not None:
        compiled_filters.append(
            {"field": "group_key", "group_type": group_type, "operator": "exists"}
        )
    compiled = _compile_query(
        project,
        filters=compiled_filters,
        group_by=(),
        aggregations=({"kind": "event_count", "label": "events"},),
        limit=1,
    )
    return _bounded_event_rows(_filtered_event_queryset(project, period, compiled), maximum_rows)


def query_event_queryset_rows(
    project: Project,
    *,
    events: QuerySet,
    period: TimeRange,
    group_type: str | None,
    correlation_property_name: str | None = None,
    maximum_rows: int = MAX_MATCHING_EVENT_ROWS,
) -> tuple[dict[str, object], ...]:
    """Return the same evidence for events already selected by a reviewed definition."""
    query = events.filter(
        project=project,
        timestamp__gte=period.start,
        timestamp__lt=period.end,
    )
    if group_type is not None:
        query = query.filter(groups__has_key=group_type)
    if correlation_property_name is not None:
        populations = query.order_by().values_list("event", "properties__product").distinct()
        for event_name, product in populations:
            _resolve_property(
                project,
                event=event_name,
                product=product if isinstance(product, str) else None,
                property_name=correlation_property_name,
            )
    return _bounded_event_rows(query, maximum_rows)


def _bounded_event_rows(query, maximum_rows):
    total = query.count()
    if total > maximum_rows:
        raise AnalyticsInputError(
            f"event-time analysis is limited to {maximum_rows} matching events; add filters"
        )
    return tuple(
        query.order_by("timestamp", "received_at", "uuid").values(
            "uuid", "timestamp", "received_at", "distinct_id", "groups", "event", "properties"
        )
    )


def _format_row(dimensions, aggregate_values, compiled):
    result = {
        dimension.label: _json_value(dimensions.get(dimension.alias))
        for dimension in compiled.dimensions
    }
    result.update(
        {
            aggregation.label: _json_value(aggregate_values.get(aggregation.alias))
            for aggregation in compiled.aggregations
        }
    )
    return result


def _resolve_property(project, *, event, product, property_name):
    event = nonblank(event, "property event")
    if product is not None and (not isinstance(product, str) or (product and not product.strip())):
        raise AnalyticsInputError("property product must be a string")
    property_name = nonblank(property_name, "property name")
    definitions = EventDefinition.objects.filter(
        project=project,
        status__in=VISIBLE_DEFINITION_STATUSES,
    )
    definitions = definitions.filter(name=event)
    if product is not None:
        definitions = definitions.filter(product_key=product)
    visible_properties = EventPropertyDefinition.objects.filter(
        event_definition__in=definitions,
        property_name_hash=EventPropertyDefinition.hash_property_name(property_name),
        status__in=VISIBLE_PROPERTY_STATUSES,
    ).select_related("event_definition")
    matches = [prop for prop in visible_properties if prop.property_name == property_name]
    if not matches:
        hidden = EventPropertyDefinition.objects.filter(
            event_definition__in=definitions,
            property_name_hash=EventPropertyDefinition.hash_property_name(property_name),
            status=PropertyDefinitionStatus.HIDDEN,
        ).exists()
        if hidden:
            raise AnalyticsInputError(f"event property {property_name!r} is hidden")
        raise AnalyticsInputError("event property was not discovered for that definition")
    populations = tuple(
        PropertyPopulation(
            event=prop.event_definition.name,
            product=prop.event_definition.product_key,
            observed_non_null_types=tuple(sorted(set(prop.observed_non_null_types))),
            has_type_conflict=prop.has_type_conflict,
            nullable=prop.nullable,
        )
        for prop in matches
    )
    return PropertyReference(
        property_name=property_name,
        requested_event=event,
        requested_product=product,
        populations=populations,
    )


def _validate_property_operator(reference, operator, value):
    if operator in {"in", "not_in"}:
        if not isinstance(value, (list, tuple)) or not value:
            raise AnalyticsInputError(f"{operator} property filter value must be a non-empty list")
        if len(value) > MAX_FILTER_VALUES:
            raise AnalyticsInputError(
                f"{operator} filters are limited to {MAX_FILTER_VALUES} values"
            )
    if operator in {"eq", "ne", "in", "not_in"}:
        candidates = value if operator in {"in", "not_in"} else (value,)
        observed_types = {
            property_type
            for population in reference.populations
            for property_type in population.observed_non_null_types
        }
        nullable = any(population.nullable for population in reference.populations)
        for candidate in candidates:
            candidate_type = observed_non_null_type(candidate)
            if (candidate_type is None and not nullable) or (
                candidate_type is not None and candidate_type not in observed_types
            ):
                raise AnalyticsInputError(
                    "property filter value type is incompatible with observed property types"
                )
    if operator in PROPERTY_RANGE_OPERATORS:
        observed = [set(pop.observed_non_null_types) for pop in reference.populations]
        types = set.union(*observed) if observed else set()
        conflict = any(pop.has_type_conflict for pop in reference.populations)
        if conflict or types not in ({"number"}, {"string"}):
            raise AnalyticsInputError(
                "range operators require one discovered non-null string or number type"
            )
        expected = float if types == {"number"} else str
        if expected is float:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise AnalyticsInputError("numeric property filters require a number value")
        elif not isinstance(value, str):
            raise AnalyticsInputError("string property filters require a string value")


def _require_numeric_property(reference, kind):
    if any(pop.has_type_conflict for pop in reference.populations) or any(
        set(pop.observed_non_null_types) != {"number"} for pop in reference.populations
    ):
        raise AnalyticsInputError(f"{kind} requires a property observed only as a number")


def _require_scalar_property(reference, usage):
    observed_types = {
        property_type
        for population in reference.populations
        for property_type in population.observed_non_null_types
    }
    if observed_types - {"boolean", "number", "string"}:
        raise AnalyticsInputError(f"{usage} require scalar property values")


def _property_scope_query(reference):
    return _definition_scope_query(
        (population.event, population.product) for population in reference.populations
    )


def _definition_scope_query(definitions) -> Q:
    scope = Q(pk__in=[])
    for event_name, product in definitions:
        scope |= Q(event=event_name, _aq_scope_product=product)
    return scope


def _validate_simple_operator(operator, value, index):
    if operator in {"in", "not_in"}:
        if not isinstance(value, (list, tuple)) or not value:
            raise AnalyticsInputError(f"filters[{index}].value must be a non-empty list")
        if len(value) > MAX_FILTER_VALUES:
            raise AnalyticsInputError(
                f"filters[{index}].value is limited to {MAX_FILTER_VALUES} values"
            )
    elif operator == "exists":
        return
    elif isinstance(value, (dict, list)):
        raise AnalyticsInputError(f"filters[{index}].value must be a scalar")


def _validate_catalog_selector(project, field, operator, value, index):
    values = value if operator in {"in", "not_in"} else [value]
    if not isinstance(values, (list, tuple)) or not values:
        raise AnalyticsInputError(f"filters[{index}].value must contain catalog values")
    if any(not isinstance(item, str) for item in values):
        raise AnalyticsInputError(f"filters[{index}].value must contain strings")
    definitions = EventDefinition.objects.filter(
        project=project,
        status__in=VISIBLE_DEFINITION_STATUSES,
    )
    if field == "event":
        known = set(definitions.values_list("name", flat=True))
    else:
        known = set(definitions.values_list("product_key", flat=True))
    if not set(values) <= known:
        raise AnalyticsInputError(
            f"{field} selector must match a visible or verified event catalog definition"
        )


def _visible_selector_scopes(project, conditions):
    definitions = EventDefinition.objects.filter(
        project=project,
        status__in=VISIBLE_DEFINITION_STATUSES,
    ).values_list("name", "product_key")

    def matches(value, condition):
        operator = condition["operator"]
        selected = condition.get("value")
        if operator == "exists":
            return True
        if operator == "eq":
            return value == selected
        if operator == "ne":
            return value != selected
        if operator == "in":
            return value in selected
        if operator == "not_in":
            return value not in selected
        return False

    return {
        (event, product)
        for event, product in definitions
        if all(
            matches(event if condition["field"] == "event" else product, condition)
            for condition in conditions
        )
    }


def _property_coverage(project, period, compiled):
    rows = {}
    event_filters = [item for item in compiled.filters if item["field"] != "property"]
    matched_events = _filtered_event_queryset(project, period, compiled)
    for reference in compiled.property_references:
        name = reference.property_name
        present = Q(properties__has_key=name)
        for population in reference.populations:
            key = (population.event, population.product, name)
            if key in rows:
                continue
            definition = _definition_scope_query([key[:2]])
            counts = (
                _apply_filters(_scoped_events(project, period), event_filters)
                .filter(definition)
                .alias(_aq_property_text=KeyTextTransform(name, "properties"))
                .aggregate(
                    base=Count("id"),
                    present=Count("id", filter=present),
                    # Text extraction maps JSON null to SQL NULL, so a present key without
                    # text is an explicit null rather than a missing property.
                    null=Count("id", filter=present & Q(_aq_property_text__isnull=True)),
                )
            )
            rows[key] = {
                "event": population.event,
                "product": population.product,
                "property_name": name,
                "base_event_count": counts["base"],
                "property_present_count": counts["present"],
                "explicit_null_count": counts["null"],
                "missing_property_count": counts["base"] - counts["present"],
                "matched_count": matched_events.filter(definition).count(),
            }
    return BoundedList.from_items(
        [rows[key] for key in sorted(rows)], limit=compiled.limit, total_count=len(rows)
    )


def _bounded_sequence(value, name, maximum):
    if not isinstance(value, (list, tuple)):
        raise AnalyticsInputError(f"{name} must be a list")
    if len(value) > maximum:
        raise AnalyticsInputError(f"{name} is limited to {maximum} items")
    return value


def _json_value(value: Any):
    if isinstance(value, datetime):
        return iso_utc(value)
    if isinstance(value, date):
        return value.isoformat()
    return value
