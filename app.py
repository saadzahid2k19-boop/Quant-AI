"""Quant AI: the app. Start it with "Start Quant AI.bat" (or: streamlit run app.py)."""
import html
import mimetypes
import time
from datetime import date

import pandas as pd
import streamlit as st

from quant import accuracy, dashboard, emails, evals, locate, payments, store
from quant.assistant import TOOL_LABELS, Assistant, follow_ups
from quant.config import INBOX, SAMPLE, gemini_key, settings
from quant.extract import is_cached, needs_gemini, read_cached
from quant.gemini import GeminiError, model_name

st.set_page_config(page_title="Quant AI", page_icon=":material/receipt_long:", layout="wide",
                   initial_sidebar_state="collapsed")
SEVERITIES = ("high", "medium", "low")
PAGES = ["Home", "Inbox", "Bills", "Problems", "Payments", "Assistant", "Accuracy"]
PAUSE = 7  # seconds between new Gemini readings: about 8 a minute, inside the free limit
WINE, ROSE, BLUSH, MUTED = "#7a1f3d", "#d0446a", "#f08aa5", "#5c3a47"

st.markdown("""<style>
.block-container {padding-top: 1.2rem; max-width: 1400px}
header[data-testid="stHeader"] {background: transparent}
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display: none}
.st-key-topbar {background: linear-gradient(90deg, #2c101b 0%, #1d0c13 100%); border: 1px solid #4a1a2c;
  border-radius: 16px; padding: 10px 18px; margin-bottom: 18px; box-shadow: 0 8px 24px rgba(0,0,0,.3)}
.st-key-topbar [data-testid="stHorizontalBlock"] {align-items: center}
.q-brand {display: flex; align-items: center; gap: 12px; white-space: nowrap; overflow: hidden}
.q-logo {width: 36px; height: 36px; border-radius: 10px; flex: none; display: grid; place-items: center;
  background: linear-gradient(135deg, #d0446a, #7a1f3d); color: #fff; font-weight: 800; font-size: 1.05rem}
.q-name {font-weight: 800; letter-spacing: .14em; font-size: .95rem; color: #fff}
.q-meta {font-size: .76rem; line-height: 1.25; color: #b8899a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap}
.st-key-nav [data-testid="stButtonGroup"] {display: flex; justify-content: flex-end}
.st-key-nav button {border-radius: 999px !important; padding: 4px 12px; transition: background .15s}
.q-badge {display: inline-block; font-size: .7rem; font-weight: 700; letter-spacing: .05em; text-transform: uppercase;
  padding: 1px 8px; border-radius: 999px; margin-right: 6px; vertical-align: 1px}
.q-badge.high {background: rgba(255,107,139,.16); color: #ff8fa8; border: 1px solid rgba(255,107,139,.45)}
.q-badge.medium {background: rgba(245,166,98,.14); color: #f5b98a; border: 1px solid rgba(245,166,98,.4)}
.q-badge.low {background: rgba(240,212,120,.12); color: #ecd48f; border: 1px solid rgba(240,212,120,.35)}
.q-badge.ok {background: rgba(143,227,184,.12); color: #8fe3b8; border: 1px solid rgba(143,227,184,.35)}
.stApp {background: radial-gradient(1100px 520px at 0% -10%, #3b1222 0%, rgba(20,10,14,0) 65%), #140a0e}
[data-testid="stSidebar"] {background: linear-gradient(180deg, #22101a 0%, #140a0e 100%); border-right: 1px solid #3a1624}
.q-hero {background: linear-gradient(135deg, #5e1631 0%, #2c0f1b 55%, #1a0a11 100%); border: 1px solid #6d2340;
  border-radius: 18px; padding: 22px 26px; margin-bottom: 18px; box-shadow: 0 12px 32px rgba(0,0,0,.35)}
.q-hero h1 {font-size: 1.65rem; margin: 0; padding: 0; color: #fff}
.q-hero p {margin: .35rem 0 0; color: #ebc8d4}
.q-cards {display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 20px}
@media (max-width: 900px) {.q-cards {grid-template-columns: repeat(2, minmax(0, 1fr))}}
.q-card {background: linear-gradient(160deg, #2b121d, #1b0c13); border: 1px solid #4a1a2c; border-radius: 14px;
  padding: 16px 18px; transition: transform .15s, border-color .15s, box-shadow .15s}
.q-card:hover {transform: translateY(-3px); border-color: #d0446a; box-shadow: 0 10px 26px rgba(208,68,106,.18)}
.q-label {font-size: .76rem; text-transform: uppercase; letter-spacing: .07em; color: #c9a1b0}
.q-value {font-size: 1.7rem; font-weight: 700; color: #fff; margin-top: 4px; font-variant-numeric: tabular-nums}
.q-sub {font-size: .85rem; color: #b8899a; margin-top: 2px}
.q-card.alert .q-value {color: #ff8fa8}
.q-card.good .q-value {color: #8fe3b8}
.q-feed {font-size: .9rem; line-height: 1.75; color: #ead7de}
[data-testid="stMetric"] {background: linear-gradient(160deg, #2b121d, #1b0c13); border: 1px solid #4a1a2c;
  border-radius: 14px; padding: 12px 16px; transition: border-color .15s, transform .15s}
[data-testid="stMetric"]:hover {border-color: #d0446a; transform: translateY(-2px)}
.stButton button {border-radius: 10px; transition: transform .12s, box-shadow .12s}
.stButton button:hover {transform: translateY(-1px); box-shadow: 0 6px 18px rgba(208,68,106,.25)}
[data-baseweb="tab-list"] {gap: 6px}
[data-baseweb="tab"] {border-radius: 10px 10px 0 0; padding: 8px 14px}
[data-baseweb="tab"]:hover {background: #2a121c}
[data-testid="stExpander"] details, [data-testid="stStatusWidget"] {border-color: #4a1a2c}
</style>""", unsafe_allow_html=True)


