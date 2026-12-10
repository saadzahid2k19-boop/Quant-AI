"""Finds problems in a bill, by comparing it with the suppliers, purchase orders and other bills.

These checks are ordinary code, not AI: they're exact, fast and explainable. The AI's job is
reading the document; once the numbers are read, code decides whether they add up.
"""
import re
from difflib import SequenceMatcher

from quant.sample import PROBLEM_NAMES

TOLERANCE = 0.05  # ringgit: rounding differences smaller than this are ignored
SEVERITY = {"DUPLICATE": "high", "BANK_CHANGED": "high", "UNKNOWN_SUPPLIER": "high",
            "PRICE_ABOVE_ORDER": "medium", "QUANTITY_ABOVE_ORDER": "medium", "MATH_ERROR": "medium",
            "POSSIBLE_DUPLICATE": "medium", "PO_NOT_FOUND": "medium", "NO_PO": "low", "EINVOICE_MISSING": "low"}
NAMES = {**PROBLEM_NAMES, "PO_NOT_FOUND": "Purchase order number not found"}


def simple_name(name):
    """'Segar Ladang Produce Sdn. Bhd.' -> 'segar ladang produce'"""
    name = re.sub(r"[^a-z0-9 ]", " ", str(name).lower())
    name = re.sub(r"\b(sdn|bhd|berhad|enterprise|trading|plt|co|company|ltd)\b", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def digits(text):
    return re.sub(r"\D", "", str(text or ""))


def find_supplier(doc, suppliers):
    """The approved supplier this bill is from (matched by tax number or a close name), or None."""
    tin = doc.get("supplier_tin", "")
    for supplier in suppliers:
        if tin and supplier["tin"] and tin == supplier["tin"]:
            return supplier
    best, score = None, 0.0
    for supplier in suppliers:
        ratio = SequenceMatcher(None, simple_name(doc.get("supplier_name", "")), simple_name(supplier["name"])).ratio()
        if ratio > score:
            best, score = supplier, ratio
    return best if score >= 0.85 else None


def match_line(description, lines):
    """The purchase order line with the closest description, or None."""
    best, score = None, 0.0
    for line in lines:
        ratio = SequenceMatcher(None, description.lower(), line["description"].lower()).ratio()
        if ratio > score:
            best, score = line, ratio
    return best if score >= 0.75 else None


def problem(code, message):
    return {"code": code, "name": NAMES[code], "severity": SEVERITY[code], "message": message}


def check(doc, suppliers, orders, earlier=(), file_hash=""):
    """All problems found in one bill. 'earlier' are bills already in the system (for duplicates)."""
    found = []
    supplier = find_supplier(doc, suppliers)
    name = doc.get("supplier_name") or "This supplier"

    # Numbers that don't add up
    items = doc.get("items", [])
    wrong_lines = [i for i in items if i["quantity"] and i["unit_price"]
                   and abs(i["quantity"] * i["unit_price"] - i["amount"]) > TOLERANCE]
    lines_total = round(sum(i["amount"] for i in items), 2)
    if wrong_lines:
        found.append(problem("MATH_ERROR", f"{wrong_lines[0]['description']}: {wrong_lines[0]['quantity']:g} × "
                             f"RM{wrong_lines[0]['unit_price']:.2f} isn't RM{wrong_lines[0]['amount']:.2f}"))
    elif items and doc.get("subtotal") and abs(lines_total - doc["subtotal"]) > TOLERANCE:
        found.append(problem("MATH_ERROR", f"Lines add up to RM{lines_total:.2f}, but the subtotal says "
                             f"RM{doc['subtotal']:.2f}"))
    elif doc.get("subtotal") and doc.get("total") and \
            abs(doc["subtotal"] + doc.get("sst_amount", 0) - doc["total"]) > TOLERANCE:
        found.append(problem("MATH_ERROR", f"Subtotal RM{doc['subtotal']:.2f} + SST RM{doc.get('sst_amount', 0):.2f} "
                             f"= RM{doc['subtotal'] + doc.get('sst_amount', 0):.2f}, but the total says "
                             f"RM{doc['total']:.2f}"))

    # Duplicates
    for other in earlier:
        same_supplier = simple_name(other.get("supplier_name", "")) == simple_name(doc.get("supplier_name", ""))
        if (file_hash and other.get("_hash") == file_hash) or (
                same_supplier and doc.get("invoice_number") and other.get("invoice_number") == doc["invoice_number"]):
            found.append(problem("DUPLICATE", f"Invoice {doc.get('invoice_number')} from {name} is already in the "
                                 f"system (bill #{other.get('_id', '?')})"))
            break
    else:
        for other in earlier:
            if (simple_name(other.get("supplier_name", "")) == simple_name(doc.get("supplier_name", ""))
                    and doc.get("total") and abs(other.get("total", 0) - doc["total"]) <= TOLERANCE
                    and other.get("invoice_date") == doc.get("invoice_date")):
                found.append(problem("POSSIBLE_DUPLICATE", f"Bill #{other.get('_id', '?')} has the same supplier, "
                                     f"total (RM{doc['total']:.2f}) and date, but a different number "
                                     f"({other.get('invoice_number')})"))
                break

    # Supplier and bank account
    if supplier is None:
        found.append(problem("UNKNOWN_SUPPLIER", f"{name} isn't on the approved supplier list"))
    elif doc.get("supplier_bank") and digits(supplier["bank"]) not in digits(doc["supplier_bank"]):
        found.append(problem("BANK_CHANGED", f"Pay-to account {doc['supplier_bank']} differs from {supplier['name']}'s "
                             f"usual account ({supplier['bank']}). Confirm by phone before paying"))

    # Purchase order
    po = doc.get("po_number", "").strip()
    order = next((o for o in orders if o["po_number"].lower() == po.lower()), None) if po else None
    if not po:
        found.append(problem("NO_PO", "No purchase order number on the bill"))
    elif order is None:
        found.append(problem("PO_NOT_FOUND", f"Purchase order {po} isn't in the system"))
    else:
        for item in items:
            line = match_line(item["description"], order["lines"])
            if line is None:
                continue
            if item["unit_price"] > line["unit_price"] + 0.01:
                found.append(problem("PRICE_ABOVE_ORDER", f"{item['description']}: RM{item['unit_price']:.2f} per unit, "
                                     f"but {po} agreed RM{line['unit_price']:.2f} "
                                     f"(+{item['unit_price'] / line['unit_price'] - 1:.0%})"))
            if item["quantity"] > line["quantity"]:
                found.append(problem("QUANTITY_ABOVE_ORDER", f"{item['description']}: billed {item['quantity']:g}, "
                                     f"but {po} ordered {line['quantity']:g}"))

    # LHDN e-Invoice details (a simplified subset of the required fields)
    missing = [label for label, ok in (("supplier TIN", doc.get("supplier_tin")), ("buyer TIN", doc.get("buyer_tin")),
                                       ("e-Invoice UUID", doc.get("einvoice_uuid")),
                                       ("validation QR code", doc.get("has_qr_code"))) if not ok]
    if missing and doc.get("document_type", "invoice") == "invoice":
        found.append(problem("EINVOICE_MISSING", "Missing for an LHDN e-Invoice: " + ", ".join(missing)))
    return found
