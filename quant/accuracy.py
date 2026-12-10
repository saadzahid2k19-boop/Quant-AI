"""How accurately does Quant read documents? Two tests with known answers.

1. SROIE receipts: real scanned Malaysian shop receipts (2017-18) with the correct company,
   address, date and total. Scored field by field, the standard way for this dataset:
   a field counts only if it matches exactly (after ignoring spaces, punctuation and case).
2. The sample business's 36 invoices: every field is known, so every field is scored, and the
   whole pipeline (reading + checks) is scored on catching the planted problems.
"""
import csv
import json
import random
import re
import time
from difflib import SequenceMatcher

from quant.checks import check
from quant.config import DATA, RECEIPTS, ROOT, SAMPLE, settings
from quant.extract import needs_gemini, read_cached, to_date, to_money
from quant.gemini import GeminiError, model_name

RESULTS = ROOT / "results"


def simple(text):
    """Ignore spaces, punctuation and case: 'Lian Hing Stationery Sdn. Bhd.' == 'LIAN HING STATIONERY SDN BHD'"""
    return re.sub(r"[^A-Z0-9]", "", str(text).upper())


def same_text(a, b):
    return simple(a) == simple(b) and simple(a) != ""


def same_money(a, b):
    return abs(to_money(a) - to_money(b)) < 0.005 and to_money(b) != 0


def same_date(a, b):
    return to_date(a) != "" and to_date(a) == to_date(b)


def similarity(a, b):
    return SequenceMatcher(None, simple(a), simple(b)).ratio()


def receipt_sample(size=100, seed=7):
    """A fixed random set of receipts (the same every run, so results can be compared)."""
    with open(RECEIPTS / "labels.csv", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["total"] and r["address"]]
    return random.Random(seed).sample(rows, min(size, len(rows)))


def _read(path, progress, pause):
    """Reads one image, waiting and retrying when Gemini's free limit is reached."""
    data = path.read_bytes()
    fresh = needs_gemini(data)  # pause only when Gemini is actually called
    for attempt in range(4):
        try:
            doc = read_cached(data, "image/jpeg")
            if fresh:
                time.sleep(pause)
            return doc
        except GeminiError as problem:
            if attempt == 3 or not any(w in str(problem) for w in ("limit", "busy", "reach")):
                raise
            progress(f"  Gemini limit reached or connection dropped, waiting a minute ({problem})")
            time.sleep(60)


def test_receipts(size=100, progress=print, pause=None):
    pause = settings()["eval_pause_seconds"] + 3 if pause is None else pause
    rows = []
    for n, label in enumerate(receipt_sample(size), start=1):
        doc = _read(RECEIPTS / label["image"], progress, pause)
        row = {"image": label["image"],
               # Quant reads both the registered company and the brand; SROIE's answer is sometimes one,
               # sometimes the other, so either counts (the registered-name-only score is kept too)
               "company": same_text(doc["supplier_name"], label["company"])
               or same_text(doc.get("trading_name", ""), label["company"]),
               "company_registered_only": same_text(doc["supplier_name"], label["company"]),
               "address": same_text(doc["supplier_address"], label["address"]),
               "date": same_date(doc["invoice_date_raw"] or doc["invoice_date"], label["date"]),
               "total": same_money(doc["total"], label["total"]),
               "address_similarity": round(similarity(doc["supplier_address"], label["address"]), 3),
               "read": {"company": doc["supplier_name"] + (f" ({doc['trading_name']})" if doc.get("trading_name") else ""),
                        "address": doc["supplier_address"],
                        "date": doc["invoice_date_raw"], "total": doc["total"]},
               "truth": {k: label[k] for k in ("company", "address", "date", "total")}}
        rows.append(row)
        progress(f"receipt {n}/{size}: " + " ".join(f"{k} {'✓' if row[k] else '✗'}"
                                                    for k in ("company", "address", "date", "total")))
    summary = {field: sum(r[field] for r in rows) / len(rows) for field in ("company", "address", "date", "total")}
    summary["all_four"] = sum(all(r[f] for f in ("company", "address", "date", "total")) for r in rows) / len(rows)
    summary["address_similarity"] = sum(r["address_similarity"] for r in rows) / len(rows)
    summary["company_registered_only"] = sum(r["company_registered_only"] for r in rows) / len(rows)
    return {"summary": summary, "receipts": len(rows), "rows": rows}