def money(amount):
    return f"RM{amount:,.2f}"


def cards(items):
    """A row of KPI cards: (label, value, small print, style) where style is '', 'alert' or 'good'."""
    st.markdown('<div class="q-cards">' + "".join(
        f'<div class="q-card {style}"><div class="q-label">{html.escape(label)}</div><div class="q-value">'
        f'{html.escape(value)}</div><div class="q-sub">{html.escape(sub)}</div></div>'
        for label, value, sub, style in items) + "</div>", unsafe_allow_html=True)


def badge(severity):
    """A small coloured label: HIGH, MEDIUM, LOW or OK."""
    return f'<span class="q-badge {severity}">{severity}</span>'


def worst_of(problems):
    return next((s for s in SEVERITIES if any(p["severity"] == s for p in problems)), "ok")


def show_problems(problems):
    if not problems:
        st.success("No problems found")
    for p in sorted(problems, key=lambda p: SEVERITIES.index(p["severity"])):
        st.markdown(f"{badge(p['severity'])} **{p['name']}**: {html.escape(p['message'])}", unsafe_allow_html=True)


def show_fields(doc):
    left, right = st.columns(2)
    trading = f" ({doc['trading_name']})" if doc.get("trading_name") else ""
    left.markdown(f"**Supplier:** {doc.get('supplier_name') or '-'}{trading}  \n**TIN:** {doc.get('supplier_tin') or '-'}  \n"
                  f"**SST no:** {doc.get('supplier_sst_no') or '-'}  \n**Bank:** {doc.get('supplier_bank') or '-'}")
    right.markdown(f"**Invoice:** {doc.get('invoice_number') or '-'}  \n**Date:** {doc.get('invoice_date') or '-'}  \n"
                   f"**Due:** {doc.get('due_date') or '-'}  \n**PO:** {doc.get('po_number') or '-'}")
    if doc.get("items"):
        st.dataframe(pd.DataFrame(doc["items"]), hide_index=True, width="stretch", column_config={
            "description": "Item", "quantity": "Qty",
            "unit_price": st.column_config.NumberColumn("Unit price (RM)", format="%.2f"),
            "amount": st.column_config.NumberColumn("Amount (RM)", format="%.2f")})
    st.markdown(f"Subtotal **{money(doc.get('subtotal') or 0)}** · SST **{money(doc.get('sst_amount') or 0)}** · "
                f"Total **{money(doc.get('total') or 0)}**  \ne-Invoice UUID: {doc.get('einvoice_uuid') or '-'} · "
                f"QR code: {'yes' if doc.get('has_qr_code') else 'no'}")


def read_live(data, name, mime, box):
    """Reads and files one document, writing each step into a status box as it happens."""
    fresh = needs_gemini(data)
    box.markdown(f"**1 · Reading** with Gemini ({model_name()})…" if fresh else
                 "**1 · Reading:** read before, using the saved reading (no Gemini call needed)")
    started = time.time()
    doc = read_cached(data, mime)
    box.markdown(f"**2 · Read** in {time.time() - started:.1f}s: {doc.get('supplier_name') or 'unknown supplier'} · "
                 f"invoice {doc.get('invoice_number') or '-'} · {money(doc.get('total') or 0)} · "
                 f"{len(doc.get('items', []))} lines")
    box.markdown(f"**3 · Checking** against {len(store.suppliers())} approved suppliers, {len(store.orders())} "
                 f"purchase orders and {len(store.bills())} earlier bills…")
    bill_id, problems = store.add_bill(doc, name, data)
    if problems:
        box.markdown(f"**4 · Found** {len(problems)} problem{'s' * (len(problems) > 1)}: " + " ".join(
            f"{badge(p['severity'])}{html.escape(p['name'])}" for p in problems), unsafe_allow_html=True)
    else:
        box.markdown(f"**4 · Found** {badge('ok')}no problems", unsafe_allow_html=True)
    box.markdown(f"**5 · Filed** as bill #{bill_id}")
    return doc, bill_id, problems, fresh


def label_for(bill_id, doc, problems):
    """Plain-text one-liner (status box titles can't hold coloured labels)."""
    worst = worst_of(problems)
    return (f"Bill #{bill_id}: {doc.get('supplier_name') or '?'} · {money(doc.get('total') or 0)} · "
            + (f"{len(problems)} problem{'s' * (len(problems) > 1)} (worst: {worst})" if problems else "no problems"))


