"""Deterministic low-cadence enterprise B2B fixture for Tier 4 validation.

See docs/research/stress-test-low-cadence-b2b.md.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

PRODUCT = "enterprise_console"
DATASET_NAMESPACE = uuid.UUID("a8f3c2e1-4b5d-6e7f-8091-a2b3c4d5e6f7")
ANCHOR = datetime(2025, 1, 1, tzinfo=UTC)
PERIOD_START = datetime(2025, 1, 1, tzinfo=UTC)
PERIOD_END = datetime(2025, 5, 1, tzinfo=UTC)


@dataclass(frozen=True)
class AccountScenario:
    key: str
    status: str
    plan: str
    contract_at: datetime
    logins: tuple[datetime, ...]
    exports: tuple[datetime, ...] = ()


def _event_uuid(*parts: object) -> str:
    return str(uuid.uuid5(DATASET_NAMESPACE, "|".join(str(part) for part in parts)))


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _at(month: int, day: int, hour: int = 12) -> datetime:
    return datetime(2025, month, day, hour, 0, tzinfo=UTC)


SCENARIOS: tuple[AccountScenario, ...] = (
    AccountScenario(
        key="acme",
        status="active",
        plan="enterprise",
        contract_at=_at(1, 5),
        logins=(_at(1, 20), _at(2, 10), _at(3, 5)),
        exports=(_at(2, 15),),
    ),
    AccountScenario(
        key="bravo",
        status="active",
        plan="pro",
        contract_at=_at(2, 1),
        logins=(_at(2, 28),),
        exports=(_at(2, 20),),
    ),
    AccountScenario(
        key="charlie",
        status="active",
        plan="pro",
        contract_at=_at(1, 10),
        logins=(_at(1, 12), _at(3, 20)),
        exports=(),
    ),
    AccountScenario(
        key="hotel",
        status="inactive",
        plan="trial",
        contract_at=_at(1, 8),
        logins=(_at(1, 18),),
        exports=(),
    ),
)


def _actor(account: str) -> str:
    return f"user:{account}:primary"


def build_events() -> tuple[dict, ...]:
    events: list[dict] = []
    for scenario in SCENARIOS:
        actor = _actor(scenario.key)
        events.append(
            {
                "uuid": _event_uuid("profile", scenario.key),
                "event": "$groupidentify",
                "distinct_id": actor,
                "timestamp": _iso(scenario.contract_at),
                "groups": {},
                "properties": {
                    "$group_type": "account",
                    "$group_key": scenario.key,
                    "$group_set": {
                        "account_name": scenario.key.title(),
                        "status": scenario.status,
                        "plan": scenario.plan,
                    },
                },
            }
        )
        events.append(
            {
                "uuid": _event_uuid("contract", scenario.key),
                "event": "contract_signed",
                "distinct_id": actor,
                "timestamp": _iso(scenario.contract_at),
                "groups": {"account": scenario.key},
                "properties": {"product": PRODUCT, "plan": scenario.plan},
            }
        )
        for index, when in enumerate(scenario.logins):
            events.append(
                {
                    "uuid": _event_uuid("login", scenario.key, index, when.isoformat()),
                    "event": "user_login",
                    "distinct_id": actor,
                    "timestamp": _iso(when),
                    "groups": {"account": scenario.key},
                    "properties": {"product": PRODUCT},
                }
            )
        for index, when in enumerate(scenario.exports):
            events.append(
                {
                    "uuid": _event_uuid("export", scenario.key, index, when.isoformat()),
                    "event": "bulk_export",
                    "distinct_id": actor,
                    "timestamp": _iso(when),
                    "groups": {"account": scenario.key},
                    "properties": {"product": PRODUCT, "format": "csv"},
                }
            )
    return tuple(events)