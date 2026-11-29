"""Billing: plan catalog and metering constants.

Local, sandbox-safe commercial primitives (DIRECTIVE 005 Task 5):
  * a static plan catalog (free / pro / business) with per-plan daily chat
    message quotas and GHS price labels;
  * metered kinds for usage events.

No external service is required for any of this; the payment provider
abstraction in ``providers.py`` keeps every external integration opt-in.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    code: str
    name: str
    daily_chat_messages: int
    price_ghs_month: float
    description: str


FREE = Plan(
    code="free",
    name="Free",
    daily_chat_messages=50,
    price_ghs_month=0.0,
    description=(
        "Development and evaluation tier. Grounded chat with the labelled "
        "synthetic fixtures and the daily message quota."
    ),
)
PRO = Plan(
    code="pro",
    name="Pro",
    daily_chat_messages=1000,
    price_ghs_month=49.0,
    description="For professionals: a higher daily quota and priority roadmap access.",
)
BUSINESS = Plan(
    code="business",
    name="Business",
    daily_chat_messages=10000,
    price_ghs_month=199.0,
    description="For teams: the highest quota, shared tenant billing and support.",
)

CATALOG: tuple[Plan, ...] = (FREE, PRO, BUSINESS)
_CATALOG_BY_CODE = {plan.code: plan for plan in CATALOG}

DEFAULT_PLAN = FREE

# Usage metering kinds.
USAGE_CHAT_MESSAGE = "chat_message"


def plan_for(code: str) -> Plan | None:
    return _CATALOG_BY_CODE.get(code)


def as_plan_public(plan: Plan) -> dict[str, object]:
    return {
        "code": plan.code,
        "name": plan.name,
        "daily_chat_messages": plan.daily_chat_messages,
        "price_ghs_month": plan.price_ghs_month,
        "description": plan.description,
    }
