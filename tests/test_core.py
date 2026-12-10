"""Checks for Quant AI's code, with a pretend Gemini where reading is needed.

Run:  python -m tests.test_core   (needs the sample business: python make_sample_business.py)
"""
import json
import tempfile
from pathlib import Path

from quant import extract, store
from quant.checks import check
from quant.config import SAMPLE


# Use a throwaway database, so running the tests never touches your real bills
store.DATABASE = Path(tempfile.mkdtemp()) / "test.db"


def _truth():
    return sorted(json.loads((SAMPLE / "truth.json").read_text(encoding="utf-8")), key=lambda i: i["file"])


def test_tidy():
    doc = extract.tidy({"invoice_date": "26 Jun 2024", "due_date": "", "total": "RM 1,234.50",
                        "items": [{"description": " Tomatoes ", "quantity": 0, "unit_price": "4.2", "amount": 4.2}],
                        "supplier_tin": "c 2310457820", "has_qr_code": True})
    assert doc["invoice_date"] == "2024-06-26" and doc["total"] == 1234.5
    assert doc["items"][0] == {"description": "Tomatoes", "quantity": 1.0, "unit_price": 4.2, "amount": 4.2}
    assert doc["supplier_tin"] == "C2310457820" and doc["currency"] == "MYR"


def test_checks_find_every_planted_problem():
    """With perfect reading, every planted problem is found and nothing else."""
    store.load_sample_records()
    store.clear_bills()
    for invoice in _truth():
        _, problems = store.add_bill(invoice["fields"], invoice["file"])
        found = {p["code"] for p in problems}
        assert found == set(invoice["problems"]), (invoice["file"], found, invoice["problems"])


def test_exact_copy_caught_by_fingerprint():
    store.load_sample_records()
    store.clear_bills()
    first = _truth()[0]
    data = (SAMPLE / first["file"]).read_bytes()
    store.add_bill(first["fields"], first["file"], data)
    renamed = dict(first["fields"], invoice_number="SOMETHING-ELSE")
    _, problems = store.add_bill(renamed, "copy.jpg", data)
    assert "DUPLICATE" in {p["code"] for p in problems}


def test_reading_flow_with_pretend_gemini():
    """read_document sends the image with the schema and tidies Gemini's JSON answer."""
    sent = []
    first = _truth()[0]
    answer = dict(first["fields"], invoice_date="25/10/2026", total=f"RM {first['fields']['total']:,.2f}")

    def pretend(contents, json_schema=None, temperature=0, **kwargs):
        sent.append((contents, json_schema))
        return {"role": "model", "parts": [{"text": json.dumps(answer)}]}

    extract.generate = pretend
    doc = extract.read_document(b"fake image bytes", "image/jpeg")
    assert sent[0][1] is extract.SCHEMA and "inline_data" in sent[0][0][0]["parts"][0]
    assert doc["invoice_date"] == "2026-10-25" and doc["total"] == first["fields"]["total"]


def test_math_error_message():
    doc = {"supplier_name": "X", "items": [{"description": "A", "quantity": 2, "unit_price": 5, "amount": 10}],
           "subtotal": 10, "sst_amount": 0, "total": 12, "po_number": ""}
    problems = check(doc, [], [])
    math = next(p for p in problems if p["code"] == "MATH_ERROR")
    assert "RM12.00" in math["message"]


def test_payment_terms():
    from quant.payments import parse_terms
    assert parse_terms("2/10 Net 30") == {"discount_pct": 2.0, "discount_days": 10, "net_days": 30}
    assert parse_terms("Net 14")["net_days"] == 14 and parse_terms("Net 14")["discount_pct"] == 0
    assert parse_terms("Due on receipt")["net_days"] == 0
    assert parse_terms("see contract") is None


def test_payment_plan():
    """Risky bills wait, overdue bills come first, discounts are spotted, cash runs out in order."""
    from datetime import date, timedelta
    from quant import evals, payments
    evals.build_test_business()  # a throwaway database with the sample read perfectly
    bills, suppliers = store.bills(), store.suppliers()
    plan = payments.make_plan(bills, suppliers, cash=3000)
    rows, summary = plan["rows"], plan["summary"]
    held = {r["bill_id"] for r in rows if r["action"] == "On hold"}
    serious = {b["_id"] for b in bills if any(p["severity"] in ("high", "medium") for p in b["problems"])}
    assert held == serious
    payable = [r for r in rows if r["action"] != "On hold"]
    overdue = [r["days_overdue"] for r in payable if r["action"] == "Pay now"]
    assert overdue == sorted(overdue, reverse=True) and payable[0]["action"] == "Pay now"
    assert summary["cash_covers"] <= 3000 and summary["cash_covers_count"] + summary["must_wait_count"] == len(payable)
    # On the day after a "2/10 Net 30" invoice, paying early saves 2%
    early = next(b for b in bills if (b.get("payment_terms") or "").startswith("2/10") and not b["problems"])
    row = payments.plan_bill(early, suppliers, date.fromisoformat(early["invoice_date"]) + timedelta(days=1))
    assert row["action"] == "Pay early" and abs(row["discount"] - early["total"] * 0.02) < 0.01


