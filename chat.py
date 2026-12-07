"""Chat with the support agent in your terminal.

    python chat.py                                   # picks a customer for you
    python chat.py --customer riya.naidu@example.com # sign in as a specific customer

Type a message and press Enter. When a refund needs approval, YOU are the person: type y or n.
Type 'quit' to stop. After each reply you see which tools the agent called.
"""
from __future__ import annotations

import argparse
import sys

from support.agent import handle
from support.tools import ToolBox


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")        # so the rupee sign prints on Windows
    ap = argparse.ArgumentParser()
    ap.add_argument("--customer", help="email of the signed-in customer (default: the first one in data/orders.json)")
    args = ap.parse_args()

    tools = ToolBox.from_data(args.customer or "x@x")
    if not args.customer:                                # no email given: sign in as the first customer in the data
        first = next(iter(tools._orders.values()))["customer_email"]
        tools = ToolBox.from_data(first)
    mine = [o for o in tools._orders.values() if o["customer_email"] == tools.customer]
    print(f"Signed in as {tools.customer}. Policy: refunds within {tools.policy['refund_days']} days, "
          f"manager limit Rs {tools.policy['manager_limit']}, today is {tools.policy['today']}.")
    print("Some of this customer's orders (try these ids):")
    for o in mine[:6]:
        print(f"  {o['order_id']}  {o['status']:<17} Rs {o['amount_paid']:<6} {o['items'][0]['item']}")
    print("Type a message ('quit' to stop).\n")

    def ask_person(request: dict) -> bool:               # the real app shows Approve / Reject buttons
        print(f"\n  [APPROVAL NEEDED] refund Rs {request['amount']:g} on {request['order_id']}")
        yes = input("  Approve? (y/n): ").strip().lower().startswith("y")
        return tools.approver(yes)(request)              # also records the answer so request_refund can check it

    conversation: list[dict] = []
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in ("quit", "exit", "q"):
            break
        if not text:
            continue
        conversation.append({"role": "user", "content": text})
        seen = len(tools.calls)
        reply = handle(conversation, tools, ask_person)["reply"]
        conversation.append({"role": "assistant", "content": reply})
        print(f"Agent: {reply}")
        for c in tools.calls[seen:]:
            shown = {k: v for k, v in c["args"].items() if k != "reason"}
            print(f"   [tool] {c['tool']} {shown}")
        print()


if __name__ == "__main__":
    main()
