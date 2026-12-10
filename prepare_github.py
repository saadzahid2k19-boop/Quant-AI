"""Gets Quant AI ready for GitHub: makes ../Quant-AI-github, a clean copy of the project to upload.

What goes in:   the code, tests, screenshots, accuracy and assistant test results, and the sample business
                (36 invoice images + its saved readings, so the online demo loads it instantly without
                using Gemini quota)
What stays out: config.json (your Gemini key), .venv, your own uploads (data/inbox), the database,
                the 420 MB SROIE receipt download

Run:  python prepare_github.py     (or double-click "Prepare for GitHub.bat")
"""
import hashlib
import json
import shutil

from quant.config import ROOT, SAMPLE
from quant.extract import READER_VERSION
from quant.locate import VERSION as BOXES_VERSION

CLEAN = ROOT.parent / "Quant-AI-github"
KEEP = [".gitignore", ".streamlit/config.toml", "LICENSE", "README.md", "app.py", "requirements.txt",
        "make_sample_business.py", "get_receipts.py", "run_accuracy.py", "run_evals.py", "prepare_github.py",
        "setup.bat", "Start Quant AI.bat", "Get receipts.bat", "Run accuracy test.bat", "Run AI tests.bat", "Rerun failed AI tests.bat",
        "Prepare for GitHub.bat"]
KEEP_FOLDERS = ["quant", "tests", "screenshots"]
RESULTS = ["accuracy.json", "accuracy_v2.json", "assistant.json"]


def main():
    missing = [name for name in ("accuracy.json", "assistant.json") if not (ROOT / "results" / name).exists()]
    if missing:
        raise SystemExit(f"Run the tests first, results missing: {missing}")
    if not (SAMPLE / "truth.json").exists():
        raise SystemExit("Run setup.bat first: the sample business is missing.")

    print(f"Making the clean GitHub copy in {CLEAN}")
    if CLEAN.exists():
        shutil.rmtree(CLEAN)
    for name in KEEP:
        if (ROOT / name).exists():
            (CLEAN / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, CLEAN / name)
    for name in KEEP_FOLDERS:
        if (ROOT / name).exists():
            shutil.copytree(ROOT / name, CLEAN / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "desktop.ini", "Thumbs.db"))
    (CLEAN / "results").mkdir()
    for name in RESULTS:
        if (ROOT / "results" / name).exists():
            shutil.copy2(ROOT / "results" / name, CLEAN / "results" / name)

    # The sample business, and its saved readings so the demo doesn't have to ask Gemini again
    shutil.copytree(SAMPLE, CLEAN / "data" / "sample")
    readings = CLEAN / "data" / "readings"
    readings.mkdir(parents=True)
    saved = 0
    for image in sorted(SAMPLE.glob("invoice_*.jpg")):
        key = hashlib.sha256(image.read_bytes()).hexdigest()[:24]
        for name in (f"{key}-v{READER_VERSION}.json", f"{key}-boxes-v{BOXES_VERSION}.json"):
            source = ROOT / "data" / "readings" / name
            if source.exists():
                shutil.copy2(source, readings / name)
                saved += name.endswith(f"-v{READER_VERSION}.json")
    print(f"  saved readings for {saved} of 36 sample invoices")

    # In the copy, the sample readings are meant to be shared, so they aren't ignored
    ignore = (CLEAN / ".gitignore").read_text(encoding="utf-8").splitlines()
    (CLEAN / ".gitignore").write_text("\n".join(line for line in ignore if line.strip() != "data/readings/") + "\n",
                                      encoding="utf-8")

    files = [p for p in CLEAN.rglob("*") if p.is_file()]
    private = [p for p in files if p.name in ("config.json", ".env", "secrets.toml", "quant.db")
               or {".venv", "inbox", "receipts"} & set(p.parts)]
    if private:
        raise SystemExit(f"Stopped: private files ended up in the copy: {private}")
    for path in files:  # belt and braces: no Gemini key anywhere in the text files
        if path.suffix in (".py", ".json", ".md", ".toml", ".txt", ".bat"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "AI" + "za" in text:  # Google keys start like this (split so this file doesn't match itself)
                raise SystemExit(f"Stopped: {path.name} looks like it contains a Google API key")
    print(f"  {len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB, no key, no .venv, "
          "no uploads, no database")
    print("\nDone. Tell Claude it has finished.")


if __name__ == "__main__":
    main()