def test_assistant_tools():
    from quant import dashboard, evals
    from quant.assistant import Assistant
    evals.build_test_business()
    helper, names = Assistant(), evals.placeholders()
    overdue = helper.run_tool("find_bills", {"due": "overdue"})
    assert overdue["total_rm"] == dashboard.summary(store.bills(), store.orders())["overdue"]
    bill = helper.run_tool("get_bill", {"bill": f"#{names['bank']}"})
    assert any(p["severity"] == "high" for p in bill["problems"]) and bill["money_at_risk_rm"] == bill["total_rm"]
    assert "Several bills" in helper.run_tool("get_bill", {"bill": names["dup_invoice"]})["error"]
    assert "error" in helper.run_tool("get_bill", {"bill": "999"})
    assert "error" in helper.run_tool("no_such_tool", {})
    helper.run_tool("set_status", {"bill": str(names["clean"]), "status": "paid"})
    assert next(b for b in store.bills() if b["_id"] == names["clean"])["status"] == "paid"


def test_assistant_with_pretend_gemini():
    """The assistant runs the tool Gemini asks for and sends the result back with the call's id."""
    from quant import assistant, evals
    evals.build_test_business()
    sent = []

    def pretend(contents, system="", tools=None, **kwargs):
        sent.append(contents)
        if len(sent) == 1:
            return {"role": "model", "parts": [{"functionCall": {"name": "overview", "args": {}, "id": "c1"}}]}
        result = contents[-1]["parts"][0]["functionResponse"]
        assert result["id"] == "c1"
        return {"role": "model", "parts": [{"text": f"Overdue: RM{result['response']['overdue_rm']:,.2f}"}]}

    assistant.generate = pretend
    helper = assistant.Assistant()
    answer = helper.ask("How are we doing?")
    assert helper.trace[0]["name"] == "overview" and answer.startswith("Overdue: RM")
    assert not evals.ungrounded_numbers(answer, helper.trace, "How are we doing?")


def test_eval_checker_catches_made_up_numbers():
    from quant import evals
    trace = [{"name": "find_bills", "args": {}, "result": {"total_rm": 27582.47, "bills": [{"invoice": "BM-INV-00176"}]}}]
    assert evals.ungrounded_numbers("You owe RM27,582.47 (invoice BM-INV-00176).", trace, "q") == []
    assert evals.ungrounded_numbers("You owe RM27,500.00.", trace, "q") == ["27,500.00"]
    case = {"tools_any": ["payment_plan"], "args": {"payment_plan": {"cash": 3000}}}
    problems, _ = evals.check(case, "Pay RM27,582.47", trace, "I have RM3,000", {})
    assert problems and "expected one of" in problems[0]



def test_follow_up_suggestions():
    """Three new questions after an answer, based on what was looked up, never repeating one already asked."""
    from quant import evals
    from quant.assistant import Assistant, follow_ups
    evals.build_test_business()
    helper, names = Assistant(), evals.placeholders()
    step = {"name": "get_bill", "args": {}, "result": helper.run_tool("get_bill", {"bill": str(names["bank"])})}
    ideas = follow_ups([step], [f"Is it safe to pay bill #{names['bank']}?"])
    assert len(ideas) == 3 and "What should I do about the changed bank account?" in ideas
    assert all("safe to pay" not in i for i in ideas)
    assert len(follow_ups([], [])) == 3



def test_supplier_email_draft():
    """Code gathers the facts; any number in Gemini's draft that isn't in them is flagged."""
    from quant import emails, evals
    evals.build_test_business()
    names, bills = evals.placeholders(), {b["_id"]: b for b in store.bills()}
    facts = emails.facts_for(bills[names["price"]], store.suppliers(), store.orders(), store.bills())
    line = facts["lines_above_the_order"][0]
    assert line["billed"] != line["ordered"] and line["should_be"].startswith("RM")
    bank = emails.facts_for(bills[names["bank"]], store.suppliers(), store.orders())
    assert bank["bank_on_file"] != bank["bank_on_invoice"]
    reply = {"subject": f"Invoice {facts['invoice_number']}", "body": f"Should be {line['should_be']}, not RM1,234.00."}
    emails.generate = lambda contents, **kwargs: {"role": "model", "parts": [{"text": json.dumps(reply)}]}
    email = emails.draft(bills[names["price"]], store.suppliers(), store.orders())
    assert email["check"] == ["1,234.00"]
    assert emails.mailto("A b", "x&y").startswith("mailto:?subject=A%20b&body=x%26y")


def test_show_where():
    """Boxes from Gemini are cleaned, saved, and drawn on the invoice."""
    from quant import locate
    locate.DATA = Path(tempfile.mkdtemp())
    data = sorted(SAMPLE.glob("invoice_*.jpg"))[0].read_bytes()
    answer = {"boxes": [{"field": "total", "found": True, "box_2d": [815, 930, 790, 700]},   # corners swapped
                        {"field": "due_date", "found": False, "box_2d": []},
                        {"field": "subtotal", "found": True, "box_2d": [5, 5, 5, 5]}]}           # too small
    calls = []
    locate.generate = lambda contents, **kwargs: calls.append(1) or {"role": "model", "parts": [{"text": json.dumps(answer)}]}
    doc = {"total": 554.4, "due_date": "2026-12-24", "items": [{"description": "Iced tea"}]}
    boxes = locate.locate(data, "image/jpeg", doc)
    assert boxes == {"total": [790, 700, 815, 930]}
    assert locate.locate(data, "image/jpeg", doc) == boxes and len(calls) == 1  # second time from the saved answer
    picture = locate.draw(data, boxes, "total")
    assert picture.size[0] > 500


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print(f"ok  {name}")
