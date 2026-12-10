"""Where files live and the settings in config.json."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RECEIPTS = DATA / "receipts"      # the SROIE receipt dataset (downloaded by get_receipts.py)
SAMPLE = DATA / "sample"          # the made-up sample business: suppliers, orders and invoice images
INBOX = DATA / "inbox"            # copies of documents uploaded in the app
DATABASE = DATA / "quant.db"
CONFIG_FILE = ROOT / "config.json"

DEFAULTS = {
    "gemini_api_key": "",
    "business_name": "Kedai Runcit Maju Sdn Bhd",   # the made-up business the sample invoices are addressed to
    "eval_pause_seconds": 4,                          # pause between Gemini calls in tests (free per-minute limit)
}


def settings():
    """config.json merged over the defaults. Created with the defaults the first time."""
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(json.dumps(DEFAULTS, indent=2), encoding="utf-8")
    try:
        saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except ValueError:
        saved = {}
    return {**DEFAULTS, **saved}


def gemini_key():
    """The Gemini key from config.json, Streamlit secrets (online demo), the environment or .env."""
    key = settings().get("gemini_api_key", "").strip()
    if key:
        return key
    try:
        import streamlit as st
        if "GEMINI_API_KEY" in st.secrets:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"].strip()
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "GEMINI_API_KEY" and value.strip():
                return value.strip().strip('"').strip("'")
    return ""
