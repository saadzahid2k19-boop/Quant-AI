"""Drafts the email to send a supplier about a bill's problems.

Same split as the rest of Quant: CODE gathers the facts (which problems, the price agreed on the purchase
order vs the price billed, the bank account on file), and Gemini only turns those facts into a short,
polite email. Afterwards, code checks that every number in the draft appears in the facts, so a made-up
amount gets flagged before the owner sends anything.
"""
import json

from quant.checks import find_supplier, match_line
from quant.config import settings
from quant.gemini import generate, text_of

SCHEMA = {"type": "object", "properties": {"subject": {"type": "string"}, "body": {"type": "string"}},
          "required": ["subject", "body"]}

PROMPT = """Write a short email from {business} to its supplier about problems found on one of the supplier's
invoices. Use ONLY the facts below. Rules:
- Never invent anything: no amounts, dates, names, phone numbers, email addresses or reference numbers that
  are not in the facts. Copy numbers exactly as given (money as RM1,234.50).
- One email covering every problem, in plain text (no Markdown), under 180 words. Lay it out like a real email:
  the greeting on its own line, then 2 or 3 short paragraphs separated by blank lines, then the sign-off lines. Polite but clear about
  what you need: e.g. a corrected invoice or credit note, a purchase order number, a validated e-Invoice.
- Start with "Dear {supplier} team," or "Dear Sir/Madam," if the supplier is unknown. End with
  "Best regards," then "Accounts Team" then "{business}". No placeholders like [Name].
- Changed bank account: say you'll keep using the account already on file, and ask them to confirm any change
  on official company letterhead; say you will also call them on the number you already have. Never ask them
  to just reply with new bank details.
- Don't mention our internal bill numbers (like "bill #25"): the supplier knows invoices by their invoice number.
- Duplicate invoice: say it has already been received and will only be paid once.
- Unknown supplier: say you can't find them on your supplier list and ask for their company registration number,
  tax ID (TIN) and which order this invoice relates to.

Facts:
{facts}"""


def facts_for(bill, suppliers, orders, all_bills=()):
    """Everything the email may mention, worked out by code."""
    supplier = find_supplier(bill, suppliers)
    codes = {p["code"] for p in bill["problems"]}
    facts = {"invoice_number": bill.get("invoice_number"), "invoice_date": bill.get("invoice_date"),
             "invoice_total": f"RM{(bill.get('total') or 0):,.2f}", "po_number": bill.get("po_number") or None,
             "supplier_name": bill.get("supplier_name"), "on_our_supplier_list": supplier is not None,
             "problems": [{"problem": p["name"], "details": p["message"]} for p in bill["problems"]]}
    order = next((o for o in orders if o["po_number"].lower() == (bill.get("po_number") or "").strip().lower()), None)
    if order and codes & {"PRICE_ABOVE_ORDER", "QUANTITY_ABOVE_ORDER"}:
        lines = []
        for item in bill.get("items", []):
            line = match_line(item["description"], order["lines"])
            if line and (item["unit_price"] > line["unit_price"] + 0.005 or item["quantity"] > line["quantity"]):
                lines.append({"item": item["description"],
                              "ordered": f"{line['quantity']:g} at RM{line['unit_price']:,.2f}",
                              "billed": f"{item['quantity']:g} at RM{item['unit_price']:,.2f}",
                              "billed_amount": f"RM{item['amount']:,.2f}",
                              "should_be": f"RM{min(item['quantity'], line['quantity']) * min(item['unit_price'], line['unit_price']):,.2f}"})
        facts["lines_above_the_order"] = lines
    if "BANK_CHANGED" in codes and supplier:
        facts["bank_on_invoice"] = bill.get("supplier_bank")
        facts["bank_on_file"] = supplier.get("bank")
    if codes & {"DUPLICATE", "POSSIBLE_DUPLICATE"}:
        same = [b for b in all_bills if b["_id"] != bill["_id"] and b.get("supplier_name") == bill.get("supplier_name")
                and (b.get("invoice_number") == bill.get("invoice_number") or b.get("total") == bill.get("total"))]
        facts["earlier_invoice"] = [{"invoice_number": b.get("invoice_number"), "invoice_date": b.get("invoice_date"),
                                     "total": f"RM{(b.get('total') or 0):,.2f}"} for b in same[:2]]
    return facts


def draft(bill, suppliers, orders, all_bills=()):
    """Returns {"subject", "body", "facts", "check"}; check lists numbers in the draft not found in the facts."""
    from quant.evals import ungrounded_numbers  # the same made-up-number check the assistant tests use
    facts = facts_for(bill, suppliers, orders, all_bills)
    prompt = PROMPT.format(business=settings()["business_name"], supplier=bill.get("supplier_name") or "Supplier",
                           facts=json.dumps(facts, indent=1, ensure_ascii=False))
    reply = generate([{"role": "user", "parts": [{"text": prompt}]}], json_schema=SCHEMA, temperature=0.3)
    email = json.loads(text_of(reply))
    email["body"] = layout(email["body"], settings()["business_name"])
    known = [{"result": facts}, {"result": settings()["business_name"]}]
    email["check"] = ungrounded_numbers(email["subject"] + "\n" + email["body"], known, "")
    email["facts"] = facts
    return email


def layout(body, business):
    """Makes sure the email has proper lines, even if Gemini sent it as one block: greeting on its own line,
    a blank line between paragraphs, and the sign-off on separate lines."""
    import re
    body = body.replace("\r\n", "\n").strip()
    if "\n" not in body:  # one block of text: split it into greeting, paragraphs and sign-off
        body = re.sub(r"^(Dear [^,]{1,80},)\s*", r"\1\n\n", body)
        body = re.sub(r"\s*(Best regards,?)\s*", r"\n\n\1\n", body)
        main, _, sign = body.partition("\n\nBest regards")
        greeting, _, text = main.partition("\n\n") if main.startswith("Dear") else ("", "", main)
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text.strip())
        paragraphs, current = [], []
        for sentence in sentences:  # about 3 sentences per paragraph
            current.append(sentence)
            if len(current) == 3:
                paragraphs.append(" ".join(current))
                current = []
        if current:
            paragraphs.append(" ".join(current))
        body = "\n\n".join(filter(None, [greeting, *paragraphs])) + ("\n\nBest regards" + sign if sign else "")
    body = re.sub(r"Best regards,?\s*Accounts Team\s*", "Best regards,\nAccounts Team\n", body)
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def mailto(subject, body, to=""):
    """A link that opens the email app with the draft filled in."""
    from urllib.parse import quote
    return f"mailto:{quote(to)}?subject={quote(subject)}&body={quote(body)}"
