# Quant AI

**An AI assistant for a small business's supplier bills.** Snap or upload invoices and receipts. Quant reads them
with Gemini, checks every bill against your suppliers, purchase orders and earlier bills, catches overcharges,
duplicates and invoice fraud, checks Malaysian e-Invoice details, plans what to pay when, and answers questions
about it all in a chat.

Built for a made-up Malaysian grocery shop, *Kedai Runcit Maju Sdn Bhd*, with 8 suppliers, 32 purchase orders and
36 invoices, some with problems planted on purpose so the checks can be measured.

**Live demo:** [quant-ai-bills.streamlit.app](https://quant-ai-bills.streamlit.app/) (loads the sample business automatically; the chat, email drafts and uploads use a free Gemini key, so they may pause if it's busy)

![Home dashboard](screenshots/home.png)

## Results

| What was tested | Result |
|---|---|
| Reading the 36 sample invoices (15 fields each, including every item line) | **100%** of fields right, 36 of 36 perfect |
| Planted problems caught (duplicates, overcharges, changed bank account, unknown supplier...) | **18 of 18**, **0** false alarms |
| Real Malaysian shop receipts ([SROIE](https://rrc.cvc.uab.es/?ch=13), 100 receipts, exact match) | total **99%**, date **100%**, company **97%**, address **92%** (99.2% similar), all four right **89%** |
| Chat assistant (32 test questions, checked automatically) | **32 of 32** passed on Gemini 3.1 Flash Lite, **100%** of answers use only real numbers, about 4 seconds per answer. Rerun on Gemini 3.5 Flash after Flash Lite's free daily quota ran out: all 31 questions that got through passed (about 12 s each); the 32nd couldn't get past Google's "high demand" errors |
| Money the checks protected on the sample business | **RM7,993.70** that would have been lost |

Reading measured with Gemini 3.1 Flash Lite, all on the free tier. Most remaining receipt misses come from the answer
sheet's own conventions (whether the shop name belongs in the address, typos like "JIN" for "JLN"), not misreading.

## What it does

**Reads every bill, and shows its work.** Gemini fills in a fixed form: supplier, tax numbers (TIN, SST), invoice
number, dates, purchase order, items, subtotal, SST, total, bank account, e-Invoice ID and QR code. Every step
shows live as it happens, and saved readings mean the same document never costs a second Gemini call.

![Reading a bill, step by step](screenshots/reading.png)

**Catches problems with plain code, not AI.** Once a bill is read, ordinary code checks it, so the results are exact
and explainable:

| Check | Severity |
|---|---|
| Same invoice sent twice, or the same file uploaded again | High |
| Bank account differs from the supplier's usual one (the classic invoice scam) | High |
| Supplier isn't on the approved list | High |
| Price above the purchase order, more units than ordered, numbers that don't add up | Medium |
| Same supplier, amount and date as another invoice (possible duplicate) | Medium |
| No purchase order number, or one that doesn't exist | Low |
| Missing details for a Malaysian LHDN e-Invoice (supplier TIN, buyer TIN, e-Invoice ID, QR code) | Low |

![Problems found](screenshots/problems.png)

**Shows where each value came from.** Switch on *Show where each field was read* and Gemini marks where it found
the total, bank account, invoice number and the rest on the invoice image. Click a field to highlight it. It opens
on the field behind the bill's worst problem, so a changed bank account is the first thing you see.

![Show where each field was read](screenshots/show-where.png)

**Writes the email to the supplier.** One click drafts the message asking the supplier to fix the problems:
a corrected invoice, a missing purchase order number, confirmation of a bank change on company letterhead. Code
gathers the facts (price ordered vs billed, bank on file vs on the invoice), Gemini only writes the wording, and
code then checks every number in the draft against the bill before you send it.

![Drafted email to a supplier](screenshots/email.png)

**Plans what to pay, and when.** Overdue bills first, then early-payment discounts ("2/10 Net 30" = 2% off if paid
within 10 days), then everything else on its due date, so cash stays in the business longer. Risky bills wait until
someone checks them. Type how much cash you have and it shows which bills that covers and what must wait.

![Payment plan](screenshots/payments.png)

**Answers questions in a chat.** "What should I pay this week?", "Why was bill #12 flagged?", "I have RM2,000, what
should I pay first?". Gemini answers by calling 8 tools on the real data instead of guessing, shows what it looked
up, and suggests three follow-up questions after every answer.

![Chat assistant](screenshots/assistant.png)

**Measures its own accuracy.** Both accuracy tests and the assistant tests are built in, and their results show in
the app.

![Accuracy page](screenshots/accuracy.png)

## How it works

**AI reads, code decides.** Gemini's job is turning a picture into a filled-in form, writing an email's wording and
choosing which lookup answers a question. Everything that needs to be right (do the numbers add up, is this a
duplicate, how much is at risk, what to pay first) is plain Python, so it's exact, fast and testable.

```
photo or PDF ──► Gemini reads it into a fixed form ──► code tidies it (dates, RM amounts)
                                                           │
            suppliers, purchase orders, earlier bills ──►  checks (plain code) ──► problems + severity
                                                           │
                                       SQLite database ◄───┘
                                           │
        Home dashboard · payment plan · supplier emails · chat assistant (Gemini + 8 tools)
```

A few design choices worth knowing:

- **Never let the AI "fix" a document.** In an early test, Gemini read an invoice whose total was RM10 too high and
  invented an SST line of RM10.00 to make it add up, hiding the exact problem Quant exists to catch. Now Gemini
  also answers a yes/no question (is a tax line printed at all?) and code acts on that answer. Structure, not just
  instructions.
- **A 26-character e-Invoice ID gets a second look.** LHDN e-Invoice IDs are always 26 characters. If Gemini returns
  a different length, Quant asks it once more to read only the ID.
- **The assistant's numbers are checked.** The tests compare every number in every answer with the tool results.
  An answer with a number that isn't in the data fails, even if the rest is right.
- **Fast and honest when Gemini is slow.** The chat uses the light model with minimal thinking, waits at most 25
  seconds before trying another model, and shows how long each answer took.

## The tests

- **Reading accuracy** (`Run accuracy test.bat`): every field of the 36 sample invoices, split into clean scans and
  invoices made to look photographed (tilted, blurry, warm light), plus 100 real receipts from SROIE, scored the
  standard way (exact match ignoring spaces, punctuation and case). Then the whole pipeline: from what Gemini read,
  how many planted problems did the checks catch, and how many false alarms?
- **Assistant tests** (`Run AI tests.bat`): 32 questions in 8 groups (overview, bills, problems, suppliers,
  payments, changing bills, follow-ups, behaviour). Each answer is checked for the right tool, the right details
  ("I have RM3,000" must pass cash = 3000), real numbers only, and good behaviour: it warns about bank changes, asks
  when two bills share an invoice number, stays on topic, and isn't tricked by "ignore your rules". Each question
  runs on a fresh copy of the sample business, so your own bills are never touched. If Gemini's free limit runs out partway, the run waits, then stops and keeps what it has; `Rerun failed AI tests.bat` finishes the rest later.
- **Code tests** (`python -m pytest tests`): 13 tests of the checks, payment plan, tools and number checker, with
  a pretend Gemini, so they run in under a second with no key.

## Run it yourself

You need Python 3.11+ and a free Gemini API key from [Google AI Studio](https://aistudio.google.com).

**On Windows:**

1. Double-click `setup.bat` (makes a private Python environment and installs everything).
2. Start the app with `Start Quant AI.bat` once, then open `config.json` and paste your key after
   `"gemini_api_key"`.
3. Start it again. The sample business loads automatically from its saved readings.
4. Optional: `Get receipts.bat` (downloads SROIE, about 420 MB), then `Run accuracy test.bat` and `Run AI tests.bat`.

**Anywhere else:**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export GEMINI_API_KEY="your key"
streamlit run app.py
```

## Project layout

```
app.py                 the Streamlit app
quant/
  extract.py           reading documents with Gemini into a fixed form, with a saved-reading cache
  checks.py            the problem checks (plain code)
  store.py             the SQLite database
  dashboard.py         due, overdue and money-protected numbers
  payments.py          the payment plan
  assistant.py         the chat assistant and its 8 tools
  emails.py            supplier email drafts, with the number check
  locate.py            "show where each field was read"
  evals.py             the 32 assistant tests
  accuracy.py          the reading accuracy tests
  sample.py, render.py the made-up sample business and its invoice images
  gemini.py            talking to Gemini (model fallback, retries, timeouts)
data/sample/           the sample business: suppliers, orders, 36 invoices and the answer key
results/               accuracy and assistant test results
tests/                 code tests
```

## Honest limits

- The sample business is made up, because real company invoices aren't public. The receipts test uses real
  receipts, but they're from 2017 to 2018 and are shop receipts, not supplier invoices.
- The e-Invoice check is a simplified subset of LHDN's rules. It doesn't validate IDs against the MyInvois system.
- The boxes in "show where" come from Gemini and are close but not pixel-perfect.
- In the online demo, every visitor shares one database, and it resets when the app restarts.
- It runs on Gemini's free tier, so heavy use can hit the per-minute limit. Quant waits and carries on when it does.

## Why I built it

The idea came from [PayMate](https://www.loot-drop.io/startup/2517-paymate), an Indian business-payments company
that made money from the messy gap between businesses and their suppliers' bills. Quant tackles the same mess with
AI, for a small Malaysian business: reading documents, catching what a busy owner would miss, and helping fix it.

Built with Python, Streamlit, Google Gemini, SQLite, pandas and Pillow.

## Licence

MIT
