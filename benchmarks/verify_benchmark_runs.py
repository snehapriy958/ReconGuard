"""Verify constant-density benchmark determinism and seed sensitivity."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports" / "benchmarks"


def load_cases(path: str) -> dict[int, dict]:
    return {int(c["n"]): c for c in json.loads((REPORTS / path).read_text(encoding="utf-8"))["cases"]}


def deterministic_projection(case: dict) -> dict:
    return {key: case.get(key) for key in (
        "n", "seed", "noise_level", "structural_share", "records_per_day", "generation",
        "blocking_counts", "test_recall_by_relationship_type",
        "missed_true_groups_when_recall_below_95", "deterministic_signature_sha256")}


def main():
    previous_primary = json.loads((REPORTS / "data_and_blocking.json").read_text(encoding="utf-8"))
    first = load_cases("data_and_blocking_seed42_ci_small.json")
    first.update(load_cases("data_and_blocking_seed42_ci_20k.json"))
    repeat = load_cases("data_and_blocking_repeat_seed42_ci_small.json")
    repeat.update(load_cases("data_and_blocking_repeat_seed42_ci_20k.json"))
    changed = load_cases("data_and_blocking_seed7_ci_small.json")
    changed.update(load_cases("data_and_blocking_seed7_ci_20k.json"))
    checks = []
    for n in sorted(repeat):
        a, b, c = first[n], repeat[n], changed[n]
        identical = deterministic_projection(a) == deterministic_projection(b)
        seed_changed = (a["deterministic_signature_sha256"] != c["deterministic_signature_sha256"]
                        and a["blocking_counts"]["combined_candidate_count"] !=
                        c["blocking_counts"]["combined_candidate_count"])
        checks.append({"n": n, "seed42_deterministic_fields_identical": identical,
                       "seed7_signature_and_candidate_count_changed": seed_changed,
                       "seed42_candidates": a["blocking_counts"]["combined_candidate_count"],
                       "seed7_candidates": c["blocking_counts"]["combined_candidate_count"]})
        if not identical or not seed_changed:
            raise SystemExit(f"reproducibility failure at n={n}: {checks[-1]}")
    report = {"seed42_performance_fields_ignored": ["runtime_seconds", "peak_working_set_mb"],
              "all_completed_sizes_passed": all(x["seed42_deterministic_fields_identical"] and
                                                  x["seed7_signature_and_candidate_count_changed"] for x in checks),
              "checks": checks}
    primary = json.loads((REPORTS / "data_and_blocking_seed42_ci_small.json").read_text(encoding="utf-8"))
    primary["cases"] = [first[n] for n in sorted(first)]
    timeout_case = next((x for x in previous_primary["cases"] if x.get("timed_out")), None)
    if timeout_case:
        primary["cases"].append(timeout_case)
    primary["reproducibility_verification"] = report
    (REPORTS / "data_and_blocking.json").write_text(json.dumps(primary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