def load_sample_live():
    """Reads all 36 sample invoices, showing each step live, with running totals."""
    if not (SAMPLE / "truth.json").exists():
        st.error("Run setup.bat first: it makes the sample business.")
        return
    store.load_sample_records()
    store.clear_bills()
    files = sorted(SAMPLE.glob("invoice_*.jpg"))
    with st.container(border=True):
        st.markdown("#### Reading the sample business")
        st.caption("New invoices are paced about 7 seconds apart to stay inside Gemini's free limit. Ones read "
                   "before come back instantly.")
        bar = st.progress(0.0, "Starting…")
        tally = st.empty()
        current, waiting = st.empty(), st.empty()
        st.markdown("**Filed so far** (newest first)")
        feed = st.empty()
        lines, caught, protected = [], 0, 0.0
        orders = store.orders()
        for n, path in enumerate(files, start=1):
            data = path.read_bytes()
            result = None
            for attempt in range(4):
                with current.container():
                    with st.status(f"Invoice {n} of {len(files)}: {path.name}", expanded=True) as box:
                        try:
                            result = read_live(data, path.name, "image/jpeg", box)
                            box.update(label=label_for(result[1], result[0], result[2]), state="complete")
                        except GeminiError as problem:
                            box.markdown(f"**Error:** {problem}")
                            box.update(label=f"{path.name}: Gemini didn't answer", state="error")
                            if attempt == 3 or not any(w in str(problem) for w in ("limit", "busy", "reach")):
                                st.error(f"Stopped at {path.name}. Click the button again later to carry on: "
                                         "invoices already read are remembered.")
                                return
                if result:
                    break
                for left in range(60, 0, -1):  # a visible countdown instead of a frozen screen
                    waiting.info(f"Gemini's per-minute limit reached (or the connection dropped). Carrying on in "
                                 f"{left}s… ({n - 1} of {len(files)} done)")
                    time.sleep(1)
                waiting.empty()
            doc, bill_id, problems, fresh = result
            bill = next(b for b in store.bills() if b["_id"] == bill_id)
            caught += len(problems)
            protected += dashboard.money_at_risk(bill, orders) if problems else 0
            lines.insert(0, badge(worst_of(problems)) + html.escape(label_for(bill_id, doc, problems)))
            feed.markdown('<div class="q-feed">' + "<br>".join(lines[:8]) + "</div>", unsafe_allow_html=True)
            with tally.container():
                cards([("Bills filed", f"{n} / {len(files)}", path.name, ""),
                       ("Problems caught", str(caught), "so far", "alert" if caught else ""),
                       ("Money protected", money(protected), "would have been lost", "good"),
                       ("Gemini readings", "new" if fresh else "saved", "this invoice", "")])
            bar.progress(n / len(files), f"Read {n} of {len(files)}")
            if fresh and n < len(files):
                time.sleep(PAUSE)  # stay inside the free per-minute limit
    st.session_state["just_loaded"] = True
    st.rerun()


def bar_chart(rows, x, y, colors=None, horizontal=False, sort=None):
    """A small Vega-Lite bar chart in the burgundy theme."""
    value, category = (x, y) if horizontal else (y, x)
    encoding = {
        category[0]: {"field": category[1], "type": "nominal", "title": None,
                      "sort": sort or ("-x" if horizontal else None), "axis": {"labelAngle": 0, "labelLimit": 220}},
        value[0]: {"field": value[1], "type": "quantitative", "title": "RM", "axis": {"format": ",.0f"}},
        "tooltip": [{"field": category[1], "title": " "}, {"field": value[1], "format": ",.2f", "title": "RM"}],
    }
    if colors:
        encoding["color"] = {"field": category[1], "type": "nominal", "legend": None,
                             "scale": {"domain": [r[category[1]] for r in rows], "range": colors}}
    st.vega_lite_chart({"data": {"values": rows}, "height": 260, "width": "container",
                        "mark": {"type": "bar", "cornerRadiusEnd": 5, "color": ROSE}, "encoding": encoding})


# ---------- top bar: brand, business and model on the left, pages on the right ----------
if st.session_state.get("nav") not in PAGES:  # first visit, or the current page's pill was clicked again
    st.session_state["nav"] = st.session_state.get("page", "Home")
with st.container(key="topbar"):
    brand, nav, action = st.columns([2.5, 6.2, 1.2])
    model = model_name() if gemini_key() else "no Gemini key yet"
    brand.markdown(f'<div class="q-brand"><div class="q-logo">Q</div><div><div class="q-name">QUANT AI</div>'
                   f'<div class="q-meta">{html.escape(settings()["business_name"])}</div>'
                   f'<div class="q-meta">{html.escape(model)}</div>'
                   f'</div></div>', unsafe_allow_html=True)
    with nav:
        st.session_state["page"] = st.segmented_control("Page", PAGES, key="nav", label_visibility="collapsed")
    if action.button("Load sample", width="stretch", type="primary",
                     help="The sample business: 8 made-up suppliers, 32 purchase orders and 36 invoice images, some "
                          "with problems planted on purpose. Loads the suppliers and orders, empties the bills, then "
                          "reads all 36 invoices with Gemini. About 5 minutes the first time (it paces itself for "
                          "Gemini's free limit); instant after that"):
        st.session_state["load_sample"] = True
page = st.session_state["page"]

if not gemini_key():
    st.warning("Add your free Gemini API key to config.json (\"gemini_api_key\") and restart. Quant uses Gemini to "
               "read invoices and receipts.")

# First visit with no bills (e.g. the online demo): if every sample invoice has a saved reading, load the sample
# business straight away (no Gemini calls), so visitors land on a full dashboard instead of an empty one
if (not st.session_state.get("auto_loaded") and not store.bills() and (SAMPLE / "truth.json").exists()
        and all(is_cached(p.read_bytes()) for p in SAMPLE.glob("invoice_*.jpg"))):
    st.session_state.update(auto_loaded=True, load_sample=True)
