"""Shows WHERE on the invoice each field was read, so the owner can check the AI at a glance.

The reader (extract.py) is left untouched, so the accuracy results still hold. This is a separate,
optional step: when a bill is opened, Gemini is given the values already read and asked where each one is
printed, as a box on the image (Gemini gives boxes as [top, left, bottom, right] on a 0-1000 scale).
Answers are saved by the file's fingerprint, so each bill costs one Gemini call, once.
"""
import hashlib
import io
import json

from quant.config import DATA
from quant.gemini import generate, image_part, text_of

VERSION = 1
FIELDS = {  # field -> label shown in the app
    "supplier_name": "Supplier", "supplier_tin": "Supplier TIN", "supplier_bank": "Bank account",
    "invoice_number": "Invoice number", "invoice_date": "Invoice date", "due_date": "Due date",
    "po_number": "PO number", "buyer_tin": "Our TIN", "items_table": "Item lines", "subtotal": "Subtotal",
    "sst_amount": "SST", "total": "Total", "einvoice_uuid": "e-Invoice ID", "qr_code": "QR code",
}
# Which field to highlight first, by the bill's most serious problem
PROBLEM_FIELD = {"BANK_CHANGED": "supplier_bank", "UNKNOWN_SUPPLIER": "supplier_name", "DUPLICATE": "invoice_number",
                 "POSSIBLE_DUPLICATE": "invoice_number", "MATH_ERROR": "total", "PRICE_ABOVE_ORDER": "items_table",
                 "QUANTITY_ABOVE_ORDER": "items_table", "NO_PO": "po_number", "PO_NOT_FOUND": "po_number",
                 "EINVOICE_MISSING": "einvoice_uuid"}

SCHEMA = {"type": "object", "properties": {"boxes": {"type": "array", "items": {
    "type": "object", "properties": {
        "field": {"type": "string", "enum": list(FIELDS)},
        "found": {"type": "boolean"},
        "box_2d": {"type": "array", "items": {"type": "integer"}}},
    "required": ["field", "found", "box_2d"]}}}, "required": ["boxes"]}

PROMPT = """These values were read from this invoice. For each one, find where it is printed and give a tight
box around the printed value as box_2d = [ymin, xmin, ymax, xmax], scaled 0 to 1000. Box only the value itself,
not its label (for the total, box the amount, not the word "Total"). For items_table, box the whole table of item
lines. For qr_code, box the QR code. If a value is not printed anywhere, set found to false and box_2d to [].

Values:
{values}"""


def _cache_path(data):
    return DATA / "readings" / f"{hashlib.sha256(data).hexdigest()[:24]}-boxes-v{VERSION}.json"


def is_cached(data):
    return _cache_path(data).exists()


def wanted_values(doc):
    values = {f: doc.get(f) for f in FIELDS if f not in ("items_table", "qr_code") and doc.get(f) not in (None, "", 0)}
    if doc.get("items"):
        values["items_table"] = f"{len(doc['items'])} item lines, first: {doc['items'][0]['description']}"
    if doc.get("has_qr_code"):
        values["qr_code"] = "the QR code"
    return values


def clean(boxes):
    """Keeps only sensible boxes, as {field: [top, left, bottom, right]} on the 0-1000 scale."""
    found = {}
    for box in boxes:
        b = box.get("box_2d") or []
        if not box.get("found") or len(b) != 4 or box.get("field") not in FIELDS:
            continue
        top, left, bottom, right = (max(0, min(1000, int(v))) for v in b)
        top, bottom = sorted((top, bottom))
        left, right = sorted((left, right))
        if bottom - top >= 3 and right - left >= 3:
            found[box["field"]] = [top, left, bottom, right]
    return found


def locate(data, mime_type, doc):
    """{field: box} for this document: from the saved answer, or one Gemini call."""
    path = _cache_path(data)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    values = wanted_values(doc)
    prompt = PROMPT.format(values=json.dumps(values, indent=1, ensure_ascii=False))
    reply = generate([{"role": "user", "parts": [image_part(data, mime_type), {"text": prompt}]}],
                     json_schema=SCHEMA, temperature=0)
    boxes = clean(json.loads(text_of(reply)).get("boxes", []))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(boxes), encoding="utf-8")
    return boxes


def draw(data, boxes, selected=None):
    """The invoice image with every found field outlined faintly and the selected one highlighted
    (the rest of the page dimmed, so the eye goes straight to it)."""
    from PIL import Image, ImageDraw, ImageFont
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    width, height = image.size
    scale = max(width, height) / 1000
    font = None
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(name, max(14, int(18 * scale)))
            break
        except OSError:
            pass
    font = font or ImageFont.load_default()
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    pen = ImageDraw.Draw(layer)

    def to_pixels(box):
        top, left, bottom, right = box
        pad = 4 * scale
        return [left * width / 1000 - pad, top * height / 1000 - pad, right * width / 1000 + pad,
                bottom * height / 1000 + pad]

    if selected in boxes:
        pen.rectangle([0, 0, width, height], fill=(20, 6, 12, 110))
        pen.rectangle(to_pixels(boxes[selected]), fill=(0, 0, 0, 0))  # a clear window over the selected value
    for field, box in boxes.items():
        if field != selected:
            pen.rectangle(to_pixels(box), outline=(240, 138, 165, 170), width=max(1, int(2 * scale)))
    if selected in boxes:
        xy = to_pixels(boxes[selected])
        pen.rectangle(xy, outline=(208, 68, 106, 255), width=max(3, int(4 * scale)))
        label = FIELDS[selected]
        tw, th = pen.textbbox((0, 0), label, font=font)[2:]
        ty = xy[1] - th - 12 * scale if xy[1] - th - 12 * scale > 0 else xy[3] + 6 * scale
        pen.rectangle([xy[0], ty - 4 * scale, xy[0] + tw + 12 * scale, ty + th + 6 * scale], fill=(208, 68, 106, 255))
        pen.text((xy[0] + 6 * scale, ty), label, fill=(255, 255, 255, 255), font=font)
    return Image.alpha_composite(image, layer).convert("RGB")
