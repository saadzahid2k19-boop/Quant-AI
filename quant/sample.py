"""A made-up business to test Quant AI with: suppliers, purchase orders and invoice images.

Real company invoices aren't public, so this creates a realistic small Malaysian grocery business
(the buyer) with 8 made-up suppliers. Most invoices are correct, but some have problems planted on
purpose: duplicates, prices above the order, a changed bank account, missing e-Invoice details...
Because we know exactly which problems were planted, we can measure how many Quant catches.

Every company name, number and address here is invented.
"""
import json
import random
from datetime import date, timedelta

from quant.config import SAMPLE, settings

BUYER_TIN = "C2493817650"
BUYER_ADDRESS = "No. 12, Jalan Maju 3, Taman Maju, 47100 Puchong, Selangor"

SUPPLIERS = [
    {"name": "Segar Ladang Produce Sdn Bhd", "reg": "201901012345 (1321456-K)", "tin": "C2310457820",
     "sst": "", "address": "Lot 8, Jalan Ladang, 43000 Kajang, Selangor", "bank": "Maybank 5142 8833 0917",
     "terms": "Net 14", "sst_rate": 0.0, "einvoice": True,
     "items": {"Tomatoes (kg)": 4.20, "Pak choy (kg)": 3.80, "Onions (kg)": 3.10, "Bananas (kg)": 3.50,
               "Carrots (kg)": 2.90}},
    {"name": "Mutiara Tenusu Supplies Sdn Bhd", "reg": "201501004567 (1129876-A)", "tin": "C2198764030",
     "sst": "", "address": "No. 5, Jalan Industri 2, 40400 Shah Alam, Selangor", "bank": "CIMB 8010 2234 5567",
     "terms": "2/10 Net 30", "sst_rate": 0.0, "einvoice": True,
     "items": {"Fresh milk 1L (carton of 12)": 66.00, "Yoghurt 1L (carton of 6)": 39.60, "Butter 250g (box of 20)": 118.00}},
    {"name": "Bintang Minuman Trading", "reg": "202003056789 (JM0912345-T)", "tin": "IG23456789010",
     "sst": "W10-2004-32001234", "address": "23, Jalan Perdana, 81200 Johor Bahru, Johor",
     "bank": "Public Bank 3172 6609 21", "terms": "Net 30", "sst_rate": 0.10, "einvoice": True,
     "items": {"Mineral water 1.5L (carton of 12)": 13.20, "Cola 1.5L (carton of 12)": 38.40,
               "Iced tea 500ml (carton of 24)": 31.20}},
    {"name": "Harmoni Packaging Sdn Bhd", "reg": "201801023456 (1284567-W)", "tin": "C2276543120",
     "sst": "W10-1809-32004567", "address": "Lot 21, Kawasan Perindustrian Nilai, 71800 Nilai, Negeri Sembilan",
     "bank": "RHB 2140 5500 3311 89", "terms": "Net 30", "sst_rate": 0.10, "einvoice": True,
     "items": {"Plastic bags (pack of 1000)": 45.00, "Paper bags (pack of 500)": 62.00, "Cling film roll 300m": 28.50}},
    {"name": "Cahaya Bersih Enterprise", "reg": "202101034567 (SA0567890-X)", "tin": "IG34567890120",
     "sst": "", "address": "15, Jalan Kenari 4, 47170 Puchong, Selangor", "bank": "Hong Leong 0123 4500 9876",
     "terms": "Net 14", "sst_rate": 0.0, "einvoice": False,
     "items": {"Floor cleaner 5L": 24.90, "Dishwashing liquid 5L": 19.90, "Garbage bags (roll of 50)": 8.50}},
    {"name": "Delima Beras Sdn Bhd", "reg": "201201007890 (998877-U)", "tin": "C2054321870",
     "sst": "", "address": "Jalan Kilang Padi, 34200 Parit Buntar, Perak", "bank": "Bank Islam 0801 3002 4567 89",
     "terms": "Net 30", "sst_rate": 0.0, "einvoice": True,
     "items": {"Rice 10kg (bag)": 32.00, "Fragrant rice 5kg (bag)": 24.50}},
    {"name": "Kenanga Logistik Sdn Bhd", "reg": "201701045678 (1243210-D)", "tin": "C2245678910",
     "sst": "B16-1708-31008765", "address": "No. 3, Jalan Pelabuhan, 42000 Port Klang, Selangor",
     "bank": "AmBank 888 100 2345 6", "terms": "Net 30", "sst_rate": 0.08, "einvoice": True,
     "items": {"Delivery run (Klang Valley)": 180.00, "Cold-chain delivery run": 260.00}},
    {"name": "Nusantara Snek Distributor", "reg": "202201067890 (1456789-M)", "tin": "C2512345670",
     "sst": "W10-2203-32007890", "address": "8, Jalan Dagang 1, 56000 Cheras, Kuala Lumpur",
     "bank": "Maybank 5643 2100 7788", "terms": "Net 14", "sst_rate": 0.10, "einvoice": True,
     "items": {"Potato chips 60g (carton of 48)": 86.40, "Biscuits 200g (carton of 24)": 57.60,
               "Peanuts 150g (carton of 36)": 61.20}},
]
UNKNOWN_SUPPLIER = {"name": "Prima Supply Solutions", "reg": "", "tin": "", "sst": "",
                    "address": "Unit 3-2, Jalan 1/27A, Kuala Lumpur", "bank": "CIMB 7600 9911 2233",
                    "terms": "Due on receipt", "sst_rate": 0.0, "einvoice": False,
                    "items": {"Consultancy services": 5000.00}}