if st.session_state.pop("load_sample", False):
    load_sample_live()
if st.session_state.pop("just_loaded", False):
    st.toast("Sample business loaded: 36 bills read and checked")

all_bills = store.bills()
orders = store.orders()
table = store.bills_table()
numbers = dashboard.summary(all_bills, orders)

# ---------- Home ----------
if page == "Home":
    today = date.today()
    part = "morning" if time.localtime().tm_hour < 12 else "afternoon" if time.localtime().tm_hour < 18 else "evening"
    if not all_bills:
        st.markdown(f'<div class="q-hero"><h1>Good {part}</h1><p>{today:%A %d %B %Y}</p><p>No bills yet. Drop invoices or receipts in the <b>Inbox</b>, or load '
                    f'the sample business to see Quant catch problems.</p></div>', unsafe_allow_html=True)
        if st.button("Load the sample business", type="primary"):
            st.session_state["load_sample"] = True
            st.rerun()
    else:
        to_do = len(numbers["attention"])
        headline = (f"<b>{to_do} bill{'s' * (to_do != 1)}</b> need{'s' * (to_do == 1)} a look before paying"
                    if to_do else "Every bill with a problem has been dealt with")
        st.markdown(f'<div class="q-hero"><h1>Good {part}</h1><p>{today:%A %d %B %Y}</p><p>{headline} · <b>{money(numbers["due_week"])}</b> due in the next 7 '
                    f'days</p></div>', unsafe_allow_html=True)
        cards([
            ("Due in 7 days", money(numbers["due_week"]), f"{numbers['due_week_count']} bills", ""),
            ("Overdue", money(numbers["overdue"]), f"{numbers['overdue_count']} bills past their due date",
             "alert" if numbers["overdue_count"] else ""),
            ("Open problems", str(numbers["open_problems"]), f"{numbers['high_problems']} high risk",
             "alert" if numbers["high_problems"] else ""),
            ("Money protected", money(numbers["protected"]), "would have been lost without the checks", "good"),
        ])
        left, right = st.columns(2)
        with left:
            st.markdown("**When unpaid money is due**")
            due = [{"when": k, "amount": v} for k, v in dashboard.upcoming(all_bills)]
            bar_chart(due, ("x", "when"), ("y", "amount"), sort=dashboard.BUCKETS,
                      colors=["#ff6b8b", ROSE, "#b03358", WINE, MUTED, "#4a3038"])
        with right:
            st.markdown("**Spending by supplier**")
            spend = [{"supplier": k, "amount": v} for k, v in dashboard.spending_by_supplier(all_bills)[:8]]
            bar_chart(spend, ("x", "amount"), ("y", "supplier"), horizontal=True)

        st.markdown("#### Needs attention")
        if not numbers["attention"]:
            st.success("Nothing waiting. Every bill with a problem has been approved, rejected or paid.")
        for bill in numbers["attention"][:5]:
            worst = min(bill["problems"], key=lambda p: ["high", "medium", "low"].index(p["severity"]))
            risk = numbers["protected_by_bill"][bill["_id"]]
            with st.container(border=True):
                info, actions = st.columns([4, 1.4])
                with info:
                    st.markdown(f"{badge(worst['severity'])} **Bill #{bill['_id']}: "
                                f"{bill.get('supplier_name') or '?'}** · {bill.get('invoice_number') or '-'} · "
                                f"{money(bill.get('total') or 0)}" + (f" · **{money(risk)} at risk**" if risk else ""),
                                unsafe_allow_html=True)
                    for p in bill["problems"]:
                        st.caption(f"{badge(p['severity'])}{p['name']}: {html.escape(p['message'])}", unsafe_allow_html=True)
                with actions:
                    if st.button("Reject", key=f"home_no{bill['_id']}", width="stretch"):
                        store.set_status(bill["_id"], "rejected")
                        st.toast(f"Bill #{bill['_id']} rejected")
                        st.rerun()
                    if st.button("Approve anyway", key=f"home_ok{bill['_id']}", width="stretch"):
                        store.set_status(bill["_id"], "approved")
                        st.toast(f"Bill #{bill['_id']} approved")
                        st.rerun()
        if len(numbers["attention"]) > 5:
            st.caption(f"…and {len(numbers['attention']) - 5} more in the Problems tab.")

        st.markdown("#### Latest bills")
        latest = table.sort_values("id", ascending=False).head(6).drop(columns=["file"])
        st.dataframe(latest, hide_index=True, width="stretch", column_config={
            "id": "#", "total": st.column_config.NumberColumn("Total (RM)", format="%.2f"),
            "problems": st.column_config.NumberColumn("Problems", format="%d"), "worst": "Worst"})

