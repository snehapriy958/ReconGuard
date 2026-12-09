"""Generate the public README and evidence notes from benchmark JSON only."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.docs_hygiene import REPORT as HISTORICAL_DOCS_REPORT, inventory as historical_doc_inventory


def load(name: str):
    return json.loads((ROOT / "reports/benchmarks" / name).read_text(encoding="utf-8"))


def pct(x: float) -> str:
    return f"{100*x:.2f}%"


def interval(row: dict, metric: str) -> str:
    ci = row["ci95"][metric]["headline_wider"]
    return f"[{pct(ci[0])}, {pct(ci[1])}]"


def metric_table() -> str:
    baseline = load("baselines.json")
    realistic = baseline["datasets"]["realistic"]
    systems = realistic["systems"]
    rows = ["| System | Cost / 1,000 records | Precision | Recall | F1 | n candidates | Evidence |",
            "|---|---:|---:|---:|---:|---:|---|"]
    for key, label in [("chosen_a2", "Chosen A2"), ("frozen_v1", "Frozen v1"),
                       ("rule_v2_exact_then_fuzzy", "Rule v2"), ("exact_reference_join", "Exact reference join")]:
        item = systems[key]["overall"]
        ci = item["ci95"]
        cost_ci = ci["cost_per_1000_source_records"]["headline_wider"]
        rows.append(f"| {label} | ₹{item['cost_per_1000_source_records']:.2f} [₹{cost_ci[0]:.2f}, ₹{cost_ci[1]:.2f}] | "
                    f"{pct(item['precision'])} {interval(item, 'precision')} | {pct(item['recall'])} {interval(item, 'recall')} | {pct(item['f1'])} {interval(item, 'f1')} | "
                    f"{item['n_candidates']:,} | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |")
    return "\n".join(rows)


def systems_summary() -> tuple[str, str]:
    report = load("systems.json")
    rows, details = [], []
    for size, modes in sorted(report.get("runs", {}).items(), key=lambda item: int(item[0])):
        result = modes.get("after_optimization")
        if not result:
            continue
        summary = result["summary"]
        repeat_n = summary["process_batch_seconds"]["repeat_n"]
        if repeat_n <= 0:
            continue
        process, rps, memory = (summary[key] for key in
                                ("end_to_end_seconds", "records_per_second", "peak_working_set_mb"))
        dataset = result["dataset"]
        nrecords = dataset["ledger_records"] + dataset["settlement_records"]
        status = (f"n={repeat_n}, {nrecords:,} source rows" if repeat_n == report.get("repeat_count_requested", 5)
                  else f"partial n={repeat_n}/{report.get('repeat_count_requested', 5)}, {nrecords:,} source rows")
        stages = ", ".join(
            f"{name} {stats['p50']:.2f} s ({stats['min']:.2f}–{stats['max']:.2f})"
            for name, stats in sorted(summary["stage_seconds"].items()))
        rows.append(f"| {int(size):,} transactions ({dataset['ledger_records']:,} ledger + {dataset['settlement_records']:,} settlement) | "
                    f"{process['p50']:.2f}/{process['p95']:.2f} s | {process['min']:.2f}–{process['max']:.2f} s | "
                    f"{rps['p50']:.2f} ({rps['min']:.2f}–{rps['max']:.2f}) | "
                    f"{memory['p50']:.2f} MB ({memory['min']:.2f}–{memory['max']:.2f}) | {status} |")
        details.append(f"- {int(size):,} transactions: p50/p95 end-to-end {process['p50']:.2f}/{process['p95']:.2f} s; "
                       f"min–max {process['min']:.2f}–{process['max']:.2f} s across n={repeat_n} repeats; "
                       f"throughput p50 {rps['p50']:.2f} source rows/s (min–max {rps['min']:.2f}–{rps['max']:.2f}); "
                       f"peak working set p50 {memory['p50']:.2f} MB (min–max {memory['min']:.2f}–{memory['max']:.2f}); "
                       f"{nrecords:,} source rows and {summary['candidate_groups']:,} candidate groups. "
                       f"Stage p50 seconds (min–max): {stages}. "
                       f"Command: `{report['reproduction']['command']}`; JSON: `reports/benchmarks/systems.json`.")
    for entry in report.get("incomplete_runs", []):
        mode_key = "before_baseline" if entry.get("mode") == "before" else "after_optimization"
        completed = len(report.get("runs", {}).get(str(entry["size"]), {}).get(mode_key, {}).get("per_repeat", []))
        if completed < report.get("repeat_count_requested", 5) and entry.get("operator_interrupted"):
            details.append(f"- Incomplete: {entry['size']:,} transactions, repeat {entry['repeat']} of "
                           f"{report['repeat_count_requested']} was stopped after "
                           f"{entry['observed_elapsed_seconds_at_recording']:.1f} s; configured worker limit "
                           f"was {entry['configured_timeout_seconds']} s. Later sizes not started: "
                           f"{', '.join(f'{x:,}' for x in entry['later_sizes_not_started'])}. See "
                           f"`{entry['worker_log']}` and `reports/benchmarks/systems.json`.")
    table = "| Dataset | End-to-end p50/p95 | Repeat min–max | Throughput p50 (min–max) | Peak working set p50 (min–max) | Sample |\n|---|---:|---:|---:|---:|---|\n" + "\n".join(rows)
    return table, "\n".join(details)


def generated_docs() -> dict[str, str]:
    baseline = load("baselines.json")
    real = baseline["datasets"]["realistic"]
    a2 = real["systems"]["chosen_a2"]["overall"]
    density = load("density_sweep.json")
    crossing = density["interpolated_candidate_load_crossings"]["50"]
    diagnosis = load("phase_s2_structural_recall_validation.json")
    val = diagnosis["by_relationship_type"]
    threshold = load("a2_validation_fix_comparison.json")["final_choice"]["thresholds"]
    systems_table, systems_detail = systems_summary()
    systems_report = load("systems.json")
    api = systems_report["api_load"]
    conservation = systems_report["conservation_invariant"]
    api_lines = [
        f"- Mid-size upload: {api['single_mid_size_post']['ledger_records']:,} ledger + "
        f"{api['single_mid_size_post']['settlement_records']:,} settlement records in "
        f"{api['single_mid_size_post']['duration_seconds']:.2f} s (single request).",
        *[f"- `{path}`: {row['requests_per_second']:.2f} requests/s, p95 "
          f"{row['latency_p95_seconds']:.3f} s at concurrency {row['concurrency']} "
          f"(n={row['requests']} requests)."
          for path, row in api["get_endpoints"].items()],
        f"- Record conservation held on {conservation['held']}/{conservation['out_of']} batches "
        f"(transaction sizes {conservation['transactions_range'][0]}–{conservation['transactions_range'][1]}; "
        f"structural share {conservation['structural_share_range'][0]:.2f}–"
        f"{conservation['structural_share_range'][1]:.2f}).",
    ]
    systems_incomplete = "\n".join(
        line for line in systems_detail.splitlines() if line.startswith("- Incomplete:"))
    structural_lines = []
    for kind in ("one_to_many", "many_to_one"):
        row = val[kind]
        structural_lines.append(
            f"| {kind} | {row['n_true_structural_groups']} | {row['outcome_counts']['not_generated']} | "
            f"{row['outcome_counts']['below_low']} | {row['outcome_counts']['review']} | {row['outcome_counts']['above_high']} | "
            f"{pct(row['outcome_rates']['above_high'])} [{pct(row['outcome_rate_ci95']['headline_wider']['above_high'][0])}, "
            f"{pct(row['outcome_rate_ci95']['headline_wider']['above_high'][1])}] |")
    structural_limit = "; ".join(
        f"{kind} {pct(val[kind]['outcome_rates']['above_high'])} auto recall "
        f"(wider 95% CI {pct(val[kind]['outcome_rate_ci95']['headline_wider']['above_high'][0])}–"
        f"{pct(val[kind]['outcome_rate_ci95']['headline_wider']['above_high'][1])}; "
        f"n={val[kind]['n_true_structural_groups']})"
        for kind in ("one_to_many", "many_to_one"))
    summary = [
        "# Results summary", "", "Generated from benchmark JSON files. Intervals are the wider of the anchor-transaction and date-block bootstrap intervals unless otherwise stated.", "",
        "## Chosen A2 on the realistic fresh test batch", "",
        f"- Cost per 1,000 source records: {a2['cost_per_1000_source_records']:.2f}; 95% CI {a2['ci95']['cost_per_1000_source_records']['headline_wider']}; n={a2['n_candidates']} candidates.",
        f"- Recall: {pct(a2['recall'])}; 95% CI {interval(a2, 'recall')}; n={a2['positives']} positive candidate groups.",
        f"- F1: {pct(a2['f1'])}; 95% CI {interval(a2, 'f1')}; n={a2['n_candidates']} candidates.",
        f"- Precision: {pct(a2['precision'])}; 95% CI {interval(a2, 'precision')}; n={a2['n_candidates']} candidates.",
        "- JSON: `reports/benchmarks/baselines.json`; producing script: `benchmarks/compare_baselines.py`; reproduce with `python benchmarks/compare_baselines.py --allow-repeat` after the first guarded run (the script logs the override).", "",
        "## Structural validation diagnosis", "",
        "| Relationship | Positive groups | Not generated | Below LOW | Review | Above HIGH | Auto recall and wider 95% CI |",
        "|---|---:|---:|---:|---:|---:|---:|", *structural_lines,
        "\nJSON: `reports/benchmarks/phase_s2_structural_recall_validation.json`; producing script: `benchmarks/diagnose_structural_recall_s2.py`; reproduce with `python benchmarks/diagnose_structural_recall_s2.py`.", "",
        "## Candidate-density operating point", "",
        f"- Interpolated source-record density at mean candidate degree 50: {crossing['records_per_window']:.2f} records per four-day window; bootstrap 95% CI {crossing['ci95']}; valid resamples n={crossing['n_valid_bootstrap_crossings']}.",
        "- JSON: `reports/benchmarks/density_sweep.json`; producing script: `benchmarks/density_sweep.py`; reproduce with `python benchmarks/density_sweep.py --seed 42 --structural-share 0.14 --targets 16,24,32,48,64 --timeout-seconds 300`.", "",
        "## Systems benchmark", "", systems_table, "", systems_detail, "",
        "## API and conservation measurements", "", *api_lines,
        "", "JSON and reproduction command: `reports/benchmarks/systems.json` and `benchmarks/systems.py`.", "",
        "## Validation policy", "",
        f"- Validation-selected policy thresholds: LOW={threshold['low']}, HIGH={threshold['high']}; sourced from `reports/benchmarks/a2_validation_fix_comparison.json`.",
        "- This validation comparison does not replace the frozen fresh-test evaluations.", "",
    ]
    notes = [
        "# Interview notes", "", "Generated from the repository's benchmark reports; use the linked JSONs as the source of truth.", "",
        "## Class-balance bug", "",
        f"The first pooled candidate construction had cross-split negatives excluded, inflating the labeled-pool positive rate. See `reports/benchmarks/class_balance_bias.json` for measured split counts and rates, and `reports/benchmarks/a2_independent_batches_ngram.json` for independent per-split batches.", "",
        "## Calibration and thresholds", "",
        f"The chosen policy uses LOW={threshold['low']} and HIGH={threshold['high']}, derived from the validation cost comparison in `reports/benchmarks/a2_validation_fix_comparison.json`. Calibration comparisons and the uncalibrated choice are recorded there; the policy maps low probabilities to no-match, middle probabilities to review, and high probabilities to auto-match.", "",
        "## Density limit", "",
        f"The measured interpolation reaches mean degree 50 at {crossing['records_per_window']:.2f} source records per four-day window (95% bootstrap interval {crossing['ci95']}). See `reports/benchmarks/density_sweep.json`; this is a synthetic-data operating observation, not a universal capacity guarantee.", "",
        "## Structural recall diagnosis", "",
        *structural_lines,
        "", "The full counts, probability distributions, uncertainty and missed-group records are in `reports/benchmarks/phase_s2_structural_recall_validation.json`.", "",
        "## Rule-baseline redesign", "",
        f"The first Phase B test batch informed the redesign; the newer fresh batch is the clean evaluation for the revised rules. The rule-v2 semantics and paired comparisons are documented in `reports/benchmarks/baselines.json` under methodology and paired differences.", "",
    ]
    return {
        "README.md": "\n".join([
            "# ReconGuard", "", "ReconGuard reconciles financial ledger and settlement records with relationship-aware candidate blocking, a frozen LightGBM decision model, human review routing, and an append-only audit trail.", "",
            "## Architecture", "", "```mermaid", "flowchart LR\n  CSV[Ledger + settlement CSV] --> API[FastAPI validation]\n  API --> Block[Blocking V1 + indexed V2]\n  Block --> Features[Deterministic feature extraction]\n  Features --> Model[LightGBM + fixed policy]\n  Model --> Decisions[Immutable decisions]\n  Decisions --> Review[Review queue]\n  Decisions --> Audit[Append-only audit]\n  API <--> DB[(PostgreSQL)]\n  Web[Next.js] --> API", "```", "",
            "## Key results", "", metric_table(), "", "Candidate density: the measured mean-degree-50 crossing and its interval are generated in [Results summary](docs/RESULTS_SUMMARY.md) from [density_sweep.json](reports/benchmarks/density_sweep.json).", "",
            "## Systems performance", "", systems_table, "", "The five-run range is shown directly; it is not presented as a confidence interval.",
            *([systems_incomplete] if systems_incomplete else []),
            "Full stage breakdown, API load and conservation results are in [systems.json](reports/benchmarks/systems.json).", "",
            "## Known limitations", "", "- Evaluation data is synthetic; real-world generalization is unmeasured.",
            f"- Candidate load stays under 50 per record up to about {crossing['records_per_window']:.2f} records per four-day window on this host (interpolated; synthetic sweep).",
            f"- Structural validation recall: {structural_limit}. F1 counts review-routed matches as misses; see [Results summary](docs/RESULTS_SUMMARY.md) for methodology and intervals.",
            "- Authentication is not implemented.", "- Batch processing is synchronous.", "",
            "## 2-minute quickstart", "", "```powershell\npython -m venv .venv\n.venv\\Scripts\\Activate.ps1\npip install -r requirements.txt\ncd frontend; npm ci; cd ..\nuvicorn backend.app.api.main:app --reload\n# In another terminal: cd frontend; npm run dev\n```", "",
            "## Screenshots", "", "![Batch dashboard](docs/assets/batch-dashboard.png)", "",
            "![Decision detail](docs/assets/decision-detail.png)", "",
            "![Review queue](docs/assets/review-queue.png)", "",
            "![Exception intelligence](docs/assets/exception-intelligence.png)", "",
            "## More evidence", "", "See [Results summary](docs/RESULTS_SUMMARY.md), [interview notes](docs/INTERVIEW_NOTES.md), [evaluation protocol](docs/EVALUATION_PROTOCOL.md), and [baseline details](docs/BASELINES.md). Numeric claims above are generated from benchmark JSONs by `benchmarks/generate_presentation.py`.", "",
        ]),
        "docs/RESULTS_SUMMARY.md": "\n".join(summary) + "\n",
        "docs/INTERVIEW_NOTES.md": "\n".join(notes) + "\n",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    changes = []
    for relative, content in generated_docs().items():
        path = ROOT / relative
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != content:
            changes.append(relative)
            if not args.check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
    if changes and args.check:
        raise SystemExit("Generated docs are out of sync: " + ", ".join(changes))
    inventory, unlabeled = historical_doc_inventory()
    inventory_text = json.dumps(inventory, indent=2) + "\n"
    inventory_current = HISTORICAL_DOCS_REPORT.read_text(encoding="utf-8") if HISTORICAL_DOCS_REPORT.exists() else None
    if args.check and inventory_current != inventory_text:
        raise SystemExit("Historical-doc inventory is out of sync; run benchmarks/docs_hygiene.py")
    if args.check and unlabeled:
        raise SystemExit("Historical numeric claims lack a visible banner: " + ", ".join(unlabeled))
    print(json.dumps({"in_sync": not changes, "changed": changes}, indent=2))


if __name__ == "__main__":
    main()
