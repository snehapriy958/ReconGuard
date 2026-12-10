"""Record test counts from a pytest log and coverage from its JSON report."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUMMARY_RE = re.compile(r"=+\s*(?P<body>.*?)\s+in\s+(?P<seconds>[0-9.]+)s\s*=+", re.IGNORECASE)
COUNT_RE = re.compile(
    r"(?P<count>\d+)\s+(?P<kind>passed|failed|error|errors|skipped|deselected|xfailed|xpassed|warnings?)\b",
    re.IGNORECASE,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pytest-log", type=Path, required=True)
    parser.add_argument(
        "--coverage-json", type=Path,
        default=Path("reports/benchmarks/backend_coverage.json"),
    )
    parser.add_argument(
        "--output", type=Path,
        default=Path("reports/benchmarks/test_suite_summary.json"),
    )
    args = parser.parse_args()
    log_path = args.pytest_log if args.pytest_log.is_absolute() else ROOT / args.pytest_log
    coverage_path = args.coverage_json if args.coverage_json.is_absolute() else ROOT / args.coverage_json
    output_path = args.output if args.output.is_absolute() else ROOT / args.output
    log = log_path.read_text(encoding="utf-8", errors="replace")
    summaries = list(SUMMARY_RE.finditer(log))
    if not summaries:
        raise SystemExit(f"No pytest summary line found in {log_path}")
    summary = summaries[-1]
    counts = {key: 0 for key in ("passed", "failed", "errors", "skipped", "deselected", "xfailed", "xpassed", "warnings")}
    for match in COUNT_RE.finditer(summary.group("body")):
        kind = match.group("kind").lower()
        kind = "errors" if kind in {"error", "errors"} else "warnings" if kind in {"warning", "warnings"} else kind
        counts[kind] += int(match.group("count"))
    counts["selected"] = sum(counts[key] for key in ("passed", "failed", "errors", "skipped", "xfailed", "xpassed"))
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))["totals"]
    report = {
        "schema_version": 1,
        "classification": "Locally recorded pytest selection and committed backend coverage snapshot.",
        "pytest": {
            "selection": "-m not slow",
            "counts": counts,
            "duration_seconds": float(summary.group("seconds")),
            "source_log": log_path.relative_to(ROOT).as_posix() if log_path.is_relative_to(ROOT) else str(log_path),
        },
        "backend_coverage": {
            "source_json": coverage_path.relative_to(ROOT).as_posix() if coverage_path.is_relative_to(ROOT) else str(coverage_path),
            "covered_lines": coverage["covered_lines"],
            "num_statements": coverage["num_statements"],
            "percent_covered": coverage["percent_covered"],
        },
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