# ---------- Inbox: add a bill ----------
if page == "Inbox":
    st.subheader("Add a bill")
    st.caption("Upload invoices or receipts (photos or PDFs), or take a photo. Quant reads each one, checks it "
               "against your suppliers, purchase orders and earlier bills, and files it. You'll see every step live.")
    upload, camera = st.columns([3, 2])
    files = upload.file_uploader("Invoices or receipts", type=["jpg", "jpeg", "png", "pdf", "webp"],
                                 accept_multiple_files=True)
    # The camera only switches on when ticked, so the browser doesn't ask for webcam access otherwise
    photo = camera.camera_input("Take a photo") if camera.toggle("Use camera", help="Photograph a bill with your "
                                                                 "webcam. Your browser will ask for permission.") else None
    incoming = [(f.name, f.getvalue(), f.type or mimetypes.guess_type(f.name)[0]) for f in files or []]
    if photo is not None:
        incoming.append((f"photo_{int(time.time())}.jpg", photo.getvalue(), "image/jpeg"))
    if incoming and st.button(f"Read {len(incoming)} document{'s' * (len(incoming) > 1)}", type="primary"):
        INBOX.mkdir(parents=True, exist_ok=True)
        bar = st.progress(0.0) if len(incoming) > 1 else None
        for n, (name, data, mime) in enumerate(incoming, start=1):
            (INBOX / name).write_bytes(data)
            with st.status(f"Reading {name}…", expanded=True) as box:
                try:
                    doc, bill_id, problems, fresh = read_live(data, name, mime, box)
                except GeminiError as problem:
                    box.markdown(f"**Error:** {problem}")
                    box.update(label=f"{name}: couldn't read it", state="error")
                    continue
                box.update(label=label_for(bill_id, doc, problems), state="complete", expanded=False)
            doc = next(b for b in store.bills() if b["_id"] == bill_id)
            with st.container(border=True):
                st.markdown(f"#### Bill #{bill_id}: {doc.get('supplier_name') or name}")
                image, details = st.columns([2, 3])
                if mime and mime.startswith("image"):
                    image.image(data, width="stretch")
                with details:
                    show_fields(doc)
                    show_problems(problems)
            if bar:
                bar.progress(n / len(incoming), f"{n} of {len(incoming)} read")
            if fresh and n < len(incoming):
                time.sleep(PAUSE)
        st.toast("Done. Your Home screen is updated")

# ---------- Bills ----------
if page == "Bills":
    st.subheader("Bills")
    if table.empty:
        st.info("No bills yet. Add some in the Inbox, or click \"Load sample\" at the top right.")
    else:
        a, b, c, d = st.columns(4)
        a.metric("Bills", len(table))
        b.metric("Total", money(table["total"].sum()))
        c.metric("With problems", int((table["problems"] > 0).sum()))
        d.metric("Still to check", int((table["status"] == "to check").sum()))
        status = st.multiselect("Status", ["to check", "approved", "rejected", "paid"],
                                default=["to check", "approved", "rejected", "paid"])
        shown = table[table["status"].isin(status)]
        st.dataframe(shown.drop(columns=["file"]), hide_index=True, width="stretch", column_config={
            "id": "#", "total": st.column_config.NumberColumn("Total (RM)", format="%.2f"),
            "problems": st.column_config.NumberColumn("Problems", format="%d"),
            "worst": "Worst"})
        pick = st.selectbox("Open a bill", shown["id"], format_func=lambda i: f"#{i}: " + " · ".join(
            str(v) for v in table.loc[table["id"] == i, ["supplier", "invoice", "total"]].iloc[0]))
        if pick is not None:
            bill = next(b for b in all_bills if b["_id"] == pick)
            image, details = st.columns([2, 3])
            path = next((folder / bill["_file"] for folder in (SAMPLE, INBOX)
                         if bill["_file"] and (folder / bill["_file"]).exists()), None)
            with image:
                if path and not path.suffix.lower() == ".pdf":
                    data = path.read_bytes()
                    where = st.toggle("Show where each field was read", key=f"where{pick}",
                                      help="Gemini marks where it found each value on the invoice, so you can check "
                                           "it at a glance. One Gemini call per bill, the first time only.")
                    boxes = {}
                    if where:
                        try:
                            if locate.is_cached(data):
                                boxes = locate.locate(data, mimetypes.guess_type(path.name)[0] or "image/jpeg", bill)
                            else:
                                with st.spinner("Finding each value on the invoice…"):
                                    boxes = locate.locate(data, mimetypes.guess_type(path.name)[0] or "image/jpeg", bill)
                        except GeminiError as problem:
                            st.warning(str(problem))
                    if boxes:
                        worst = sorted(bill["problems"], key=lambda p: SEVERITIES.index(p["severity"]))
                        first = next((locate.PROBLEM_FIELD[p["code"]] for p in worst
                                      if locate.PROBLEM_FIELD.get(p["code"]) in boxes), None)
                        options = [f for f in locate.FIELDS if f in boxes]
                        field = st.pills("Highlight", options, format_func=locate.FIELDS.get, key=f"field{pick}",
                                         default=first or ("total" if "total" in boxes else options[0]))
                        st.image(locate.draw(data, boxes, field), width="stretch")
                        missing = [locate.FIELDS[f] for f in locate.wanted_values(bill) if f not in boxes]
                        if missing:
                            st.caption("Not found on the page: " + ", ".join(missing))
                    else:
                        st.image(data, width="stretch")
            with details:
                show_fields(bill)
                show_problems(bill["problems"])
                if bill["problems"]:
                    drafts = st.session_state.setdefault("drafts", {})
                    if st.button("Write it again" if pick in drafts else "Draft email to supplier", key=f"draft{pick}",
                                 type="secondary" if pick in drafts else "primary",
                                 help="Quant writes the email asking the supplier to fix these problems. You check "
                                      "and edit it before sending."):
                        try:
                            with st.spinner("Writing the email…"):
                                drafts[pick] = emails.draft(bill, store.suppliers(), orders, all_bills)
                            st.session_state.pop(f"subject{pick}", None)
                            st.session_state.pop(f"body{pick}", None)
                        except GeminiError as problem:
                            st.error(str(problem))
                    if pick in drafts:
                        email = drafts[pick]
                        with st.container(border=True):
                            subject = st.text_input("Subject", value=email["subject"], key=f"subject{pick}")
                            body = st.text_area("Email (edit anything before sending)", value=email["body"],
                                                height=300, key=f"body{pick}")
                            if email["check"]:
                                st.warning("Check these numbers before sending, they don't match the bill: "
                                           + ", ".join(email["check"]))
                            else:
                                st.caption("Checked: every number in this draft matches the bill.")
                            st.link_button("Open in email app", emails.mailto(subject, body))
                            if any(p["code"] == "BANK_CHANGED" for p in bill["problems"]):
                                st.caption("Send it to the supplier's email address you already have, not one printed "
                                           "on this invoice, and phone them on a number you already have.")
                st.markdown(f"**Status:** {bill['status']}" + (f" (paid {bill['paid_on']})" if bill["paid_on"] else ""))
                x, y, z = st.columns(3)
                if x.button("Approve", key=f"ok{pick}", width="stretch"):
                    store.set_status(pick, "approved")
                    st.rerun()
                if y.button("Reject", key=f"no{pick}", width="stretch"):
                    store.set_status(pick, "rejected")
                    st.rerun()
                if z.button("Mark paid", key=f"paid{pick}", width="stretch"):
                    store.set_status(pick, "paid", pd.Timestamp.today().date().isoformat())
                    st.rerun()

