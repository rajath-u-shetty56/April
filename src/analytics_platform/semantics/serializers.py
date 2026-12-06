from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers

from analytics_platform.semantics.reporting_contracts import (
    ReportConfigurationError,
    validate_dashboard_profile_filters,
)


class TimezoneAwareDateTimeField(serializers.DateTimeField):
    default_error_messages = {
        **serializers.DateTimeField.default_error_messages,
        "timezone": "Timestamp must include a timezone offset.",
    }

    def to_internal_value(self, value):
        parsed = parse_datetime(value) if isinstance(value, str) else value
        if parsed is not None and timezone.is_naive(parsed):
            self.fail("timezone")
        return super().to_internal_value(value)


class DashboardResultQuerySerializer(serializers.Serializer):
    product_key = serializers.SlugField(max_length=80)
    start = TimezoneAwareDateTimeField()
    end = TimezoneAwareDateTimeField()
    limit = serializers.IntegerField(min_value=1, max_value=200, default=50)
    profile_filters = serializers.JSONField(default=dict, binary=True)

    def validate_profile_filters(self, value):
        try:
            return validate_dashboard_profile_filters(value)
        except ReportConfigurationError as error:
            raise serializers.ValidationError(str(error)) from error
