"""Reads an invoice or receipt (photo or PDF) into a fixed form, using Gemini's vision.

Gemini is told to answer in an exact JSON shape (structured output), and to leave a field
empty rather than guess. Code then tidies the answer: dates become YYYY-MM-DD, money becomes
numbers, and the line items are checked for sums later (in checks.py).
"""
import json
import re
from datetime import datetime

from quant.gemini import generate, image_part, text_of

# Raise this when the instructions change, so documents are read again with the new instructions
READER_VERSION = 3

ITEM = {"type": "object", "properties": {
    "description": {"type": "string"}, "quantity": {"type": "number"},
    "unit_price": {"type": "number"}, "amount": {"type": "number"}},
    "required": ["description", "quantity", "unit_price", "amount"]}

TEXT_FIELDS = ["document_type", "supplier_name", "trading_name", "supplier_tin", "supplier_registration_no", "supplier_sst_no",
               "supplier_address", "supplier_bank", "invoice_number", "invoice_date", "due_date",
               "payment_terms", "buyer_name", "buyer_tin", "po_number", "currency", "einvoice_uuid"]
NUMBER_FIELDS = ["subtotal", "sst_amount", "total"]

SCHEMA = {
    "type": "object",
    "properties": {
        **{name: {"type": "string"} for name in TEXT_FIELDS},
        **{name: {"type": "number"} for name in NUMBER_FIELDS},
        "has_qr_code": {"type": "boolean"},
        "tax_line_printed": {"type": "boolean"},
        "items": {"type": "array", "items": ITEM},
    },
    "required": [*TEXT_FIELDS, *NUMBER_FIELDS, "has_qr_code", "tax_line_printed", "items"],
}

PROMPT = """Read this document (an invoice, bill or receipt from Malaysia) and fill in every field.

Rules:
- Copy text exactly as printed. Never guess: if something isn't on the document, use "" (or 0 for numbers).
- Report every number exactly as printed, EVEN IF THE NUMBERS DON'T ADD UP. Never calculate, correct or
  fill in a value that isn't printed: catching documents whose numbers don't add up is the point.
- tax_line_printed: true only if a tax line (SST, sales tax, service tax, GST) with an amount is printed.
  If not, sst_amount must be 0.
- document_type: "invoice", "receipt", "credit note" or "other".
- supplier_name: the REGISTERED company name of the seller, if printed anywhere: usually ending in
  Sdn Bhd, Bhd, Berhad, Enterprise, Trading, PLT or Ltd, or printed next to a company number like
  (867388-U) or 201901012345. Shops often print their brand big and the company name small: use the
  company name. Only if no company name is printed, use the shop or brand name.
- trading_name: the shop or brand name shown to customers (e.g. "Tealive"), or "" if it's the same.
- supplier_address: the seller's address only, without the shop or brand name in front.
- Dates as printed (any format). Money as plain numbers without "RM" or commas.
- supplier_tin / buyer_tin: tax identification numbers (TIN), e.g. C2584563200.
- supplier_sst_no: the SST registration number. supplier_registration_no: the company number (SSM / BRN).
- supplier_bank: bank name and account number for payment, as printed.
- einvoice_uuid: the LHDN e-Invoice unique ID if printed. has_qr_code: true if there is a QR code.
- items: every line with description, quantity, unit price and line amount. For receipts without
  quantities, use quantity 1 and the line amount as the unit price.
- total: the final amount to pay (after tax and rounding)."""


def read_document(data, mime_type="image/jpeg"):
    """Returns the document as a tidy dict. Raises GeminiError if Gemini can't be reached."""
    reply = generate([{"role": "user", "parts": [image_part(data, mime_type), {"text": PROMPT}]}],
                     json_schema=SCHEMA, temperature=0)
    return tidy(json.loads(text_of(reply)))


DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d %b %Y", "%d %B %Y",
                "%d-%b-%Y", "%d %b %y", "%b %d, %Y", "%B %d, %Y", "%Y/%m/%d", "%d%b%Y", "%d-%b-%y", "%d/%b/%Y",
                "%d/%b/%y", "%Y%m%d", "%d%m%Y",
                "%m/%d/%Y", "%m/%d/%y"]  # month-first (American) last: only used when day-first is impossible


