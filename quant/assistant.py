"""The chat assistant: Gemini answers questions about the bills by calling tools on the real data.

Same idea as Nova: the model never makes up numbers. When the owner asks something, Gemini
picks a tool (find_bills, get_bill, payment_plan, ...), this code runs it on the database and
sends the result back, and Gemini writes the answer from that result.
"""
import json
from datetime import date, timedelta

from quant import dashboard, payments, store
from quant.checks import NAMES, SEVERITY, simple_name
from quant.config import settings
from quant import gemini
from quant.gemini import generate, text_of

MAX_TOOL_ROUNDS = 6
# Chat needs speed more than depth: the light model first (it passed all 32 assistant tests), minimal
# thinking, and a short wait before trying the next model instead of hanging on a stuck request
CHAT_MODELS = ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.5-flash"]  # light ones first: faster
CHAT_THINKING = {"thinkingLevel": "minimal"}
CHAT_TIMEOUT = 25
KEEP_TURNS = 8  # earlier questions and answers sent with each new question

SYSTEM = """You are Quant AI, an assistant for the owner of {business}, a small business in Malaysia.
You help with the business's supplier bills (invoices and receipts): what's been billed, what's wrong
with a bill, and what to pay when. Today is {today}. Money is in Malaysian ringgit (RM).

Rules:
- Get every number from the tools. Never guess or invent amounts, dates, bill numbers or counts. If you
  need a total, use the totals the tools give; don't add numbers up yourself.
- Never say you don't have access to the bills: you do, through these tools.
- Bills are numbered (#12). Statuses: "to check" (new), "approved", "rejected", "paid".
- For questions about one bill, call get_bill. For lists ("which bills...", "show me..."), call find_bills.
  For one supplier, call supplier_summary. For problems, call problems. For what to pay, when, or cash,
  call payment_plan (pass cash if the owner says how much money they have). For an overview or
  "how are we doing", call overview. For spending over time or by supplier, call spending.
- Problems are found by plain code checks, not AI, so they are reliable. Explain them simply and say what
  to do: a changed bank account means phone the supplier on a number you already have before paying
  (it's the classic invoice scam); a duplicate means don't pay twice; an unknown supplier means check who
  they are; a price or quantity above the order means ask for a corrected invoice.
- Only change a bill's status (approve, reject, mark paid) when the owner clearly asks you to, using
  set_status. Say what you changed.
- If a name matches several suppliers or bills, ask which one.
- Only help with the business's bills, suppliers and payments. Politely decline anything else.
- Keep answers short and friendly. Use simple Markdown (bold, short lists). Write money as RM1,234.50."""


def _declare(name, description, properties=None, required=()):
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties or {}, "required": list(required)}}


STATUS = {"type": "string", "enum": ["to check", "approved", "rejected", "paid", "open", "any"],
          "description": "open = to check or approved (not yet paid). Default any"}
TOOLS = [
    _declare("overview", "Headline numbers: bills, due in the next 7 days, overdue, open problems, money "
             "protected by the checks, discounts missed."),
    _declare("find_bills", "List bills, filtered. Returns the matching bills and their total.",
             {"supplier": {"type": "string", "description": "Supplier name or part of it"},
              "status": STATUS,
              "due": {"type": "string", "enum": ["overdue", "next_7_days", "next_30_days", "any"]},
              "has_problems": {"type": "boolean"},
              "severity": {"type": "string", "enum": ["high", "medium", "low"],
                           "description": "Only bills with a problem of this severity"},
              "date_from": {"type": "string", "description": "Invoice date from, YYYY-MM-DD"},
              "date_to": {"type": "string", "description": "Invoice date to, YYYY-MM-DD"},
              "sort": {"type": "string", "enum": ["newest", "oldest", "largest", "due_soonest"]},
              "limit": {"type": "integer", "description": "How many bills to list (default 15)"}}),
    _declare("get_bill", "Everything about one bill: supplier, dates, items, totals, problems and what they "
             "could cost, and when to pay it.",
             {"bill": {"type": "string", "description": "Bill number like 12 or #12, or the invoice number"}}, ["bill"]),
    _declare("problems", "Open problems found by the checks (on bills not yet paid or rejected), with counts by "
             "kind and severity and the money at risk.",
             {"severity": {"type": "string", "enum": ["high", "medium", "low"]},
              "kind": {"type": "string", "enum": sorted(SEVERITY)}}),
    _declare("supplier_summary", "One supplier: details on file (tax number, bank account, payment terms), "
             "bills, total billed, unpaid, overdue, problems.",
             {"supplier": {"type": "string"}}, ["supplier"]),
    _declare("payment_plan", "What to pay and when: overdue first, early-payment discounts, then due dates; risky "
             "bills on hold. With cash, which bills that money covers and what must wait.",
             {"cash": {"type": "number", "description": "Money available to pay bills now, in RM"},
              "when": {"type": "string", "enum": ["Today", "This week", "Next week", "Later", "On hold", "any"]}}),
    _declare("spending", "Total billed (rejected bills left out), grouped by supplier or by month.",
             {"group_by": {"type": "string", "enum": ["supplier", "month"]},
              "date_from": {"type": "string"}, "date_to": {"type": "string"}}, ["group_by"]),
    _declare("set_status", "Change a bill's status. Only when the owner clearly asks.",
             {"bill": {"type": "string"}, "status": {"type": "string", "enum": ["to check", "approved", "rejected", "paid"]}},
             ["bill", "status"]),
]


