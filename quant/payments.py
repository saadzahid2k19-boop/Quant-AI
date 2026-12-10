"""The payment plan: which bills to pay, in what order, and by when. Plain code, no AI.

The rules a careful small-business owner follows:
  1. Don't pay a bill with a serious problem until someone has checked it (it goes "on hold").
     Approving it anyway takes it off hold.
  2. Pay overdue bills first, the most overdue first.
  3. Take early-payment discounts: "2/10 Net 30" means 2% off if paid within 10 days of the
     invoice date, otherwise the full amount within 30 days. Paying 20 days early to save 2%
     is worth about 36% a year, far more than money earns in the bank, so it's almost always worth it.
  4. Otherwise pay on the due date, not before: the cash stays in the business longer.
  5. If cash is short, follow that order until the money runs out, and show what has to wait.
"""
import re
from datetime import date, timedelta

from quant.checks import find_supplier

OPEN = ("to check", "approved")
HOLD_SEVERITIES = ("high", "medium")
TERMS = re.compile(r"(?:(\d+(?:\.\d+)?)\s*/\s*(\d+)\s*,?\s*)?net\s*(\d+)", re.I)


def parse_terms(text):
    """'2/10 Net 30' -> {'discount_pct': 2.0, 'discount_days': 10, 'net_days': 30}. Unknown -> None."""
    text = str(text or "")
    if re.search(r"receipt|immediate|cash", text, re.I):
        return {"discount_pct": 0.0, "discount_days": 0, "net_days": 0}
    match = TERMS.search(text)
    if not match:
        return None
    pct, days, net = match.groups()
    return {"discount_pct": float(pct or 0), "discount_days": int(days or 0), "net_days": int(net)}


def _date(text):
    try:
        return date.fromisoformat(str(text or ""))
    except ValueError:
        return None


def plan_bill(bill, suppliers, today):
    """When and how much to pay for one open bill, and why."""
    supplier = find_supplier(bill, suppliers)
    terms_text = bill.get("payment_terms") or (supplier or {}).get("terms", "")
    terms = parse_terms(terms_text)
    issued, due = _date(bill.get("invoice_date")), _date(bill.get("due_date"))
    if due is None and issued and terms:
        due = issued + timedelta(days=terms["net_days"])
    total = round(bill.get("total") or 0.0, 2)
    serious = [p for p in bill["problems"] if p["severity"] in HOLD_SEVERITIES]
    row = {"bill_id": bill["_id"], "supplier": bill.get("supplier_name") or "Unknown", "invoice": bill.get("invoice_number") or "",
           "total": total, "terms": terms_text or "unknown", "invoice_date": bill.get("invoice_date") or "",
           "due_date": due.isoformat() if due else "", "status": bill["status"],
           "days_overdue": max((today - due).days, 0) if due else 0,
           "discount": 0.0, "discount_deadline": "", "discount_missed": 0.0, "pay": total}

    if terms and terms["discount_pct"] and issued:
        deadline = issued + timedelta(days=terms["discount_days"])
        saving = round(total * terms["discount_pct"] / 100, 2)
        if today <= deadline:
            row.update(discount=saving, discount_deadline=deadline.isoformat(), pay=round(total - saving, 2))
        else:
            row["discount_missed"] = saving

    if serious and bill["status"] == "to check":
        row.update(action="On hold", pay_by="", priority=4,
                   reason="Check first: " + ", ".join(sorted({p["name"] for p in serious})))
    elif due and due < today:
        row.update(action="Pay now", pay_by=today.isoformat(), priority=0,
                   reason=f"{row['days_overdue']} day{'s' * (row['days_overdue'] != 1)} overdue")
    elif row["discount"]:
        row.update(action="Pay early", pay_by=row["discount_deadline"], priority=1,
                   reason=f"Pay by {row['discount_deadline']} to save RM{row['discount']:,.2f} ({terms_text})")
    elif due:
        row.update(action="Pay on due date", pay_by=due.isoformat(), priority=2,
                   reason="Paying on the due date keeps the cash in the business longer")
    else:
        row.update(action="Check the due date", pay_by="", priority=3, reason="No due date or payment terms read")
    return row


def week_of(pay_by, today):
    day = _date(pay_by)
    if day is None:
        return "No date"
    days = (day - today).days
    return "Today" if days <= 0 else "This week" if days <= 7 else "Next week" if days <= 14 else "Later"


def make_plan(bills, suppliers, today=None, cash=None):
    """The whole plan. cash: money available now (None = no limit)."""
    today = today or date.today()
    rows = [plan_bill(b, suppliers, today) for b in bills if b["status"] in OPEN]
    rows.sort(key=lambda r: (r["priority"], -r["days_overdue"], r["pay_by"] or "9999", -r["total"]))
    left = cash
    for row in rows:
        row["when"] = "On hold" if row["action"] == "On hold" else week_of(row["pay_by"], today)
        if row["action"] == "On hold" or left is None:
            row["fits_cash"] = None
        else:
            row["fits_cash"] = row["pay"] <= left + 0.005
            if row["fits_cash"]:
                left = round(left - row["pay"], 2)
    payable = [r for r in rows if r["action"] != "On hold"]
    missed = sum(r["discount_missed"] for r in rows)
    for bill in bills:  # discounts missed on bills already paid too late
        if bill["status"] == "paid" and bill.get("paid_on"):
            terms = parse_terms(bill.get("payment_terms"))
            issued, paid = _date(bill.get("invoice_date")), _date(bill.get("paid_on"))
            if terms and terms["discount_pct"] and issued and paid and paid > issued + timedelta(days=terms["discount_days"]):
                missed += (bill.get("total") or 0) * terms["discount_pct"] / 100
    due_now = [r for r in payable if r["when"] == "Today"]
    summary = {
        "today": today.isoformat(),
        "to_pay": round(sum(r["pay"] for r in payable), 2), "to_pay_count": len(payable),
        "pay_now": round(sum(r["pay"] for r in due_now), 2), "pay_now_count": len(due_now),
        "this_week": round(sum(r["pay"] for r in payable if r["when"] == "This week"), 2),
        "on_hold": round(sum(r["total"] for r in rows if r["action"] == "On hold"), 2),
        "on_hold_count": sum(r["action"] == "On hold" for r in rows),
        "discounts_available": round(sum(r["discount"] for r in payable), 2),
        "discounts_missed": round(missed, 2),
        "cash": cash,
    }
    if cash is not None:
        fits = [r for r in payable if r["fits_cash"]]
        summary.update(cash_covers=round(sum(r["pay"] for r in fits), 2), cash_covers_count=len(fits),
                       cash_left=round(left, 2), cash_short=round(max(summary["to_pay"] - cash, 0), 2),
                       must_wait_count=len(payable) - len(fits))
    return {"summary": summary, "rows": rows}
