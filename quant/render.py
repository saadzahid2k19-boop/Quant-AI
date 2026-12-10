"""Draws an invoice as an image, like a scan or a phone photo of a printed invoice."""
import random
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

FONT_FILES = {
    "regular": ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"],
    "bold": ["C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
             "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"],
}
WIDTH, HEIGHT = 1240, 1754  # A4 at 150 dots per inch


def font(size, weight="regular"):
    for path in FONT_FILES[weight]:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def money(value):
    return f"{value:,.2f}"


def nice_date(iso):
    return date.fromisoformat(iso).strftime("%d/%m/%Y") if iso else ""


def qr_like(draw, x, y, size, text, rng):
    """A QR code (real one if the qrcode package is installed, otherwise a look-alike pattern)."""
    try:
        import qrcode
        image = qrcode.make(f"https://myinvois.hasil.gov.my/{text}").convert("RGB").resize((size, size))
        return image
    except ImportError:
        cells = 25
        cell = size // cells
        for row in range(cells):
            for col in range(cells):
                corner = (row < 7 and col < 7) or (row < 7 and col >= cells - 7) or (row >= cells - 7 and col < 7)
                if corner:
                    edge = row in (0, 6, cells - 7, cells - 1) or col in (0, 6, cells - 7, cells - 1)
                    inner = 2 <= row % (cells - 7) <= 4 and 2 <= col % (cells - 7) <= 4
                    fill = edge or inner
                else:
                    fill = rng.random() < 0.5
                if fill:
                    draw.rectangle([x + col * cell, y + row * cell, x + (col + 1) * cell - 1, y + (row + 1) * cell - 1],
                                   fill="black")
        return None


