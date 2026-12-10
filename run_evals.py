"""Runs the assistant tests (about 30 questions) and saves results/assistant.json.

Needs a Gemini key. Takes a few minutes: it pauses between questions to stay inside Gemini's free limit.
Uses its own copy of the sample business, so your real bills are never touched.

Run:  python run_evals.py                 (or double-click "Run AI tests.bat")
      python run_evals.py bank cash       (only some tests; merged into the saved results)
      python run_evals.py --failed        (only the ones that failed or didn't run last time)
"""
import sys

from quant import evals
from quant.config import gemini_key


def main(only=None):
    if not gemini_key():
        raise SystemExit("Add your Gemini key to config.json first.")
    if only == ["--failed"]:
        only = evals.failed_ids()
        if not only:
            raise SystemExit("Nothing to rerun: every test passed last time.")
    print(f"Testing Quant's assistant: {len(only) if only else len(evals.CASES)} questions\n")
    rows, names = evals.run(only=only)
    if only:
        rows = evals.merge(rows)  # keep the results of the tests that weren't rerun
    summary = evals.report(rows, names)
    print(f"\nPassed {summary['passed']} of {summary['cases']} ({summary['pass_rate']:.0%}). "
          f"Answers with only real numbers: {summary['grounded_rate']:.0%}.")
    for category, score in summary["by_category"].items():
        print(f"  {category:<11} {score}")
    print("\nDone. Tell Claude it has finished. Details are in the app's Accuracy page.")


if __name__ == "__main__":
    main(sys.argv[1:] or None)