# ---------- Problems ----------
if page == "Problems":
    st.subheader("Problems found")
    everything = [(b, p) for b in all_bills for p in b["problems"] if b["status"] in ("to check", "approved")]
    if not everything:
        st.success("No open problems.")
    else:
        counts = pd.Series([p["severity"] for _, p in everything]).value_counts()
        a, b, c, d = st.columns(4)
        a.metric("High", int(counts.get("high", 0)), help="Duplicates, changed bank accounts, unknown suppliers")
        b.metric("Medium", int(counts.get("medium", 0)), help="Prices or quantities above the order, maths errors")
        c.metric("Low", int(counts.get("low", 0)), help="Missing purchase order or e-Invoice details")
        d.metric("Money at risk", money(numbers["protected"]),
                 help="What these problems would have cost if the bills were paid without checking")
        kinds = sorted({p["name"] for _, p in everything})
        pick = st.multiselect("Kinds of problem", kinds, default=kinds)
        rows = [{"severity": p["severity"].title(), "bill": f"#{b['_id']}", "supplier": b.get("supplier_name"),
                 "invoice": b.get("invoice_number"), "total": b.get("total"),
                 "at risk": numbers["protected_by_bill"].get(b["_id"], 0.0), "problem": p["name"],
                 "details": p["message"]} for b, p in everything if p["name"] in pick]
        rows.sort(key=lambda r: SEVERITIES.index(r["severity"].lower()))
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
            "severity": "Severity", "total": st.column_config.NumberColumn("Total (RM)", format="%.2f"),
            "at risk": st.column_config.NumberColumn("At risk (RM)", format="%.2f")})

# ---------- Payments ----------
if page == "Payments":
    st.subheader("Payment plan")
    st.caption("Overdue bills first, then bills with an early-payment discount, then everything else on its due "
               "date (paying on the day keeps the cash in the business longer). Bills with a serious problem wait "
               "until someone checks them.")
    if not all_bills:
        st.info("No bills yet. Add some in the Inbox, or click \"Load sample\" at the top right.")
    else:
        cash_col, note_col = st.columns([1.2, 3])
        cash = cash_col.number_input("Cash available now (RM)", min_value=0.0, value=0.0, step=500.0, format="%.2f",
                                     help="How much money you can spend on bills right now. Leave at 0 for no limit.")
        plan = payments.make_plan(all_bills, store.suppliers(), cash=cash or None)
        summ = plan["summary"]
        with note_col:
            if cash:
                if summ["cash_short"]:
                    st.warning(f"{money(cash)} covers **{summ['cash_covers_count']} of {summ['to_pay_count']}** bills "
                               f"({money(summ['cash_covers'])}). You'd need **{money(summ['cash_short'])}** more to pay "
                               f"everything; {summ['must_wait_count']} bills have to wait.")
                else:
                    st.success(f"{money(cash)} covers every payable bill, with {money(summ['cash_left'])} left over.")
            else:
                st.caption("Tip: type how much cash you have, and the plan shows which bills it covers first.")
        discount = (("Discounts available", money(summ["discounts_available"]), "if paid early", "good")
                    if summ["discounts_available"] else
                    ("Discounts missed", money(summ["discounts_missed"]), "early-payment discounts that expired",
                     "alert" if summ["discounts_missed"] else ""))
        cards([("Pay now", money(summ["pay_now"]), f"{summ['pay_now_count']} bills overdue or due today",
                "alert" if summ["pay_now_count"] else ""),
               ("Later this week", money(summ["this_week"]), "due in the next 7 days", ""),
               ("On hold", money(summ["on_hold"]), f"{summ['on_hold_count']} bills to check before paying",
                "alert" if summ["on_hold_count"] else ""),
               discount])
        buckets = ["Today", "This week", "Next week", "Later", "On hold"]
        amounts = [{"when": b, "amount": round(sum(r["pay"] for r in plan["rows"] if r["when"] == b), 2)} for b in buckets]
        bar_chart(amounts, ("x", "when"), ("y", "amount"), sort=buckets,
                  colors=["#ff6b8b", ROSE, "#b03358", WINE, MUTED])
        show = st.segmented_control("Show", ["All"] + buckets, key="pay_when", default="All")
        rows = [r for r in plan["rows"] if show in (None, "All") or r["when"] == show]
        table_rows = [{"#": r["bill_id"], "when": r["when"], "action": r["action"], "supplier": r["supplier"],
                       "invoice": r["invoice"], "due": r["due_date"], "pay": r["pay"],
                       **({"cash covers": "yes" if r["fits_cash"] else "no" if r["fits_cash"] is False else ""}
                          if cash else {}),
                       "why": r["reason"]} for r in rows]
        st.dataframe(pd.DataFrame(table_rows), hide_index=True, width="stretch", column_config={
            "pay": st.column_config.NumberColumn("Pay (RM)", format="%.2f"), "why": st.column_config.TextColumn(
                "Why", width="large")})
        payable = [r for r in plan["rows"] if r["action"] != "On hold"]
        pick, go = st.columns([4, 1])
        chosen = pick.multiselect("Record payments", [r["bill_id"] for r in payable], placeholder="Pick bills you've paid",
                                  format_func=lambda i: next(f"#{r['bill_id']} {r['supplier']} · {money(r['pay'])}"
                                                             for r in payable if r["bill_id"] == i))
        if go.button("Mark as paid", type="primary", width="stretch", disabled=not chosen):
            for bill_id in chosen:
                store.set_status(bill_id, "paid", date.today().isoformat())
            st.toast(f"{len(chosen)} bill{'s' * (len(chosen) > 1)} marked as paid")
            st.rerun()
        st.caption("Bills on hold: open them in Bills (or use Approve anyway on Home) once checked, and they join "
                   "the plan.")

