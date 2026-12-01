from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers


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
        if not isinstance(value, dict) or len(value) > 10:
            raise serializers.ValidationError("Must be an object with at most 10 filters.")
        if any(
            not isinstance(key, str)
            or not key.strip()
            or not isinstance(item, str)
            or not item.strip()
            for key, item in value.items()
        ):
            raise serializers.ValidationError("Filter names and values must be nonblank strings.")
        return value
