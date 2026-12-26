"""Generate the curated demo CSVs entirely from deterministic synthetic values."""

import argparse
import csv
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "data" / "demo"


def scenario(prefix):
    ledger, settlement = [], []

    def add(target, kind, group, amount, day=None, reference=None):
        number = len(target) + 1
        identifier = f"{prefix}-{kind}-{number:03d}"
        ref = reference if reference is not None else f"SYN-{prefix}-{group:03d}"
        target.append({
            f"{'ledger' if kind == 'LED' else 'settlement'}_id": identifier,
            "vendor_name": f"Synthetic Merchant {prefix} {group:03d}",
            "amount": f"{amount:.2f}",
            "txn_date": f"2026-03-{day if day is not None else 1 + group % 20:02d}",
            "reference_id": ref,
            "description": f"Synthetic payment {ref}",
        })

    def pair(group):
        amount = 1000 + group * 137
        add(ledger, "LED", group, amount)
        add(settlement, "STL", group, amount)

    def splits():
        for group in range(21, 26):
            amount = 2000 + group * 100
            add(ledger, "LED", group, amount)
            add(settlement, "STL", group, amount * .4)
            add(settlement, "STL", group, amount * .6)
        for group in range(26, 31):
            amount = 3000 + group * 100
            add(ledger, "LED", group, amount * .4)
            add(ledger, "LED", group, amount * .6)
            add(settlement, "STL", group, amount)

    def discrepancies(start, count):
        for group in range(start, start + count):
            amount = 1000 + group * 113
            add(ledger, "LED", group, amount)
            if group % 3 == 0:
                add(settlement, "STL", group, amount * 1.3)
            elif group % 3 == 1:
                add(settlement, "STL", group, amount, day=8 + group % 20)
            else:
                add(settlement, "STL", group + 100, amount)

    if prefix == "CLN":
        for group in range(1, 21):
            pair(group)
    elif prefix == "STR":
        splits()
        for group in range(1, 11):
            pair(group)
    elif prefix == "EXC":
        discrepancies(1, 20)
    elif prefix == "BAL":
        for group in range(1, 16):
            pair(group)
        splits()
        discrepancies(31, 10)
        for group in range(150, 155):
            add(settlement, "STL", group, 1000 + group * 17)
    else:
        raise ValueError(prefix)
    return ledger, settlement


def files():
    for directory, prefix in (
        ("clean-settlement", "CLN"), ("structural-splits", "STR"),
        ("discrepancies-exceptions", "EXC"), ("balanced-portfolio", "BAL"),
    ):
        ledger, settlement = scenario(prefix)
        for name, rows in (("ledger.csv", ledger), ("settlement.csv", settlement)):
            stream = io.StringIO(newline="")
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
            yield ROOT / directory / name, stream.getvalue().encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for path, content in files():
        if args.check:
            if not path.is_file() or path.read_bytes().replace(b"\r\n", b"\n") != content:
                raise SystemExit(f"Fixture differs from generator: {path}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)


if __name__ == "__main__":
    main()
