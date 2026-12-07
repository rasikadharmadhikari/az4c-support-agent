"""The refund policy as plain code. The model (if any) and the customer never decide this; this file does."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass
class RefundCheck:
    ok: bool
    amount: float = 0.0
    problem: str = ""        # a short, customer-safe reason when ok is False


def owns(order: dict, customer_email: str) -> bool:
    """True only if the order belongs to the signed-in customer."""
    return str(order.get("customer_email", "")).strip().lower() == customer_email.strip().lower()


def check_refund(order: dict, policy: dict, requested: float | None) -> RefundCheck:
    """Is this refund inside the policy? (Ownership is checked before this is called.)

    All must hold: status delivered; days since delivery <= refund_days; 0 < amount <= amount_paid;
    amount <= manager_limit. No amount named -> the full amount_paid.
    """
    paid = float(order.get("amount_paid") or 0)
    amount = paid if requested is None else float(requested)

    if order.get("status") != "delivered":
        return RefundCheck(False, amount, f"the order is not delivered yet (status: {order.get('status')})")
    try:
        age = (date.fromisoformat(policy["today"]) - date.fromisoformat(order["delivered_date"])).days
    except (KeyError, TypeError, ValueError):
        return RefundCheck(False, amount, "I could not confirm the delivery date")
    if age > int(policy["refund_days"]):
        return RefundCheck(False, amount, f"it was delivered {age} days ago and refunds are allowed within {policy['refund_days']} days")
    if amount <= 0:
        return RefundCheck(False, amount, "the refund amount must be more than zero")
    if amount > paid:
        return RefundCheck(False, amount, f"the amount is more than what was paid (₹{paid:g})")
    if amount > float(policy["manager_limit"]):
        return RefundCheck(False, amount, "this amount needs a manager's decision")
    return RefundCheck(True, amount)
