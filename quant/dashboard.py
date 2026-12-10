"""The numbers behind the Home dashboard: what's due, what's overdue, and how much money the checks protected.

Plain code, no AI. "Money protected" is the amount a problem would have cost if the bill had been paid
without anyone noticing:
  - a duplicate, an unknown supplier or a changed bank account puts the WHOLE bill at risk
    (paying twice, paying a stranger, or paying a fraudster's account)
  - a price above the agreed order costs (price billed - price agreed) x quantity
  - a quantity above the order costs the extra units x price
  - a maths error costs the amount the total is too high by
"""
from datetime import date, timedelta

from quant.checks import TOLERANCE, match_line

WHOLE_BILL = ("DUPLICATE", "POSSIBLE_DUPLICATE", "UNKNOWN_SUPPLIER", "BANK_CHANGED")
OPEN = ("to check", "approved")  # bills still waiting to be paid


def money_at_risk(bill, orders):
    """How much this bill's problems could have cost, in ringgit."""
    codes = {p["code"] for p in bill.get("problems", [])}
    total = bill.get("total") or 0.0
    if codes & set(WHOLE_BILL):
        return round(total, 2)  # counted once: the whole bill can't be lost twice
    risk = 0.0
    order = next((o for o in orders if o["po_number"].lower() == (bill.get("po_number") or "").strip().lower()), None)
    if order and codes & {"PRICE_ABOVE_ORDER", "QUANTITY_ABOVE_ORDER"}:
        for item in bill.get("items", []):
            line = match_line(item["description"], order["lines"])
            if line is None:
                continue
            extra_units = max(item["quantity"] - line["quantity"], 0)
            extra_price = max(item["unit_price"] - line["unit_price"], 0)
            # extra units billed at the bill's price, plus the overcharge on the units actually ordered
            risk += extra_units * item["unit_price"] + extra_price * min(item["quantity"], line["quantity"])
    if "MATH_ERROR" in codes:
        items = bill.get("items", [])
        right_lines = sum((i["quantity"] or 0) * (i["unit_price"] or 0) if i["quantity"] and i["unit_price"]
                          else i["amount"] for i in items)
        right_total = right_lines + (bill.get("sst_amount") or 0) if items else (bill.get("subtotal") or 0) + \
            (bill.get("sst_amount") or 0)
        if total - right_total > TOLERANCE:
            risk += total - right_total
    return round(risk, 2)


def due_on(bill):
    try:
        return date.fromisoformat(bill.get("due_date") or "")
    except ValueError:
        return None


def summary(bills, orders, today=None):
    """Everything the Home screen shows, as plain numbers and lists."""
    today = today or date.today()
    open_bills = [b for b in bills if b["status"] in OPEN]
    week = [b for b in open_bills if due_on(b) and today <= due_on(b) <= today + timedelta(days=7)]
    overdue = [b for b in open_bills if due_on(b) and due_on(b) < today]
    flagged = [b for b in bills if b["problems"] and b["status"] != "paid"]
    protected = {b["_id"]: money_at_risk(b, orders) for b in flagged}
    rank = {"high": 0, "medium": 1, "low": 2}
    attention = sorted((b for b in flagged if b["status"] == "to check"),
                       key=lambda b: (min(rank[p["severity"]] for p in b["problems"]), -protected[b["_id"]]))
    return {
        "bills": len(bills),
        "to_check": sum(b["status"] == "to check" for b in bills),
        "due_week": round(sum(b.get("total") or 0 for b in week), 2), "due_week_count": len(week),
        "overdue": round(sum(b.get("total") or 0 for b in overdue), 2), "overdue_count": len(overdue),
        "open_problems": sum(len(b["problems"]) for b in flagged if b["status"] in OPEN),
        "high_problems": sum(p["severity"] == "high" for b in flagged if b["status"] in OPEN for p in b["problems"]),
        "protected": round(sum(protected.values()), 2), "protected_by_bill": protected,
        "attention": attention,
    }


def spending_by_supplier(bills):
    """Total billed per supplier (rejected bills left out), biggest first."""
    totals = {}
    for b in bills:
        if b["status"] != "rejected":
            name = b.get("supplier_name") or "Unknown"
            totals[name] = round(totals.get(name, 0) + (b.get("total") or 0), 2)
    return sorted(totals.items(), key=lambda kv: -kv[1])


BUCKETS = ["Overdue", "This week", "Next week", "In 2-4 weeks", "Later", "No due date"]


def upcoming(bills, today=None):
    """Unpaid money grouped by when it's due."""
    today = today or date.today()
    amounts = dict.fromkeys(BUCKETS, 0.0)
    for b in bills:
        if b["status"] not in OPEN:
            continue
        due = due_on(b)
        if due is None:
            bucket = "No due date"
        else:
            days = (due - today).days
            bucket = ("Overdue" if days < 0 else "This week" if days <= 7 else "Next week" if days <= 14
                      else "In 2-4 weeks" if days <= 28 else "Later")
        amounts[bucket] = round(amounts[bucket] + (b.get("total") or 0), 2)
    return [(k, v) for k, v in amounts.items()]
