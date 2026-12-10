"""Keeps suppliers, purchase orders and every bill in a small SQLite database (data/quant.db)."""
import hashlib
import json
import sqlite3
from datetime import datetime

import pandas as pd

from quant.checks import check
from quant.config import DATABASE, SAMPLE


def connect():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATABASE)
    db.execute("CREATE TABLE IF NOT EXISTS suppliers (name TEXT PRIMARY KEY, data TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS orders (po_number TEXT PRIMARY KEY, supplier TEXT, data TEXT)")
    db.execute("""CREATE TABLE IF NOT EXISTS bills (
        id INTEGER PRIMARY KEY AUTOINCREMENT, file TEXT, file_hash TEXT, added_at TEXT,
        status TEXT DEFAULT 'to check', paid_on TEXT DEFAULT '', data TEXT, problems TEXT)""")
    return db


def file_hash(data):
    return hashlib.sha256(data).hexdigest()


def load_sample_records():
    """Loads the sample business's suppliers and purchase orders (not the bills: those get read by AI)."""
    suppliers = json.loads((SAMPLE / "suppliers.json").read_text(encoding="utf-8"))
    orders = json.loads((SAMPLE / "orders.json").read_text(encoding="utf-8"))
    with connect() as db:
        db.execute("DELETE FROM suppliers")
        db.execute("DELETE FROM orders")
        db.executemany("INSERT INTO suppliers VALUES (?, ?)", [(s["name"], json.dumps(s)) for s in suppliers])
        db.executemany("INSERT INTO orders VALUES (?, ?, ?)",
                       [(o["po_number"], o["supplier"], json.dumps(o)) for o in orders])


def clear_bills():
    with connect() as db:
        db.execute("DELETE FROM bills")
        db.execute("DELETE FROM sqlite_sequence WHERE name = 'bills'")


def suppliers():
    with connect() as db:
        return [json.loads(row[0]) for row in db.execute("SELECT data FROM suppliers")]


def orders():
    with connect() as db:
        return [json.loads(row[0]) for row in db.execute("SELECT data FROM orders")]


def bills():
    """Every bill as a list of dicts, oldest first, with _id, _hash, status and problems added."""
    with connect() as db:
        rows = db.execute("SELECT id, file, file_hash, added_at, status, paid_on, data, problems FROM bills "
                          "ORDER BY id").fetchall()
    result = []
    for bill_id, file, hashed, added, status, paid_on, data, problems in rows:
        doc = json.loads(data)
        doc.update({"_id": bill_id, "_file": file, "_hash": hashed, "_added": added, "status": status,
                    "paid_on": paid_on, "problems": json.loads(problems)})
        result.append(doc)
    return result


def add_bill(doc, file="", data=b""):
    """Checks a newly read bill against everything already in the system, then saves it."""
    hashed = file_hash(data) if data else ""
    problems = check(doc, suppliers(), orders(), bills(), hashed)
    with connect() as db:
        cursor = db.execute("INSERT INTO bills (file, file_hash, added_at, data, problems) VALUES (?, ?, ?, ?, ?)",
                            (file, hashed, datetime.now().isoformat(timespec="seconds"), json.dumps(doc),
                             json.dumps(problems)))
        return cursor.lastrowid, problems


def set_status(bill_id, status, paid_on=""):
    with connect() as db:
        db.execute("UPDATE bills SET status = ?, paid_on = ? WHERE id = ?", (status, paid_on, bill_id))


def bills_table():
    """Bills as a table for the screen."""
    rows = [{"id": b["_id"], "supplier": b.get("supplier_name", ""), "invoice": b.get("invoice_number", ""),
             "date": b.get("invoice_date", ""), "due": b.get("due_date", ""), "total": b.get("total", 0.0),
             "status": b["status"], "problems": len(b["problems"]),
             "worst": next((p["severity"] for s in ("high", "medium", "low") for p in b["problems"]
                            if p["severity"] == s), ""), "file": b["_file"]} for b in bills()]
    return pd.DataFrame(rows, columns=["id", "supplier", "invoice", "date", "due", "total", "status", "problems",
                                       "worst", "file"])
