"""Downloads the SROIE scanned receipts (about 420 MB) and makes a simple answer sheet.

SROIE (ICDAR 2019) is about 1,000 scanned shop receipts with the correct company, address,
date and total written down, so Quant AI's reading can be scored on receipts it has never seen.
Source: huggingface.co/datasets/Voxel51/scanned_receipts (CC BY 4.0).

Writes data/receipts/ (the images), data/receipts/labels.csv and data/receipts_inspect.txt.
Run:  python get_receipts.py     (or double-click "Get receipts.bat")
"""
import csv
import json

from quant.config import DATA, RECEIPTS

FIELDS = ("company", "address", "date", "total")


def find_fields(sample):
    """Looks through one sample (any nesting) for the four answer fields."""
    found = {}

    def walk(value, name=""):
        if isinstance(value, dict):
            for key, inner in value.items():
                walk(inner, key)
        elif isinstance(value, list):
            for inner in value:
                walk(inner, name)
        elif isinstance(value, (str, int, float)) and name:
            for field in FIELDS:
                if name.lower() == field or name.lower().endswith("_" + field) or name.lower() == f"gt_{field}":
                    found.setdefault(field, str(value))
    walk(sample)
    return found


def main():
    from huggingface_hub import snapshot_download
    print("Downloading the receipts (about 420 MB, a few minutes)...")
    snapshot_download("Voxel51/scanned_receipts", repo_type="dataset", local_dir=RECEIPTS)

    data = json.loads((RECEIPTS / "samples.json").read_text(encoding="utf-8"))
    samples = data["samples"] if isinstance(data, dict) and "samples" in data else data
    lines = [f"samples.json top level: {list(data)[:10] if isinstance(data, dict) else type(data).__name__}",
             f"number of samples: {len(samples)}", "", "first sample:",
             json.dumps(samples[0], indent=1, default=str)[:4000], "", "second sample keys:",
             str(list(samples[1])), ""]

    rows = []
    for sample in samples:
        fields = find_fields(sample)
        tags = sample.get("tags", [])
        rows.append({"image": sample.get("filepath", ""), "split": ",".join(tags) if tags else "",
                     **{f: fields.get(f, "") for f in FIELDS}})
    with open(RECEIPTS / "labels.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["image", "split", *FIELDS])
        writer.writeheader()
        writer.writerows(rows)
    filled = {f: sum(1 for r in rows if r[f]) for f in FIELDS}
    lines += [f"labels.csv: {len(rows)} receipts; answers found per field: {filled}",
              f"splits: { {s: sum(1 for r in rows if r['split'] == s) for s in {r['split'] for r in rows}} }",
              "", "first 5 rows:", *[json.dumps(r) for r in rows[:5]]]
    (DATA / "receipts_inspect.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[-9:]))
    print("\nDone. Tell Claude it has finished.")


if __name__ == "__main__":
    main()