# ---------- Assistant ----------
if page == "Assistant":
    if "assistant" not in st.session_state:
        st.session_state.update(assistant=Assistant(), chat=[], chat_round=0)
    helper, chat = st.session_state["assistant"], st.session_state["chat"]
    head, reset = st.columns([5, 1])
    head.subheader("Ask Quant")
    head.caption("Ask about your bills, suppliers, problems and payments. Every number comes from your own bills: "
                 "Gemini looks them up with tools instead of guessing.")
    if reset.button("New chat", width="stretch"):
        st.session_state.update(assistant=Assistant(), chat=[], chat_round=st.session_state["chat_round"] + 1)
        st.rerun()

    def ask_later(key):
        """Runs the moment a question is sent, before the page redraws: the question is saved first, so it
        always shows in the chat and is never lost, even if the page redraws more than once."""
        text = str(st.session_state.get(key) or "").strip()
        if text:
            st.session_state["pending"] = text

    pending = st.session_state.pop("pending", None)
    if pending:
        chat.append({"role": "user", "text": pending})
    if not chat:
        first = numbers["attention"][0]["_id"] if numbers["attention"] else None
        ideas = ["What should I pay this week?", "Which bills should I check before paying?",
                 *([f"Why was bill #{first} flagged?"] if first else []),
                 "I have RM5,000 right now. What should I pay first?", "How much have we spent with each supplier?",
                 "Are there any duplicate invoices?"]
        idea_key = f"ideas{st.session_state['chat_round']}"
        st.pills("Try asking", ideas, key=idea_key, on_change=ask_later, args=(idea_key,))
    def show_next(ideas, index):
        """Suggested follow-up questions under the latest answer: click one to ask it."""
        if ideas:
            key = f"next{st.session_state['chat_round']}_{index}"
            st.pills("Ask next", ideas, key=key, on_change=ask_later, args=(key,))

    for n, message in enumerate(chat):
        with st.chat_message(message["role"], avatar=":material/person:" if message["role"] == "user"
                             else ":material/receipt_long:"):
            st.markdown(message["text"])
            if message.get("tools") or message.get("seconds"):
                st.caption(" · ".join(filter(None, ["Looked up: " + ", ".join(message["tools"]) if message.get("tools")
                                                    else "", f"{message['seconds']:.1f} s" if message.get("seconds") else ""])))
            if n == len(chat) - 1 and not pending:
                show_next(message.get("ideas"), n)
    # Locked while Quant is answering, so a second question can't interrupt the first
    st.chat_input("Ask about your bills, suppliers or payments", key="chat_box", submit_mode="disable",
                  on_submit=ask_later, args=("chat_box",))
    question = pending
    if question:
        with st.chat_message("assistant", avatar=":material/receipt_long:"):
            steps = st.status("Thinking…", expanded=False)

            def on_tool(name, args):
                steps.update(label=TOOL_LABELS.get(name, name) + "…")
                steps.markdown(f"**{TOOL_LABELS.get(name, name)}** "
                               + (f"`{', '.join(f'{k}={v}' for k, v in args.items())}`" if args else ""))
            started = time.time()
            try:
                answer = helper.ask(question, on_tool=on_tool)
                used = list(dict.fromkeys(TOOL_LABELS.get(t["name"], t["name"]).lower() for t in helper.trace))
                took = time.time() - started
                steps.update(label=("Looked up: " + ", ".join(used) if used else "Answered") + f" · {took:.1f} s",
                             state="complete")
            except GeminiError as problem:
                answer, used, took = f"Sorry, I couldn't answer that: {problem}", [], time.time() - started
                steps.update(label=f"Gemini didn't answer · {took:.1f} s", state="error")
            for call in helper.calls:  # where the time went, for when Gemini is slow or busy
                steps.markdown(f"Gemini ({call['model']}): {call['result']}, {call['seconds']:.1f} s")
            st.markdown(answer)
            ideas = [] if answer.startswith("Sorry, I couldn't") else \
                follow_ups(helper.trace, [m["text"] for m in chat if m["role"] == "user"])
            show_next(ideas, len(chat))  # this answer's place in the chat
        chat.append({"role": "assistant", "text": answer, "tools": used, "seconds": took, "ideas": ideas})
        if any(t["name"] == "set_status" for t in helper.trace):
            st.rerun()  # a bill changed: refresh the numbers everywhere

