"""Validation shared by services that accept structured query arguments."""

from __future__ import annotations

from collections.abc import Collection, Mapping

from analytics_platform.analytics.contracts import AnalyticsInputError
from analytics_platform.group_analytics.models import GROUP_TYPE_MAX_LENGTH

LABEL_MAX_LENGTH = 64


def nonblank(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AnalyticsInputError(f"{name} must be a nonblank string")
    return value


def bounded_text(value: object, name: str, maximum: int) -> str:
    value = nonblank(value, name)
    if len(value) > maximum:
        raise AnalyticsInputError(f"{name} must be at most {maximum} characters")
    return value


def label(value: object, name: str) -> str:
    return bounded_text(value, name, LABEL_MAX_LENGTH)


def group_type_name(value: object, name: str = "group_type") -> str:
    return bounded_text(value, name, GROUP_TYPE_MAX_LENGTH)


def choice(value: object, allowed: Collection[str], name: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise AnalyticsInputError(f"unsupported {name}")
    return value


def mapping(value: object, name: str) -> dict[str, object]:
    if not isinstance(value, Mapping):
        raise AnalyticsInputError(f"{name} must be an object")
    return dict(value)


def reject_extra_keys(value: Mapping[str, object], allowed: set[str], name: str) -> None:
    if set(value) - allowed:
        raise AnalyticsInputError(f"{name} has unsupported fields")