class Assistant:
    """One conversation with the owner."""

    def __init__(self, today=None):
        self.today = today or date.today()
        self.turns = []    # earlier questions and final answers, as plain text
        self.last_turn = []  # the previous question's full exchange, tool calls included
        self.trace = []    # tools called for the last question, with results (for the tests and the screen)
        self.calls = []    # every Gemini request for the last question: model, result, seconds

    # ----- helpers -----
    def _bills(self):
        return store.bills()

    def _find_bill(self, text):
        text = str(text).strip().lstrip("#").strip()
        bills = self._bills()
        if text.isdigit():
            found = [b for b in bills if b["_id"] == int(text)]
            if found:
                return found[0]
        found = [b for b in bills if (b.get("invoice_number") or "").lower() == text.lower()]
        if len(found) > 1:
            raise ValueError("Several bills have invoice number " + text + ": "
                             + ", ".join(f"#{b['_id']} ({b.get('supplier_name')})" for b in found) + ". Ask which one.")
        if not found:
            raise ValueError(f"No bill matches '{text}'. Bills are numbered 1 to {len(bills)}.")
        return found[0]

    def _match_supplier(self, text):
        """Supplier names (as on the bills) matching the text."""
        names = sorted({b.get("supplier_name") or "" for b in self._bills()} - {""})
        want = simple_name(text)
        exact = [n for n in names if simple_name(n) == want]
        return exact or [n for n in names if want and want in simple_name(n)]

    def _row(self, bill, risk=None):
        row = {"bill": f"#{bill['_id']}", "supplier": bill.get("supplier_name"), "invoice": bill.get("invoice_number"),
               "invoice_date": bill.get("invoice_date"), "due_date": bill.get("due_date"),
               "total_rm": round(bill.get("total") or 0, 2), "status": bill["status"],
               "problems": [p["name"] for p in bill["problems"]]}
        if risk:
            row["money_at_risk_rm"] = risk
        return row

    # ----- tools -----
    def overview(self):
        bills = self._bills()
        numbers = dashboard.summary(bills, store.orders(), self.today)
        plan = payments.make_plan(bills, store.suppliers(), self.today)["summary"]
        return {"bills": numbers["bills"], "to_check": numbers["to_check"],
                "due_next_7_days_rm": numbers["due_week"], "due_next_7_days_bills": numbers["due_week_count"],
                "overdue_rm": numbers["overdue"], "overdue_bills": numbers["overdue_count"],
                "open_problems": numbers["open_problems"], "high_risk_problems": numbers["high_problems"],
                "money_protected_rm": numbers["protected"],
                "bills_needing_attention": [f"#{b['_id']}" for b in numbers["attention"]],
                "unpaid_total_rm": plan["to_pay"], "on_hold_rm": plan["on_hold"],
                "discounts_available_rm": plan["discounts_available"], "discounts_missed_rm": plan["discounts_missed"]}

    def find_bills(self, supplier="", status="any", due="any", has_problems=None, severity="", date_from="",
                   date_to="", sort="newest", limit=15):
        bills = self._bills()
        if supplier:
            names = self._match_supplier(supplier)
            if not names:
                return {"bills": [], "count": 0, "note": f"No supplier matches '{supplier}'."}
            bills = [b for b in bills if b.get("supplier_name") in names]
        if status == "open":
            bills = [b for b in bills if b["status"] in payments.OPEN]
        elif status and status != "any":
            bills = [b for b in bills if b["status"] == status]
        if due and due != "any":
            days = {"overdue": None, "next_7_days": 7, "next_30_days": 30}[due]
            def fits(b):
                d = dashboard.due_on(b)
                if d is None or b["status"] not in payments.OPEN:
                    return False
                return d < self.today if days is None else self.today <= d <= self.today + timedelta(days=days)
            bills = [b for b in bills if fits(b)]
        if has_problems is not None:
            bills = [b for b in bills if bool(b["problems"]) == bool(has_problems)]
        if severity:
            bills = [b for b in bills if any(p["severity"] == severity for p in b["problems"])]
        if date_from:
            bills = [b for b in bills if (b.get("invoice_date") or "") >= date_from]
        if date_to:
            bills = [b for b in bills if (b.get("invoice_date") or "9999") <= date_to]
        key = {"newest": lambda b: (b.get("invoice_date") or "", b["_id"]), "oldest": lambda b: (b.get("invoice_date") or "", b["_id"]),
               "largest": lambda b: b.get("total") or 0, "due_soonest": lambda b: b.get("due_date") or "9999"}[sort or "newest"]
        bills = sorted(bills, key=key, reverse=sort in ("newest", "largest", None, ""))
        limit = int(limit or 15)
        return {"count": len(bills), "total_rm": round(sum(b.get("total") or 0 for b in bills), 2),
                "showing": min(limit, len(bills)), "bills": [self._row(b) for b in bills[:limit]]}

    def get_bill(self, bill):
        found = self._find_bill(bill)
        orders, suppliers = store.orders(), store.suppliers()
        plan = payments.plan_bill(found, suppliers, self.today) if found["status"] in payments.OPEN else None
        result = self._row(found, dashboard.money_at_risk(found, orders) if found["problems"] else None)
        result.update({
            "registered_name": found.get("supplier_name"), "trading_name": found.get("trading_name"),
            "supplier_tin": found.get("supplier_tin"), "supplier_bank": found.get("supplier_bank"),
            "po_number": found.get("po_number"), "payment_terms": found.get("payment_terms"),
            "items": found.get("items", []), "subtotal_rm": found.get("subtotal"), "sst_rm": found.get("sst_amount"),
            "einvoice_uuid": found.get("einvoice_uuid"), "paid_on": found.get("paid_on") or None,
            "problems": [{"problem": p["name"], "severity": p["severity"], "details": p["message"]} for p in found["problems"]],
        })
        if plan:
            result["payment"] = {k: plan[k] for k in ("action", "pay_by", "pay", "reason", "days_overdue", "discount")}
        return result

    def problems(self, severity="", kind=""):
        orders = store.orders()
        rows, kinds, total_risk = [], {}, 0.0
        for bill in self._bills():
            if bill["status"] not in payments.OPEN or not bill["problems"]:
                continue
            picked = [p for p in bill["problems"] if (not severity or p["severity"] == severity) and (not kind or p["code"] == kind)]
            if not picked:
                continue
            risk = dashboard.money_at_risk(bill, orders)
            total_risk += risk
            for p in picked:
                kinds[p["name"]] = kinds.get(p["name"], 0) + 1
                rows.append({"bill": f"#{bill['_id']}", "supplier": bill.get("supplier_name"), "total_rm": bill.get("total"),
                             "severity": p["severity"], "problem": p["name"], "details": p["message"],
                             "bill_money_at_risk_rm": risk})
        rows.sort(key=lambda r: ("high", "medium", "low").index(r["severity"]))
        return {"open_problems": len(rows), "bills_affected": len({r["bill"] for r in rows}),
                "money_at_risk_rm": round(total_risk, 2), "by_kind": kinds, "problems": rows[:25]}

    def supplier_summary(self, supplier):
        names = self._match_supplier(supplier)
        if not names:
            on_file = [s["name"] for s in store.suppliers() if simple_name(supplier) in simple_name(s["name"])]
            if not on_file:
                return {"error": f"No supplier matches '{supplier}'. Suppliers with bills: "
                                 + ", ".join(sorted({b.get('supplier_name') for b in self._bills()}))}
            names = on_file
        if len(names) > 1:
            return {"error": "Several suppliers match: " + ", ".join(names) + ". Ask which one."}
        name = names[0]
        bills = [b for b in self._bills() if b.get("supplier_name") == name]
        record = next((s for s in store.suppliers() if simple_name(s["name"]) == simple_name(name)), None)
        open_bills = [b for b in bills if b["status"] in payments.OPEN]
        overdue = [b for b in open_bills if dashboard.due_on(b) and dashboard.due_on(b) < self.today]
        return {"supplier": name, "approved_supplier": record is not None,
                "tin": (record or {}).get("tin"), "bank_on_file": (record or {}).get("bank"),
                "payment_terms": (record or {}).get("terms"),
                "bills": len(bills), "total_billed_rm": round(sum(b.get("total") or 0 for b in bills if b["status"] != "rejected"), 2),
                "unpaid_rm": round(sum(b.get("total") or 0 for b in open_bills), 2), "unpaid_bills": len(open_bills),
                "overdue_rm": round(sum(b.get("total") or 0 for b in overdue), 2), "overdue_bills": len(overdue),
                "bills_with_problems": [self._row(b) for b in bills if b["problems"]],
                "latest_bills": [self._row(b) for b in sorted(bills, key=lambda b: b.get("invoice_date") or "")[-5:]]}

    def payment_plan(self, cash=None, when="any"):
        plan = payments.make_plan(self._bills(), store.suppliers(), self.today, cash)
        rows = [r for r in plan["rows"] if when in ("any", "", None) or r["when"] == when]
        keep = ("bill_id", "supplier", "invoice", "total", "pay", "action", "when", "pay_by", "reason", "fits_cash")
        summary = {k.replace("cash", "cash_rm") if k == "cash" else k: v for k, v in plan["summary"].items()}
        return {"summary": summary, "showing": min(len(rows), 20), "of": len(rows),
                "bills": [{("bill" if k == "bill_id" else k): (f"#{r[k]}" if k == "bill_id" else r[k]) for k in keep
                           if not (k == "fits_cash" and r[k] is None)} for r in rows[:20]]}

    def spending(self, group_by="supplier", date_from="", date_to=""):
        totals = {}
        for b in self._bills():
            day = b.get("invoice_date") or ""
            if b["status"] == "rejected" or (date_from and day < date_from) or (date_to and day > date_to):
                continue
            key = (b.get("supplier_name") or "Unknown") if group_by == "supplier" else (day[:7] or "no date")
            totals[key] = totals.get(key, 0) + (b.get("total") or 0)
        rows = sorted(({"name": k, "total_rm": round(v, 2)} for k, v in totals.items()),
                      key=(lambda r: -r["total_rm"]) if group_by == "supplier" else (lambda r: r["name"]))
        return {"group_by": group_by, "total_rm": round(sum(totals.values()), 2), "groups": rows}

    def set_status(self, bill, status):
        found = self._find_bill(bill)
        paid_on = self.today.isoformat() if status == "paid" else ""
        store.set_status(found["_id"], status, paid_on)
        return {"bill": f"#{found['_id']}", "supplier": found.get("supplier_name"), "old_status": found["status"],
                "new_status": status, "paid_on": paid_on or None}

    # ----- the conversation -----
    def ask(self, question, on_tool=None):
        """Answers one message, calling tools as Gemini asks for them."""
        system = SYSTEM.format(business=settings()["business_name"], today=f"{self.today:%A %d %B %Y} ({self.today})")
        self.trace, self.calls = [], []
        current = [{"role": "user", "parts": [{"text": question}]}]
        answer = self._answer(system, on_tool, current)  # if Gemini fails, the question is simply not kept
        if self.last_turn:
            self.turns.append(self.last_turn)
        self.last_turn = current
        return answer

    def _context(self):
        """Earlier turns, kept small: older ones as plain question and answer, the previous one in full
        (so a follow-up like "which of those is biggest?" can use what was just looked up)."""
        context = []
        for turn in self.turns[-(KEEP_TURNS - 1):]:
            context.append(turn[0])
            final = turn[-1]
            context.append({"role": "model", "parts": [{"text": text_of(final)}]})
        return context + self.last_turn

    def _answer(self, system, on_tool, current):
        for _ in range(MAX_TOOL_ROUNDS):
            try:
                reply = generate(self._context() + current, system, TOOLS, models=CHAT_MODELS,
                                 thinking=CHAT_THINKING, timeout=CHAT_TIMEOUT)
            finally:
                self.calls += gemini.last_calls
            current.append(reply)  # kept whole, including any hidden "thought signatures"
            calls = [p["functionCall"] for p in reply["parts"] if "functionCall" in p]
            if not calls:
                return text_of(reply).strip() or "Done."
            responses = []
            for call in calls:
                if on_tool:
                    on_tool(call["name"], call.get("args", {}))
                result = self.run_tool(call["name"], call.get("args", {}))
                self.trace.append({"name": call["name"], "args": call.get("args", {}), "result": result})
                response = {"name": call["name"], "response": result}
                if call.get("id"):
                    response["id"] = call["id"]  # newer models match each result to its call
                responses.append({"functionResponse": response})
            current.append({"role": "user", "parts": responses})
        current.append({"role": "model", "parts": [{"text": "Sorry, that took too many steps."}]})
        return "Sorry, that took too many steps. Could you ask in a simpler way?"

    def run_tool(self, name, args):
        try:
            if name not in {t["name"] for t in TOOLS}:
                raise ValueError(f"Unknown tool {name}")
            return json.loads(json.dumps(getattr(self, name)(**args), default=str))
        except (ValueError, KeyError, TypeError) as problem:
            return {"error": str(problem)}


