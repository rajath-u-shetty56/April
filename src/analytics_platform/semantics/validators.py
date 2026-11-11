from django.core.exceptions import ValidationError


def validate_json_object(value: object) -> None:
    if not isinstance(value, dict):
        raise ValidationError("A semantic condition must be a JSON object.")

