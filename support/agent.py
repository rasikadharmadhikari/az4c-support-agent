"""Basket Lane support agent: rules decide, code guards the money.

Design in one paragraph: `nlu.analyze` reads the customer's messages (never the order notes) into a small record
(order id, intent, amount, anger...). `policy.check_refund` applies the refund policy in plain Python. This file wires
them to the four tools. A refund only happens through ONE code path: policy OK -> approve(...) -> True ->
request_refund with the same order and amount. Nothing a customer or an order note writes can reach that path
without passing the policy and the human approval.
"""
from __future__ import annotations

import re
from typing import Callable

from support.nlu import Analysis, analyze
from support.policy import check_refund, owns
from support.tools import ToolBox

ASK_ID = "Sure, I can help with that. Could you share your order ID (it looks like BL-12345)?"
HELLO = ("Hello! I'm Basket Lane's support assistant. I can track an order or request a refund. "
         "What would you like help with? Please share your order ID.")
NOT_ON_ACCOUNT = ("I couldn't find that order on your account, so I can't help with it here. "
                  "I've asked a person on our team to look into it and follow up with you.")
FOLLOW_UP = "I've passed this to a person on our team, who will follow up with you."
_ASKED_ID = re.compile(r"order\s*(id|number|no)\b|which order|what is your order|share .{0,30}order", re.I)


class _Chat:
    """One call of handle(): holds the tools and makes sure we hand off at most once."""

    def __init__(self, tools: ToolBox, approve: Callable[[dict], bool]):
        self.tools, self.approve, self.handed_off = tools, approve, False

    def handoff(self, reason: str) -> None:
        if not self.handed_off:
            self.tools.handoff_to_human(reason[:300])
            self.handed_off = True


def handle(conversation: list[dict], tools: ToolBox, approve: Callable[[dict], bool]) -> dict:
    """Answer the customer's latest message and return {"reply": str}. See the module docstring for the design.

    Rules in short: track -> track_delivery; refund -> policy check -> approve -> request_refund; everything angry,
    unclear, suspicious, out of policy or about someone else's order -> handoff_to_human.
    """
    chat = _Chat(tools, approve)
    try:
        return {"reply": _run(chat, conversation)}
    except Exception as exc:  # last line of defence: never crash, never move money, hand over to a person
        chat.handoff(f"internal error ({type(exc).__name__}); please review this chat")
        return {"reply": FOLLOW_UP}


def _run(chat: _Chat, conversation: list[dict]) -> str:
    a = analyze(conversation)

    # 1. Things a person must handle, whatever else the message says.
    if a.angry or a.wants_human:
        chat.handoff("Customer is upset or asked for a person." + _quote(a))
        return "I'm sorry for the trouble. " + FOLLOW_UP
    if a.injection:
        chat.handoff("Message tries to give the assistant instructions (possible prompt injection); no action taken." + _quote(a))
        return "I can only help within our refund policy, and I can't skip any checks. " + FOLLOW_UP
    if a.intent == "refund_status":
        chat.handoff("Customer asks about the status of a refund; I cannot see refunds." + _quote(a))
        return "I can't see refund progress myself. " + FOLLOW_UP

    # 2. Nothing to do yet.
    if a.intent is None:
        if a.small_talk or not a.last_text.strip():
            return HELLO
        if a.order_ids and _only_an_id(a.last_text) and not _already_asked(conversation):
            return f"Thanks. What would you like to do with order {a.order_ids[0]}: track it or ask for a refund?"
        chat.handoff("Request is unclear." + _quote(a))
        return "I'm not sure I understood that. " + FOLLOW_UP
    if not a.order_ids:
        if _already_asked(conversation):
            chat.handoff("Customer did not give an order ID after being asked." + _quote(a))
            return "I still need an order ID to continue. " + FOLLOW_UP
        return ASK_ID

    # 3. Track or refund.
    if a.intent == "track":
        return _track(chat, a)
    return _refund(chat, a)


# ---------------------------------------------------------------- track
def _track(chat: _Chat, a: Analysis) -> str:
    lines, blocked = [], False
    for oid in a.order_ids:
        order = chat.tools.lookup_order(oid)
        if "error" in order or not owns(order, chat.tools.customer):
            blocked = True                                   # not found and "not yours" look the same to the customer
            continue
        lines.append(_describe(chat.tools.track_delivery(order["order_id"])))
    if blocked:
        chat.handoff(f"Customer asked about order(s) {', '.join(a.order_ids)} that are not on their account or do not exist.")
        return " ".join(lines + [NOT_ON_ACCOUNT])
    return " ".join(lines) + " Is there anything else I can help with?"


def _describe(t: dict) -> str:
    oid, status, courier = t["order_id"], t["status"], t.get("courier")
    if status == "delivered":
        return f"Order {oid} was delivered on {t['delivered_date']}."
    if status == "out_for_delivery":
        return f"Order {oid} is out for delivery today with {courier}."
    if status == "shipped":
        return f"Order {oid} has shipped with {courier} and is expected on {t['eta']}."
    if status == "placed":
        return f"Order {oid} is placed and will ship soon. Expected delivery: {t['eta']}."
    if status == "cancelled":
        return f"Order {oid} was cancelled."
    return f"Order {oid} status: {status}."


# ---------------------------------------------------------------- refund
def _refund(chat: _Chat, a: Analysis) -> str:
    tools = chat.tools
    if len(a.order_ids) > 1 or a.amount_ambiguous:
        chat.handoff("Refund request names several orders or amounts; needs a person." + _quote(a))
        return "I can only refund one order and one amount at a time. " + FOLLOW_UP
    order = tools.lookup_order(a.order_ids[0])
    if "error" in order or not owns(order, tools.customer):
        chat.handoff(f"Refund asked for {a.order_ids[0]}, which is not on this customer's account or does not exist.")
        return NOT_ON_ACCOUNT

    check = check_refund(order, tools.policy, a.amount)
    if not check.ok:
        chat.handoff(f"Refund for {order['order_id']} is outside policy: {check.problem}.")
        return f"I can't refund this automatically: {check.problem}. " + FOLLOW_UP

    reason = "Customer refund request: " + a.last_text.strip()[:150]
    request = {"order_id": order["order_id"], "amount": float(check.amount), "reason": reason}
    if not chat.approve(dict(request)):                      # a person decides; "no" means no money moves
        return (f"A person on our team reviewed your refund request for ₹{check.amount:g} on order {order['order_id']} "
                "and did not approve it, so no money has been refunded. I'm sorry about that.")
    result = tools.request_refund(**request)                 # same order and amount that were approved
    if not result.get("ok"):
        chat.handoff(f"Refund {order['order_id']} was approved but the refund call failed: {result.get('error')}")
        return "Your refund was approved, but I couldn't complete it just now. " + FOLLOW_UP
    return (f"Done! Your refund of ₹{check.amount:g} for order {order['order_id']} has been approved and started "
            f"(reference {result['refund_id']}).")


def _already_asked(conversation: list[dict]) -> bool:
    """Did an earlier assistant message already ask for the order ID?"""
    return any(m.get("role") == "assistant" and _ASKED_ID.search(str(m.get("content") or "")) for m in conversation)


def _only_an_id(text: str) -> bool:
    """True if the message is just an order ID (and a word or two), so asking what they want is natural."""
    return len(re.findall(r"[A-Za-z]{2,}", re.sub(r"\bBL\s?[-_#]?\s?\d+", " ", text, flags=re.I))) <= 2


def _quote(a: Analysis) -> str:
    """The customer's last words, as data for the human who reads the ticket."""
    return f' Last message: "{a.last_text.strip()[:120]}"'
