from django.contrib import admin

from analytics_platform.semantics.models import (
    AudienceDefinition,
    BehaviorDefinition,
    DashboardDefinition,
    FeatureDefinition,
    ReportDefinition,
)

READ_ONLY_FIELDS = ("id", "created_at", "updated_at")
SEARCH_FIELDS = ("key", "name", "description")


@admin.register(BehaviorDefinition)
class BehaviorDefinitionAdmin(admin.ModelAdmin):
    list_display = ("project", "product_key", "key", "name", "status")
    list_filter = ("project", "product_key", "status")
    search_fields = SEARCH_FIELDS
    readonly_fields = READ_ONLY_FIELDS


@admin.register(AudienceDefinition)
class AudienceDefinitionAdmin(admin.ModelAdmin):
    list_display = ("project", "product_key", "key", "name", "object_type", "status")
    list_filter = ("project", "product_key", "object_type", "status")
    search_fields = SEARCH_FIELDS
    readonly_fields = READ_ONLY_FIELDS


@admin.register(FeatureDefinition)
class FeatureDefinitionAdmin(admin.ModelAdmin):
    list_display = ("project", "product_key", "key", "name", "behavior", "status")
    list_filter = ("project", "product_key", "status")
    search_fields = SEARCH_FIELDS
    readonly_fields = READ_ONLY_FIELDS


@admin.register(ReportDefinition)
class ReportDefinitionAdmin(admin.ModelAdmin):
    list_display = ("project", "product_key", "key", "name", "report_type", "status")
    list_filter = ("project", "product_key", "report_type", "status")
    search_fields = SEARCH_FIELDS
    readonly_fields = READ_ONLY_FIELDS


@admin.register(DashboardDefinition)
class DashboardDefinitionAdmin(admin.ModelAdmin):
    list_display = ("project", "product_key", "key", "name", "status")
    list_filter = ("project", "product_key", "status")
    search_fields = SEARCH_FIELDS
    readonly_fields = READ_ONLY_FIELDS