def to_date(text):
    """'26/06/2024', '26 Jun 2024', '2024-06-26' ... -> '2024-06-26' (or '' if it isn't a date)."""
    text = re.sub(r"\s+", " ", str(text or "")).strip().strip(",")
    if not text:
        return ""
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text)
    text = re.sub(r"\s+\d{1,2}[:.]\d{2}([:.]\d{2})?\s*([ap]\.?m\.?)?$", "", text, flags=re.I)  # drop a time after the date
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    match = re.search(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", text)  # a date inside other text
    if match:
        day, month, year = match.groups()
        year = int(year) + (2000 if len(year) == 2 else 0)
        try:
            return datetime(year, int(month), int(day)).strftime("%Y-%m-%d")
        except ValueError:
            return ""
    return ""


def to_money(value):
    """'RM 1,234.50' -> 1234.5"""
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    cleaned = re.sub(r"[^\d.\-]", "", str(value or ""))
    try:
        return round(float(cleaned), 2) if cleaned not in ("", ".", "-") else 0.0
    except ValueError:
        return 0.0


def tidy(raw):
    doc = {name: str(raw.get(name, "") or "").strip() for name in TEXT_FIELDS}
    doc.update({name: to_money(raw.get(name)) for name in NUMBER_FIELDS})
    doc["has_qr_code"] = bool(raw.get("has_qr_code"))
    if not raw.get("tax_line_printed", True):
        doc["sst_amount"] = 0.0  # no tax line on the page: any tax amount would be made up
    doc["invoice_date_raw"], doc["due_date_raw"] = doc["invoice_date"], doc["due_date"]
    doc["invoice_date"], doc["due_date"] = to_date(doc["invoice_date"]), to_date(doc["due_date"])
    doc["supplier_tin"] = doc["supplier_tin"].replace(" ", "").upper()
    doc["buyer_tin"] = doc["buyer_tin"].replace(" ", "").upper()
    doc["currency"] = doc["currency"] or "MYR"
    doc["items"] = [{"description": str(i.get("description", "")).strip(),
                     "quantity": to_money(i.get("quantity")) or 1.0,
                     "unit_price": to_money(i.get("unit_price")),
                     "amount": to_money(i.get("amount"))} for i in raw.get("items", []) or []]
    return doc


def is_cached(data):
    """True if this exact file was read before (so reading it again costs nothing)."""
    return _cache_path(data).exists()


def _cache_path(data):
    import hashlib
    from quant.config import DATA
    key = hashlib.sha256(data).hexdigest()[:24]
    return DATA / "readings" / (f"{key}.json" if READER_VERSION == 1 else f"{key}-v{READER_VERSION}.json")


UUID_LENGTH = 26  # an LHDN e-Invoice ID always has 26 letters and digits
UUID_PROMPT = """Find the LHDN e-Invoice UUID on this document (near the QR code, often labelled "UUID").
It has exactly 26 letters and digits. Read it one character at a time, carefully, and copy it exactly.
Answer with only the 26 characters, nothing else. If there is no UUID, answer NONE."""


def recheck_uuid(doc, data, mime_type="image/jpeg"):
    """If the e-Invoice ID read isn't 26 characters, something was misread: ask Gemini to read just that ID again."""
    uuid = doc.get("einvoice_uuid", "")
    if not uuid or len(uuid) == UUID_LENGTH or doc.get("uuid_rechecked"):
        return doc, False
    reply = generate([{"role": "user", "parts": [image_part(data, mime_type), {"text": UUID_PROMPT}]}], temperature=0)
    again = re.sub(r"[^A-Za-z0-9]", "", text_of(reply)).upper()
    doc = dict(doc, uuid_rechecked=True, einvoice_uuid_first_read=uuid)
    if len(again) == UUID_LENGTH:
        doc["einvoice_uuid"] = again
    return doc, True


def needs_gemini(data):
    """True if reading this file will call Gemini (not read before, or its e-Invoice ID needs re-reading)."""
    path = _cache_path(data)
    if not path.exists():
        return True
    doc = json.loads(path.read_text(encoding="utf-8"))
    uuid = doc.get("einvoice_uuid", "")
    return bool(uuid) and len(uuid) != UUID_LENGTH and not doc.get("uuid_rechecked")


def read_cached(data, mime_type="image/jpeg"):
    """Like read_document, but remembers each answer (by the file's fingerprint) to save free Gemini quota."""
    path = _cache_path(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(path.read_text(encoding="utf-8")) if path.exists() else read_document(data, mime_type)
    doc, changed = recheck_uuid(doc, data, mime_type)
    if changed or not path.exists():
        path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    return doc
