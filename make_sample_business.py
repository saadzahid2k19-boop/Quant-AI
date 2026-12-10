"""Creates the made-up sample business: suppliers, purchase orders and invoice images with planted problems.

Run:  python make_sample_business.py   (setup.bat does this for you)
"""
from quant.sample import make

if __name__ == "__main__":
    summary = make()
    print(f"Sample business ready: {summary['suppliers']} suppliers, {summary['orders']} purchase orders, "
          f"{summary['invoices']} invoice images ({summary['with_problems']} with problems planted on purpose, "
          f"{summary['planted_problems']} problems in total) in data/sample")