# ---------- Accuracy ----------
if page == "Accuracy":
    st.subheader("How accurately does Quant read?")
    result = accuracy.load()
    if result is None:
        st.info("Not measured yet. Double-click \"Run accuracy test.bat\" in the Quant-AI folder (about 15 minutes "
                "the first time, because it paces itself for Gemini's free limit).")
    else:
        st.caption(f"Measured {result['date']} with {result['model']}.")
        inv = result["invoices"]["summary"]
        st.markdown("**The 36 sample invoices**: every field is known, and so are the 18 planted problems")
        a, b, c, d = st.columns(4)
        a.metric("Fields read right", f"{inv['fields_right']:.1%}")
        b.metric("Invoices read perfectly", f"{inv['invoices_perfect']:.0%}")
        c.metric("Planted problems caught", f"{inv['problems_caught']} of {inv['problems_planted']}")
        d.metric("False alarms", inv["false_alarms"])
        st.caption(f"Scanned invoices: {inv['fields_right_scans']:.1%} of fields right. Invoices that look "
                   f"photographed: {inv['fields_right_photos']:.1%}.")
        by_field = pd.Series(result["invoices"]["by_field"]).sort_values() * 100
        st.bar_chart(by_field.rename("% right"), horizontal=True, color=ROSE, x_label="% read right", y_label="")
        if result["receipts"]:
            rec = result["receipts"]["summary"]
            st.markdown(f"**Real Malaysian shop receipts (SROIE, {result['receipts']['receipts']} receipts)**: "
                        "a field counts only if it matches exactly, ignoring spaces, punctuation and case")
            a, b, c, d, e = st.columns(5)
            for col, field in zip((a, b, c, d), ("company", "address", "date", "total")):
                col.metric(field.title(), f"{rec[field]:.0%}")
            e.metric("All four right", f"{rec['all_four']:.0%}")
            st.caption(f"Company counts if either the registered company or the brand matches: SROIE's answer is "
                       f"sometimes one (\"SANYU STATIONERY SHOP\"), sometimes the other (\"...SDN BHD\"). Registered "
                       f"name only: {rec.get('company_registered_only', rec['company']):.0%}. Addresses are long and "
                       f"printed in pieces, so an exact match is strict: on average the address read was "
                       f"{rec['address_similarity']:.0%} similar to the correct one.")
        misses = [{"document": r["file"], "field": f, "read": str(v["read"]), "correct": str(v["truth"])}
                  for r in result["invoices"]["rows"] for f, v in r["wrong"].items()]
        if result["receipts"]:
            misses += [{"document": r["image"].split("/")[-1], "field": f, "read": str(r["read"][f]),
                        "correct": str(r["truth"][f])} for r in result["receipts"]["rows"]
                       for f in ("company", "address", "date", "total") if not r[f]]
        with st.expander(f"Every mistake ({len(misses)})"):
            st.dataframe(pd.DataFrame(misses), hide_index=True, width="stretch")

    st.divider()
    st.subheader("How well does the assistant answer?")
    tests = evals.load()
    if tests is None:
        st.info("Not tested yet. Double-click \"Run AI tests.bat\" in the Quant-AI folder (a few minutes). It asks the "
                "assistant about 30 questions on its own copy of the sample business and checks every answer.")
    else:
        summ = tests["summary"]
        st.caption(f"Tested {summ['date']} with {summ['model']}. Each answer is checked for the right tool, the "
                   f"right details, and numbers that really come from the bills (no made-up amounts).")
        a, b, c, d = st.columns(4)
        a.metric("Questions passed", f"{summ['passed']} of {summ['cases']}")
        b.metric("Answers with only real numbers", f"{summ['grounded_rate']:.0%}")
        c.metric("Typical answer time", f"{summ['median_seconds']:.1f} s")
        d.metric("Gemini errors", summ["errors"])
        st.markdown(" · ".join(f"**{k}** {v}" for k, v in summ["by_category"].items()))
        rows = [{"result": "pass" if r["passed"] else "FAIL", "test": r["id"], "question": r["question"],
                 "tools used": ", ".join(r["tools"]) or "-", "problems": "; ".join(r["problems"])}
                for r in tests["cases"]]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        with st.expander("Every answer"):
            for r in tests["cases"]:
                st.markdown(f"**{r['id']}:** {r['question']}")
                st.markdown(r["answer"] or "(no answer)")
                st.divider()