INVOICE_FIELDS = ["supplier_name", "supplier_tin", "supplier_sst_no", "invoice_number", "invoice_date", "due_date",
                  "po_number", "buyer_tin", "einvoice_uuid", "supplier_bank", "subtotal", "sst_amount", "total"]


def _field_ok(field, read, truth):
    if field in ("subtotal", "sst_amount", "total"):
        return abs(read.get(field, 0) - truth.get(field, 0)) < 0.005
    if field in ("invoice_date", "due_date"):
        return read.get(field, "") == truth.get(field, "")
    return simple(read.get(field, "")) == simple(truth.get(field, ""))


def _items_ok(read, truth):
    if len(read.get("items", [])) != len(truth["items"]):
        return False
    return all(abs(a["quantity"] - b["quantity"]) < 0.005 and abs(a["unit_price"] - b["unit_price"]) < 0.005
               and abs(a["amount"] - b["amount"]) < 0.005 for a, b in zip(read["items"], truth["items"]))


def test_invoices(progress=print, pause=None):
    """Every field of the 36 sample invoices, then the planted problems found from what was read."""
    pause = settings()["eval_pause_seconds"] + 3 if pause is None else pause
    truth = sorted(json.loads((SAMPLE / "truth.json").read_text(encoding="utf-8")), key=lambda i: i["file"])
    suppliers = json.loads((SAMPLE / "suppliers.json").read_text(encoding="utf-8"))
    orders = json.loads((SAMPLE / "orders.json").read_text(encoding="utf-8"))
    rows, earlier = [], []
    for n, invoice in enumerate(truth, start=1):
        doc = _read(SAMPLE / invoice["file"], progress, pause)
        fields = {f: _field_ok(f, doc, invoice["fields"]) for f in INVOICE_FIELDS}
        fields["items"] = _items_ok(doc, invoice["fields"])
        fields["qr_code"] = doc["has_qr_code"] == invoice["fields"]["has_qr_code"]
        found = {p["code"] for p in check(doc, suppliers, orders, earlier)} - {"PO_NOT_FOUND"}
        wanted = set(invoice["problems"])
        earlier.append(dict(doc, _id=n))
        rows.append({"file": invoice["file"], "photo": invoice["photo"], "fields": fields,
                     "wrong": {f: {"read": doc.get(f), "truth": invoice["fields"].get(f)}
                               for f, ok in fields.items() if not ok and f in doc},
                     "caught": sorted(found & wanted), "missed": sorted(wanted - found),
                     "false_alarms": sorted(found - wanted)})
        progress(f"invoice {n}/{len(truth)}: {sum(fields.values())}/{len(fields)} fields right"
                 + (f", missed {rows[-1]['missed']}" if rows[-1]["missed"] else "")
                 + (f", false alarm {rows[-1]['false_alarms']}" if rows[-1]["false_alarms"] else ""))
    names = list(rows[0]["fields"])
    by_field = {f: sum(r["fields"][f] for r in rows) / len(rows) for f in names}
    caught = sum(len(r["caught"]) for r in rows)
    missed = sum(len(r["missed"]) for r in rows)
    false = sum(len(r["false_alarms"]) for r in rows)
    photos = [r for r in rows if r["photo"]]
    scans = [r for r in rows if not r["photo"]]
    return {"summary": {
        "fields_right": sum(sum(r["fields"].values()) for r in rows) / sum(len(r["fields"]) for r in rows),
        "invoices_perfect": sum(all(r["fields"].values()) for r in rows) / len(rows),
        "fields_right_photos": sum(sum(r["fields"].values()) for r in photos) / max(1, sum(len(r["fields"]) for r in photos)),
        "fields_right_scans": sum(sum(r["fields"].values()) for r in scans) / max(1, sum(len(r["fields"]) for r in scans)),
        "problems_planted": caught + missed, "problems_caught": caught, "problems_missed": missed,
        "false_alarms": false}, "by_field": by_field, "invoices": len(rows), "rows": rows}


def run(receipts=100, progress=print):
    RESULTS.mkdir(exist_ok=True)
    progress(f"Reading the 36 sample invoices, then {receipts} receipts. New readings pause between calls to "
             "stay inside Gemini's free limit; anything read before comes back instantly.")
    invoices = test_invoices(progress)
    receipt_results = test_receipts(receipts, progress) if (RECEIPTS / "labels.csv").exists() else None
    result = {"date": time.strftime("%d %B %Y"), "model": model_name(), "invoices": invoices, "receipts": receipt_results}
    (RESULTS / "accuracy.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    return result


def load():
    path = RESULTS / "accuracy.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
