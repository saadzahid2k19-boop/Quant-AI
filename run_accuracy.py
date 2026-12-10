"""Measures how accurately Quant reads documents (needs a Gemini key). Results go to results/accuracy.json.

Run:  python run_accuracy.py         (or double-click "Run accuracy test.bat")
      python run_accuracy.py 50      (fewer receipts, if Gemini's daily limit is tight)
"""
import sys

from quant.accuracy import run

if __name__ == "__main__":
    result = run(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
    inv = result["invoices"]["summary"]
    print(f"\nSample invoices: {inv['fields_right']:.1%} of fields read right "
          f"(scans {inv['fields_right_scans']:.1%}, photos {inv['fields_right_photos']:.1%}); "
          f"{inv['invoices_perfect']:.0%} of invoices perfect.")
    print(f"Planted problems caught: {inv['problems_caught']} of {inv['problems_planted']}, "
          f"false alarms: {inv['false_alarms']}")
    if result["receipts"]:
        r = result["receipts"]["summary"]
        print(f"SROIE receipts ({result['receipts']['receipts']}): company {r['company']:.0%}, address {r['address']:.0%}, "
              f"date {r['date']:.0%}, total {r['total']:.0%}, all four right {r['all_four']:.0%}")
    print("\nDone. Tell Claude it has finished.")