PROBLEM_NAMES = {
    "DUPLICATE": "Same invoice sent twice",
    "POSSIBLE_DUPLICATE": "Same supplier, amount and date as another invoice",
    "PRICE_ABOVE_ORDER": "Price higher than agreed on the purchase order",
    "QUANTITY_ABOVE_ORDER": "Billed for more than was ordered",
    "MATH_ERROR": "Numbers don't add up",
    "BANK_CHANGED": "Bank account differs from the supplier's usual one",
    "UNKNOWN_SUPPLIER": "Supplier isn't on the approved list",
    "NO_PO": "No purchase order number",
    "EINVOICE_MISSING": "Missing details required for an LHDN e-Invoice",
}


def _uuid(rng):
    return "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ0123456789") for _ in range(26))


def _terms_days(terms):
    return 0 if "receipt" in terms else int(terms.split("Net")[-1].strip())


def make(today=None, seed=11):
    """Creates suppliers.json, orders.json, invoices (truth.json) and renders the images."""
    from quant.render import render_invoice
    rng = random.Random(seed)
    today = today or date.today()
    buyer = settings()["business_name"]
    SAMPLE.mkdir(parents=True, exist_ok=True)

    # Purchase orders over the last ~70 days
    orders, invoices = [], []
    for n in range(32):
        supplier = SUPPLIERS[n % len(SUPPLIERS)]
        ordered = today - timedelta(days=rng.randint(8, 75))
        lines = [{"description": item, "quantity": rng.choice([2, 3, 4, 5, 6, 8, 10, 12, 20]), "unit_price": price}
                 for item, price in rng.sample(list(supplier["items"].items()), k=min(len(supplier["items"]),
                                                                                       rng.randint(1, 3)))]
        orders.append({"po_number": f"PO-{today.year}-{1001 + n}", "supplier": supplier["name"],
                       "date": ordered.isoformat(), "lines": lines})

    def invoice_from(order, number, supplier, problems=(), changes=None):
        changes = changes or {}
        issued = date.fromisoformat(order["date"]) + timedelta(days=rng.randint(1, 4))
        issued = date.fromisoformat(changes.get("invoice_date", issued.isoformat()))
        items = [{"description": l["description"], "quantity": l["quantity"], "unit_price": l["unit_price"],
                  "amount": round(l["quantity"] * l["unit_price"], 2)} for l in order["lines"]]
        for edit in changes.get("items", []):
            items[edit["line"]].update({k: v for k, v in edit.items() if k != "line"})
            items[edit["line"]]["amount"] = round(items[edit["line"]]["quantity"] * items[edit["line"]]["unit_price"], 2)
        subtotal = round(sum(i["amount"] for i in items), 2)
        sst = round(subtotal * supplier["sst_rate"], 2)
        doc = {
            "document_type": "invoice", "supplier_name": supplier["name"], "supplier_tin": supplier["tin"],
            "supplier_registration_no": supplier["reg"], "supplier_sst_no": supplier["sst"],
            "supplier_address": supplier["address"], "supplier_bank": changes.get("bank", supplier["bank"]),
            "invoice_number": number, "invoice_date": issued.isoformat(),
            "due_date": (issued + timedelta(days=_terms_days(supplier["terms"]))).isoformat(),
            "payment_terms": supplier["terms"], "buyer_name": buyer, "buyer_tin": BUYER_TIN,
            "po_number": order["po_number"], "currency": "MYR",
            "einvoice_uuid": _uuid(rng) if supplier["einvoice"] else "", "has_qr_code": supplier["einvoice"],
            "items": items, "subtotal": subtotal, "sst_amount": sst, "total": round(subtotal + sst, 2),
        }
        for key in ("po_number", "buyer_tin", "einvoice_uuid", "has_qr_code", "total", "sst_amount"):
            if key in changes:
                doc[key] = changes[key]
        return {"fields": doc, "problems": sorted(set(problems)) + ([] if supplier["einvoice"] or "EINVOICE_MISSING"
                                                                      in problems else ["EINVOICE_MISSING"])}

    counters = {s["name"]: 100 + i * 37 for i, s in enumerate(SUPPLIERS)}

    def next_number(supplier):
        counters[supplier["name"]] += rng.randint(1, 9)
        prefix = "".join(w[0] for w in supplier["name"].split()[:2]).upper()
        return f"{prefix}-INV-{counters[supplier['name']]:05d}"

    by_name = {s["name"]: s for s in SUPPLIERS}
    plan = {  # order index -> planted problem
        3: ("PRICE_ABOVE_ORDER", {"items": [{"line": 0, "unit_price_factor": 1.15}]}),
        9: ("PRICE_ABOVE_ORDER", {"items": [{"line": 0, "unit_price_factor": 1.08}]}),
        5: ("QUANTITY_ABOVE_ORDER", {"items": [{"line": 0, "quantity_add": 4}]}),
        12: ("MATH_ERROR", {"total_add": 10.00}),
        18: ("BANK_CHANGED", {"bank": "CIMB 7600 4410 9921"}),
        14: ("NO_PO", {"po_number": ""}),
        21: ("EINVOICE_MISSING", {"einvoice_uuid": "", "has_qr_code": False}),
        26: ("EINVOICE_MISSING", {"buyer_tin": ""}),
    }
    for index, order in enumerate(orders):
        supplier = by_name[order["supplier"]]
        problems, changes = [], {}
        if index in plan:
            code, how = plan[index]
            problems.append(code)
            for edit in how.get("items", []):
                line = order["lines"][edit["line"]]
                change = {"line": edit["line"]}
                if "unit_price_factor" in edit:
                    change["unit_price"] = round(line["unit_price"] * edit["unit_price_factor"], 2)
                if "quantity_add" in edit:
                    change["quantity"] = line["quantity"] + edit["quantity_add"]
                changes.setdefault("items", []).append(change)
            for key in ("bank", "po_number", "einvoice_uuid", "has_qr_code", "buyer_tin"):
                if key in how:
                    changes[key] = how[key]
        invoice = invoice_from(order, next_number(supplier), supplier, problems, changes)
        if index in plan and "total_add" in plan[index][1]:
            invoice["fields"]["total"] = round(invoice["fields"]["total"] + plan[index][1]["total_add"], 2)
        invoices.append(invoice)

    # Duplicates: the same invoice sent again (exact copy, later photographed), and a near copy
    # (each pair shares a "pair" id; after shuffling, the copy that arrives second gets the label)
    for pair, source in enumerate((2, 16)):
        invoices[source]["pair"] = (f"dup{pair}", "DUPLICATE")
        copy = json.loads(json.dumps(invoices[source]))
        copy["photo"] = True
        invoices.append(copy)
    invoices[7]["pair"] = ("near", "POSSIBLE_DUPLICATE")
    near = json.loads(json.dumps(invoices[7]))
    near["fields"]["invoice_number"] = next_number(by_name[near["fields"]["supplier_name"]])
    invoices.append(near)

    # A supplier nobody approved, with a large round amount and no purchase order
    stranger = invoice_from({"po_number": "", "date": (today - timedelta(days=6)).isoformat(),
                             "lines": [{"description": "Consultancy services", "quantity": 1, "unit_price": 5000.00}]},
                            "INV-2026-0042", UNKNOWN_SUPPLIER, ["UNKNOWN_SUPPLIER", "NO_PO"])
    invoices.append(stranger)

    rng.shuffle(invoices)
    seen = set()
    for invoice in invoices:
        pair = invoice.pop("pair", None)
        if pair:
            if pair[0] in seen:
                invoice["problems"] = sorted(set(invoice["problems"]) | {pair[1]})
            seen.add(pair[0])
    for n, invoice in enumerate(invoices, start=1):
        invoice["file"] = f"invoice_{n:02d}.jpg"
        invoice.setdefault("photo", rng.random() < 0.3)  # about 1 in 3 looks photographed, not scanned
        render_invoice(invoice["fields"], SAMPLE / invoice["file"], photo=invoice["photo"], seed=n,
                       buyer_address=BUYER_ADDRESS)

    (SAMPLE / "suppliers.json").write_text(json.dumps(SUPPLIERS, indent=1), encoding="utf-8")
    (SAMPLE / "orders.json").write_text(json.dumps(orders, indent=1), encoding="utf-8")
    (SAMPLE / "truth.json").write_text(json.dumps(invoices, indent=1), encoding="utf-8")
    planted = sum(len(i["problems"]) for i in invoices)
    return {"suppliers": len(SUPPLIERS), "orders": len(orders), "invoices": len(invoices),
            "with_problems": sum(1 for i in invoices if i["problems"]), "planted_problems": planted}