def render_invoice(doc, path, photo=False, seed=0, buyer_address=""):
    rng = random.Random(seed)
    page = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(page)
    left, right = 90, WIDTH - 90

    # Supplier header
    draw.text((left, 80), doc["supplier_name"], font=font(40, "bold"), fill="#1f2937")
    y = 135
    for line in [f"Company No: {doc['supplier_registration_no']}" if doc["supplier_registration_no"] else "",
                 doc["supplier_address"],
                 f"TIN: {doc['supplier_tin']}" if doc["supplier_tin"] else "",
                 f"SST Reg No: {doc['supplier_sst_no']}" if doc["supplier_sst_no"] else ""]:
        if line:
            draw.text((left, y), line, font=font(22), fill="#374151")
            y += 32
    title = "TAX INVOICE" if doc["supplier_sst_no"] else "INVOICE"
    draw.text((right - draw.textlength(title, font=font(46, "bold")), 80), title, font=font(46, "bold"), fill="#111827")

    # Invoice details (right) and bill-to (left)
    y = max(y, 300) + 20
    draw.line([left, y, right, y], fill="#9ca3af", width=2)
    y += 25
    details = [("Invoice No", doc["invoice_number"]), ("Date", nice_date(doc["invoice_date"])),
               ("Due Date", nice_date(doc["due_date"])), ("Terms", doc["payment_terms"]),
               ("PO No", doc["po_number"])]
    dy = y
    for label, value in details:
        if value:
            draw.text((760, dy), f"{label}:", font=font(22, "bold"), fill="#111827")
            draw.text((920, dy), value, font=font(22), fill="#111827")
            dy += 34
    draw.text((left, y), "BILL TO", font=font(22, "bold"), fill="#6b7280")
    by = y + 34
    for line in [doc["buyer_name"], buyer_address, f"TIN: {doc['buyer_tin']}" if doc["buyer_tin"] else ""]:
        if line:
            draw.text((left, by), line, font=font(22), fill="#111827")
            by += 32
    y = max(dy, by) + 40

    # Items table
    columns = [(left, "Description"), (690, "Qty"), (820, "Unit Price (RM)")]
    draw.rectangle([left, y, right, y + 46], fill="#e5e7eb")
    for x, label in columns:
        draw.text((x + 10, y + 11), label, font=font(21, "bold"), fill="#111827")
    header = "Amount (RM)"
    draw.text((right - 10 - draw.textlength(header, font=font(21, "bold")), y + 11), header, font=font(21, "bold"),
              fill="#111827")
    y += 56
    for item in doc["items"]:
        draw.text((left + 10, y), item["description"], font=font(22), fill="#111827")
        qty = f"{item['quantity']:g}"
        draw.text((690 + 10, y), qty, font=font(22), fill="#111827")
        draw.text((820 + 10, y), money(item["unit_price"]), font=font(22), fill="#111827")
        amount = money(item["amount"])
        draw.text((right - 10 - draw.textlength(amount, font=font(22)), y), amount, font=font(22), fill="#111827")
        y += 42
    draw.line([left, y + 5, right, y + 5], fill="#9ca3af", width=2)
    y += 25

    # Totals
    rows = [("Subtotal", doc["subtotal"])]
    if doc["supplier_sst_no"]:
        rate = round(doc["sst_amount"] / doc["subtotal"] * 100) if doc["subtotal"] else 0
        rows.append((f"SST ({rate}%)", doc["sst_amount"]))
    rows.append(("TOTAL (RM)", doc["total"]))
    for label, value in rows:
        bold = label.startswith("TOTAL")
        f = font(26 if bold else 22, "bold" if bold else "regular")
        draw.text((760, y), label, font=f, fill="#111827")
        text = money(value)
        draw.text((right - 10 - draw.textlength(text, font=f), y), text, font=f, fill="#111827")
        y += 44 if bold else 36

    # Payment details and e-Invoice block
    y = max(y + 40, 1260)
    draw.text((left, y), "Payment details", font=font(22, "bold"), fill="#111827")
    draw.text((left, y + 34), f"Bank: {doc['supplier_bank']}", font=font(22), fill="#111827")
    draw.text((left, y + 68), f"Account name: {doc['supplier_name']}", font=font(22), fill="#111827")
    draw.text((left, y + 102), f"Payment terms: {doc['payment_terms']}", font=font(22), fill="#111827")
    if doc["einvoice_uuid"] or doc["has_qr_code"]:
        qr_y = y + 160
        image = qr_like(draw, left, qr_y, 175, doc["einvoice_uuid"], rng) if doc["has_qr_code"] else None
        if image is not None:
            page.paste(image, (left, qr_y))
        draw.text((left + 200, qr_y + 30), "e-Invoice validated by LHDN (MyInvois)", font=font(21, "bold"),
                  fill="#111827")
        if doc["einvoice_uuid"]:
            draw.text((left + 200, qr_y + 64), f"UUID: {doc['einvoice_uuid']}", font=font(20), fill="#374151")
    draw.text((left, HEIGHT - 90), "This is a computer-generated invoice. Thank you for your business.",
              font=font(18), fill="#6b7280")

    if photo:
        page = _like_a_photo(page, rng)
    page.save(path, "JPEG", quality=72 if photo else 88)


def _like_a_photo(page, rng):
    """Slight tilt, softer focus, uneven light and a desk around the paper."""
    page = page.rotate(rng.uniform(-2.5, 2.5), expand=True, fillcolor="#c8bfae", resample=Image.BICUBIC)
    page = page.filter(ImageFilter.GaussianBlur(rng.uniform(0.4, 0.9)))
    page = ImageEnhance.Brightness(page).enhance(rng.uniform(0.85, 1.0))
    page = ImageEnhance.Contrast(page).enhance(rng.uniform(0.85, 1.0))
    tint = Image.new("RGB", page.size, (255, 244, 225))
    page = Image.blend(page, tint, 0.08)
    canvas = Image.new("RGB", (page.width + 80, page.height + 80), "#7c6f5f")
    canvas.paste(page, (40, 40))
    return canvas.resize((canvas.width * 3 // 4, canvas.height * 3 // 4))