TOOL_LABELS = {"overview": "Looking at the overview", "find_bills": "Searching the bills", "get_bill": "Opening the bill",
               "problems": "Checking the problems", "supplier_summary": "Looking up the supplier",
               "payment_plan": "Working out the payment plan", "spending": "Adding up the spending",
               "set_status": "Updating the bill"}
PROBLEM_NAMES = NAMES


def follow_ups(trace, asked=(), limit=3):
    """Next questions to suggest after an answer, made by plain code from what was just looked up
    (instant, no extra Gemini call). Never suggests changing a bill, and never repeats a question."""
    ideas = []
    for step in reversed(trace):  # the last lookup is usually what the answer was about
        name, args, result = step["name"], step["args"], step["result"]
        if not isinstance(result, dict) or "error" in result:
            continue
        if name == "payment_plan":
            summary = result.get("summary", {})
            if summary.get("on_hold_count"):
                ideas.append(f"Why are {summary['on_hold_count']} bills on hold?")
            if args.get("cash"):
                ideas.append("Which bills have to wait?")
            else:
                ideas.append("I have RM2,000 right now. What should I pay first?")
            if summary.get("discounts_missed"):
                ideas.append("Which early-payment discounts did we miss?")
            ideas.append("Which bills are overdue?")
        elif name == "get_bill":
            bill, supplier = result.get("bill", ""), result.get("supplier")
            codes = " ".join(p.get("problem", "") for p in result.get("problems", []))
            if result.get("problems"):
                ideas.append(f"Is it safe to pay bill {bill}?")
                if "Bank account" in codes:
                    ideas.append("What should I do about the changed bank account?")
                if "twice" in codes or "duplicate" in codes.lower():
                    ideas.append("Which bill is the original?")
            if supplier:
                ideas.append(f"Show me all bills from {supplier}")
            ideas.append("Which other bills have problems?")
        elif name == "find_bills":
            bills = result.get("bills", [])
            if bills:
                ideas.append(f"Tell me about bill {bills[0]['bill']}")
            if args.get("due") == "overdue":
                ideas.append("What should I pay first?")
            if not args.get("has_problems") and any(b.get("problems") for b in bills):
                ideas.append("Which of these have problems?")
            ideas.append("What's due in the next 7 days?")
        elif name == "problems":
            rows = result.get("problems", [])
            if rows:
                ideas.append(f"Why was bill {rows[0]['bill']} flagged?")
            ideas += ["How much money did the checks protect?", "Which bills are on hold?"]
        elif name == "supplier_summary":
            supplier = result.get("supplier", "")
            if result.get("bills_with_problems"):
                ideas.append(f"What's wrong with {supplier}'s bills?")
            if result.get("overdue_bills"):
                ideas.append(f"Which {supplier} bills are overdue?")
            ideas += [f"What bank account do we have on file for {supplier}?", "Who do we spend the most with?"]
        elif name == "spending":
            groups = result.get("groups", [])
            if args.get("group_by") == "supplier":
                if groups:
                    ideas.append(f"Tell me about {groups[0]['name']}")
                ideas.append("How much did we spend each month?")
            else:
                ideas.append("Who do we spend the most with?")
        elif name == "overview":
            if result.get("bills_needing_attention"):
                ideas.append(f"Why was bill {result['bills_needing_attention'][0]} flagged?")
            ideas += ["What should I pay this week?", "Which bills are overdue?"]
        elif name == "set_status":
            ideas += ["What should I pay this week?", "Which bills are still to check?"]
    ideas += ["What should I pay this week?", "Are there any duplicate invoices?", "How are we doing?"]
    seen = {q.strip().lower() for q in asked}
    picked = []
    for idea in ideas:
        if idea.lower() not in seen and idea not in picked:
            picked.append(idea)
    return picked[:limit]
