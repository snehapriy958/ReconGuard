"""Inventory historical numeric claims and reject unlabeled Phase 4 metrics."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
REPORT = ROOT / "reports/benchmarks/docs_historical_metrics.json"
BANNER = "Historical (v1, labeled pool, class-imbalanced)"
NUMBER = re.compile(r"(?<![A-Za-z])(?:\d+(?:\.\d+)?%?|0\.\d+)(?![A-Za-z])")
METRIC = re.compile(r"precision|recall|f1|auc|threshold|held[- ]out|candidate reduction|match rate", re.I)
HISTORICAL = re.compile(r"phase\s*[34]|phase4", re.I)


def inventory() -> tuple[dict, list[str]]:
    files, violations = [], []
    for path in sorted(DOCS.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        if not HISTORICAL.search(text):
            continue
        claim_lines = [line.strip() for line in text.splitlines()
                       if METRIC.search(line) and NUMBER.search(line)]
        if not claim_lines:
            continue
        files.append({"path": path.relative_to(ROOT).as_posix(), "historical_metric_claim_lines": len(claim_lines)})
        if BANNER.casefold() not in text.casefold():
            violations.append(path.relative_to(ROOT).as_posix())
    return {"schema_version": 1, "classification": "Historical documentation inventory; not a model metric.",
            "historical_metric_documents": files, "unlabeled_documents": violations}, violations


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--label", action="store_true", help="Add the visible historical banner to inventoried docs")
    args = parser.parse_args()
    report, violations = inventory()
    if args.label:
        for item in report["historical_metric_documents"]:
            path = ROOT / item["path"]
            text = path.read_text(encoding="utf-8")
            lines = text.splitlines(keepends=True)
            banner = (f"> **{BANNER}: this document includes archived numeric examples. Current evidence is in "
                      "[RESULTS_SUMMARY.md](RESULTS_SUMMARY.md).**\n\n")
            existing_banner = next((i for i, line in enumerate(lines) if BANNER.casefold() in line.casefold()), None)
            if existing_banner is not None:
                lines[existing_banner] = banner
                path.write_text("".join(lines), encoding="utf-8")
                continue
            insert_at = 1 if lines and lines[0].startswith("# ") else 0
            lines.insert(insert_at, banner)
            path.write_text("".join(lines), encoding="utf-8")
        report, violations = inventory()
    encoded = json.dumps(report, indent=2) + "\n"
    existing = REPORT.read_text(encoding="utf-8") if REPORT.exists() else None
    if args.check:
        if existing != encoded:
            raise SystemExit("Historical-doc inventory is out of sync; run benchmarks/docs_hygiene.py")
        if violations:
            raise SystemExit("Historical numeric claims lack the required visible banner: " + ", ".join(violations))
    else:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(encoded, encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    raise SystemExit("Legacy documentation inventory retired. Historical inventory JSON is preserved.")
