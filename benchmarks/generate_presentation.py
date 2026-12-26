"""Generate the public README and evidence notes from benchmark JSON only."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.docs_hygiene import REPORT as HISTORICAL_DOCS_REPORT, inventory as historical_doc_inventory

BASELINE_LABELS = {
    "chosen_a2": "ReconGuard model",
    "frozen_v1": "Previous model (v1)",
    "rule_v2_exact_then_fuzzy": "Tuned rule-based matcher",
    "exact_reference_join": "Exact-ID join",
}
BASELINE_LABEL_ORDER = (
    "chosen_a2", "frozen_v1", "rule_v2_exact_then_fuzzy", "exact_reference_join",
)


def load(name: str):
    return json.loads((ROOT / "reports/benchmarks" / name).read_text(encoding="utf-8"))


def pct(x: float) -> str:
    return f"{100*x:.2f}%"


def interval(row: dict, metric: str) -> str:
    ci = row["ci95"][metric]["headline_wider"]
    return f"[{pct(ci[0])}, {pct(ci[1])}]"


def signed_range(low: float, high: float, digits: int = 2) -> str:
    if low < 0 or high < 0:
        return f"{low:.{digits}f} to {high:.{digits}f}"
    return f"[{low:.{digits}f}, {high:.{digits}f}]"


def metric_table() -> str:
    baseline = load("baselines.json")
    realistic = baseline["datasets"]["realistic"]
    systems = realistic["systems"]
    rows = ["| System | Cost units / 1,000 source records | Precision | Recall | F1 | n candidates | Evidence |",
            "|---|---:|---:|---:|---:|---:|---|"]
    for key in BASELINE_LABEL_ORDER:
        label = BASELINE_LABELS[key]
        item = systems[key]["overall"]
        ci = item["ci95"]
        cost_ci = ci["cost_per_1000_source_records"]["headline_wider"]
        rows.append(f"| {label} | {item['cost_per_1000_source_records']:.2f} [{cost_ci[0]:.2f}, {cost_ci[1]:.2f}] cost units | "
                    f"{pct(item['precision'])} {interval(item, 'precision')} | {pct(item['recall'])} {interval(item, 'recall')} | {pct(item['f1'])} {interval(item, 'f1')} | "
                    f"{item['n_candidates']:,} | [script](benchmarks/compare_baselines.py) · [JSON](reports/benchmarks/baselines.json) |")
    return "\n".join(rows)


def _db_label(value: str) -> str:
    return {"sqlite": "SQLite in-memory", "postgresql": "PostgreSQL 16"}.get(value.lower(), value)


def _stat_range(row: dict, *, digits: int = 2, suffix: str = "") -> str:
    return f"{row['p50']:.{digits}f}{suffix} ({row['min']:.{digits}f}–{row['max']:.{digits}f}{suffix})"


def _sql_range(rows: list[dict]) -> str:
    counts = [row["statement_count"] for row in rows]
    if not counts:
        return "not recorded"
    if len(set(counts)) == 1:
        return f"{counts[0]:,}"
    return f"{sum(counts) / len(counts):,.0f} ({min(counts):,}–{max(counts):,})"


def systems_summary() -> tuple[str, str]:
    """Build the public systems table exclusively from the C3 bulk report."""
    report = load("systems_c3.json")
    rows, details = [], []
    for size in ("1000", "5000", "10000", "20000"):
        result = report["matrices"]["sqlite"]["sizes"][size]
        dataset = result["dataset"]
        transactions = dataset["n_ground_truth_transactions"]
        source_records = dataset["ledger_records"] + dataset["settlement_records"]
        process = result["process_batch_seconds"]
        groups_rate = result["candidate_groups_per_second"]
        records_rate = result["source_records_per_second"]
        memory = result["peak_working_set_mb"]
        statement_count = _sql_range(result["sql_per_repeat"])
        database = _db_label(result["database"])
        repeats = process["repeat_n"]
        rows.append(
            f"| {transactions:,} transactions ({source_records:,} source records) | {database} | "
            f"{_stat_range(process, suffix=' s')} | {_stat_range(groups_rate, suffix=' groups/s')} | "
            f"{_stat_range(records_rate, suffix=' records/s')} | {_stat_range(memory, suffix=' MB')} | "
            f"{statement_count} | {repeats} |")
        stages = ", ".join(
            f"{name} {stats['p50']:.2f} s ({stats['min']:.2f}–{stats['max']:.2f})"
            for name, stats in sorted(result["stage_seconds"].items()))
        details.append(
            f"- {transactions:,} transactions on {database}: {source_records:,} source records, "
            f"{result['candidate_groups']:,} candidate groups, runtime p50/min–max "
            f"{_stat_range(process, suffix=' s')}; candidate throughput "
            f"{_stat_range(groups_rate, suffix=' groups/s')}; source throughput "
            f"{_stat_range(records_rate, suffix=' records/s')}; peak memory "
            f"{_stat_range(memory, suffix=' MB')}; SQL statements per batch {statement_count} "
            f"across n={repeats} repeats. Stage p50 seconds (min–max): {stages}.")
    table = ("| Dataset | Database | Process p50 (min–max) | Candidate groups/s p50 (min–max) | "
             "Source records/s p50 (min–max) | Peak memory MB p50 (min–max) | SQL statements/batch | Repeats |\n"
             "|---|---|---:|---:|---:|---:|---:|---:|\n" + "\n".join(rows))
    return table, "\n".join(details)


def historical_systems_tables() -> str:
    """Retain original and pre-bulk C2 runs in details, clearly labeled."""
    original = load("systems.json")
    c3 = load("systems_c3.json")

    def historical_table(mode: str, title: str, include_sql: bool = False) -> str:
        rows = []
        for size in ("1000", "5000", "10000", "20000"):
            system_run = original.get("runs", {}).get(size, {}).get(mode)
            if not system_run:
                continue
            summary = system_run["summary"]
            dataset = system_run["dataset"]
            count = dataset["ledger_records"] + dataset["settlement_records"]
            runtime = summary["process_batch_seconds"]
            records_rate = summary["records_per_second"]
            memory = summary["peak_working_set_mb"]
            database = _db_label(c3["matrices"]["sqlite"]["sizes"][size]["database"])
            extras = ""
            if include_sql:
                c2 = c3["matrices"]["sqlite"]["sizes"][size]["c2_sqlite_before"]
                extras = f" {_sql_range(c2['sql_per_repeat'])} |"
            rows.append(
                f"| {int(size):,} transactions ({count:,} source records) | {database} | "
                f"{_stat_range(runtime, suffix=' s')} | {_stat_range(records_rate, suffix=' records/s')} | "
                f"{_stat_range(memory, suffix=' MB')} | {runtime['repeat_n']} |{extras}")
        header = ("| Dataset | Database | Process p50 (min–max) | Source records/s p50 (min–max) | "
                  "Peak memory MB p50 (min–max) | Repeats |")
        separator = "|---|---|---:|---:|---:|---:|"
        if include_sql:
            header = "| Dataset | Database | Process p50 (min–max) | Source records/s p50 (min–max) | Peak memory MB p50 (min–max) | Repeats | SQL statements/batch |"
            separator = "|---|---|---:|---:|---:|---:|---:|"
        return f"### {title}\n\n{header}\n{separator}\n" + "\n".join(rows)

    return "\n\n".join((
        historical_table("before_baseline", "Original pipeline before optimization"),
        historical_table("phase_c2_after", "C2 before bulk-persistence optimization", include_sql=True),
        "Sources: `reports/benchmarks/systems.json` (original and C2 timing/throughput/memory) and `reports/benchmarks/systems_c3.json` (C2 SQL counts). These are historical before-optimization measurements."))


def systems_20k_before_after() -> str:
    report = load("systems_c3.json")
    row = report["matrices"]["sqlite"]["sizes"]["20000"]
    before = row["c2_sqlite_before"]
    before_sql = _sql_range(before["sql_per_repeat"])
    after_sql = _sql_range(row["sql_per_repeat"])
    return (f"At 20,000 transactions on {_db_label(row['database'])}, C2 before bulk persistence was "
            f"{before['process_batch_seconds']['p50']:.2f} s p50 with {before_sql} SQL statements/batch; "
            f"C3 was {row['process_batch_seconds']['p50']:.2f} s p50 with {after_sql} SQL statements/batch "
            f"(n={before['process_batch_seconds']['repeat_n']} repeats each; `systems_c3.json`).")


def opening_takeaway() -> str:
    baseline = load("baselines.json")["datasets"]["realistic"]
    chosen = baseline["systems"]["chosen_a2"]["overall"]
    rule = baseline["systems"]["rule_v2_exact_then_fuzzy"]["overall"]
    paired = baseline["paired_differences_a2_minus_baseline"]["rule_v2_exact_then_fuzzy"]
    ratio = rule["cost_per_1000_source_records"] / chosen["cost_per_1000_source_records"]
    delta = chosen["cost_per_1000_source_records"] - rule["cost_per_1000_source_records"]
    delta_ci = paired["cost_difference_per_1000_a2_minus_baseline_headline_wider_ci95"]
    auto_ci = chosen["ci95"]["auto_match_precision"]["headline_wider"]
    config = json.loads((ROOT / "configs/threshold_policy.json").read_text(encoding="utf-8"))
    weights = config["cost_assumptions"]
    return (f"On synthetic test data (n={chosen['n_candidates']:,}), the ReconGuard model had about {ratio:.0f}x lower expected cost "
            f"than the tuned rule-based matcher; auto-match precision was {pct(chosen['auto_match_precision'])} "
            f"(95% CI {pct(auto_ci[0])}–{pct(auto_ci[1])}), and the paired cost difference (model minus rule-based matcher) was "
            f"{delta:.2f} cost units per 1,000 records (95% paired CI {signed_range(*delta_ci)}; "
            f"[baseline JSON](reports/benchmarks/baselines.json)). Cost units weight false positives at "
            f"{weights['FP_COST']}, missed matches at {weights['FN_COST']}, and review at {weights['REVIEW_COST']}; "
            "they are abstract weights, not money (from `configs/threshold_policy.json`).")


def resume_facts() -> str:
    """Build interview facts directly from checked-in benchmark reports."""
    baseline = load("baselines.json")["datasets"]["realistic"]
    phase_r = load("phase_r_robustness.json")["noise_robustness"]
    systems = load("systems.json")
    systems_c3 = load("systems_c3.json")
    coverage = load("backend_coverage.json")
    chosen = baseline["systems"]["chosen_a2"]["overall"]
    v1 = baseline["systems"]["frozen_v1"]["overall"]
    noisy = phase_r["noise_levels"]["1.0"]
    facts = []

    def add(label: str, value: float, ci: list[float], n: int, dataset: str, source: str,
            *, percent: bool = False, cost_units: bool = False) -> None:
        if percent:
            show = lambda x: f"{x * 100:.2f}%"
        elif cost_units:
            show = lambda x: f"{x:.2f} cost units"
        else:
            show = lambda x: f"{x:.4f}"
        if cost_units and (ci[0] < 0 or ci[1] < 0):
            ci_display = f"{ci[0]:.2f} to {ci[1]:.2f} cost units"
        else:
            ci_display = f"[{show(ci[0])}, {show(ci[1])}]"
        facts.append((label, show(value), ci_display, n, dataset, source))

    base_dataset = (f"realistic clean fresh test, seed {baseline['seed']}; "
                    f"candidate evaluation (database not applicable), {chosen['positives']} positives")
    for metric, label, kwargs in (
        ("cost_per_1000_source_records", "Chosen A2 cost per 1,000 source records", {"cost_units": True}),
        ("precision", "Chosen A2 precision", {"percent": True}),
        ("recall", "Chosen A2 recall", {"percent": True}),
        ("f1", "Chosen A2 F1", {"percent": True}),
    ):
        add(label, chosen[metric], chosen["ci95"][metric]["headline_wider"],
            chosen["n_candidates"], base_dataset, "reports/benchmarks/baselines.json", **kwargs)
    for metric, label, kwargs in (
        ("cost_per_1000_source_records", "Frozen v1 cost per 1,000 source records", {"cost_units": True}),
        ("recall", "Frozen v1 recall", {"percent": True}),
    ):
        add(label, v1[metric], v1["ci95"][metric]["headline_wider"], v1["n_candidates"],
            base_dataset, "reports/benchmarks/baselines.json", **kwargs)
    for key, label in (("one_to_many", "Frozen A2 1:N recall at noise 1.0"),
                       ("many_to_one", "Frozen A2 N:1 recall at noise 1.0")):
        item = noisy["systems"]["frozen_a2"]["by_relationship_type"][key]
        add(label, item["recall"], item["ci95"]["recall"]["headline_wider"], item["positives"],
            f"synthetic fresh noise test, seed {noisy['seed']}, noise 1.0; positives={item['positives']}; database not applicable",
            "reports/benchmarks/phase_r_robustness.json", percent=True)
    for key, label in (("one_to_many", "1:N blocking recall at noise 1.0"),
                       ("many_to_one", "N:1 blocking recall at noise 1.0")):
        item = noisy["blocking_recall_by_relationship_type"][key]
        add(label, item["recall"], item["ci95"]["headline_wider"], item["ground_truth_groups"],
            f"synthetic fresh noise test, seed {noisy['seed']}, noise 1.0; database not applicable",
            "reports/benchmarks/phase_r_robustness.json", percent=True)

    for key, label in (("rule_v2_exact_then_fuzzy", "Rule v2"),
                       ("logistic_regression", "Logistic regression")):
        item = baseline["systems"][key]["overall"]
        add(f"{label} cost per 1,000 source records", item["cost_per_1000_source_records"],
            item["ci95"]["cost_per_1000_source_records"]["headline_wider"],
            item["n_candidates"], base_dataset, "reports/benchmarks/baselines.json", cost_units=True)
        diff = chosen["cost_per_1000_source_records"] - item["cost_per_1000_source_records"]
        paired = baseline["paired_differences_a2_minus_baseline"][key]
        ci = paired["cost_difference_per_1000_a2_minus_baseline_headline_wider_ci95"]
        add(f"Chosen A2 − {label} cost difference per 1,000 source records", diff, ci,
            item["n_candidates"], base_dataset, "reports/benchmarks/baselines.json", cost_units=True)

    c3 = systems_c3["matrices"]["sqlite"]["sizes"]["20000"]
    before = c3["c2_sqlite_before"]
    after_time = c3["process_batch_seconds"]
    before_time = before["process_batch_seconds"]
    for label, timing in (("C2 before bulk persistence", before_time),
                          ("C3 after bulk persistence", after_time)):
        facts.append((f"20,000-transaction runtime {label}",
                      f"p50 {timing['p50']:.2f} s; min–max {timing['min']:.2f}–{timing['max']:.2f} s",
                      "N/A (repeat range)", timing["repeat_n"],
                      "20,000 transactions; SQLite in-memory", "reports/benchmarks/systems_c3.json"))
    before_sql = before["sql_per_repeat"][0]["statement_count"]
    after_sql = c3["sql_per_repeat"][0]["statement_count"]
    for label, count in (("C2 before bulk persistence", before_sql),
                         ("C3 after bulk persistence", after_sql)):
        facts.append((f"20,000-transaction SQL statements per batch {label}", f"{count:,}",
                      "N/A (SQL count, not an interval)", before_time["repeat_n"],
                      "20,000 transactions; SQLite in-memory", "reports/benchmarks/systems_c3.json"))

    conservation = systems["conservation_invariant"]
    facts.append(("Conservation invariant", f"{conservation['held']}/{conservation['out_of']} batches held",
                  "N/A (invariant check)", conservation["out_of"],
                  "Generated varied-size batches", "reports/benchmarks/systems.json"))
    cov = coverage["totals"]
    facts.append(("Backend line coverage", f"{cov['percent_covered']:.2f}%", "N/A (test-run measurement)",
                  cov["num_statements"], "Backend code; pytest -m not slow",
                  "reports/benchmarks/backend_coverage.json"))

    rows = ["# Resume facts", "", "Generated from benchmark JSONs by `benchmarks/generate_presentation.py`. Bootstrap intervals use the wider reported 95% CI; timing rows show repeat ranges.",
            "", "**Speed measurements are SQLite in-memory; PostgreSQL has not yet been measured.**", "",
            "Costs are abstract cost units from the configured FP:FN:review weighting, not currency. The interval column uses a bootstrap CI where available; otherwise it states the reported range or why a CI does not apply.", "",
            "| Result | Value | 95% CI / range | n | Database / dataset | Source JSON |",
            "|---|---:|---:|---:|---|---|"]
    rows.extend(f"| {label} | {value} | {ci} | {n:,} | {dataset} | [`{source.split('/')[-1]}`]({source}) |"
                for label, value, ci, n, dataset, source in facts)
    rows.extend(["", f"The 20,000-transaction C2 and C3 timing and SQL counts each use {before_time['repeat_n']} repeats for each version, as recorded in `reports/benchmarks/systems_c3.json`.",
                 "Refresh the committed coverage snapshot with `python -m pytest -m \"not slow\" --cov=backend --cov-report=json:reports/benchmarks/backend_coverage.json`, then regenerate this page. CI writes its transient report to ignored `coverage-ci.json` so it cannot change this snapshot.", ""])
    return "\n".join(rows)


def generated_docs() -> dict[str, str]:
    baseline = load("baselines.json")
    real = baseline["datasets"]["realistic"]
    a2 = real["systems"]["chosen_a2"]["overall"]
    density = load("density_sweep.json")
    crossing = density["interpolated_candidate_load_crossings"]["50"]
    diagnosis = load("phase_s2_structural_recall_validation.json")
    val = diagnosis["by_relationship_type"]
    threshold = load("a2_validation_fix_comparison.json")["final_choice"]["thresholds"]
    phase_r = load("phase_r_robustness.json")
    robust = phase_r["noise_robustness"]
    cost_decomp = phase_r["validation_cost_decomposition"]
    ablations = phase_r["feature_group_ablations"]
    def ci_num(row: dict, metric: str, digits: int = 4) -> str:
        ci = row["ci95"][metric]["headline_wider"]
        return f"{row[metric]:.{digits}f} [{ci[0]:.{digits}f}, {ci[1]:.{digits}f}]"
    robustness_overall_rows = []
    robustness_type_rows = []
    blocking_rows = []
    for noise, batch in sorted(robust["noise_levels"].items(), key=lambda pair: float(pair[0])):
        for system, report in batch["systems"].items():
            overall = report["overall"]
            fp_ci = overall["auto_match_false_positive_count_ci95"]["headline_wider"]
            robustness_overall_rows.append(
                f"| {noise} | {system} | {overall['n_candidates']} ({overall['positives']} positive) | "
                f"{ci_num(overall, 'precision')} | {ci_num(overall, 'recall')} | {ci_num(overall, 'f1')} | "
                f"{ci_num(overall, 'cost_per_1000_source_records', 2)} | "
                f"{overall['auto_match_false_positive_count']} [{fp_ci[0]:.0f}, {fp_ci[1]:.0f}] |")
            for typ, metric in report["by_relationship_type"].items():
                type_fp_ci = metric["auto_match_false_positive_count_ci95"]["headline_wider"]
                robustness_type_rows.append(
                    f"| {noise} | {system} | {typ} | {metric['n_candidates']} ({metric['positives']} positive) | "
                    f"{ci_num(metric, 'precision')} | {ci_num(metric, 'recall')} | {ci_num(metric, 'f1')} | "
                    f"{ci_num(metric, 'cost_per_1000_source_records', 2)} | "
                    f"{metric['auto_match_false_positive_count']} [{type_fp_ci[0]:.0f}, {type_fp_ci[1]:.0f}] |")
        for typ, item in batch["blocking_recall_by_relationship_type"].items():
            ci = item["ci95"]["headline_wider"]
            blocking_rows.append(f"| {noise} | {typ} | {item['recovered_groups']}/{item['ground_truth_groups']} | "
                                 f"{pct(item['recall'])} [{pct(ci[0])}, {pct(ci[1])}] |")
    cost_rows = []
    for typ, item in cost_decomp["by_relationship_type"].items():
        ci_row = cost_decomp["headline_wider_ci95"][typ]
        cells = []
        for name in ("false_positive_cost", "false_negative_cost", "review_cost", "total_cost"):
            key = f"{name}_per_1000_source_records"
            ci = ci_row[key]
            value = item["total_cost_per_1000_source_records"] if name == "total_cost" else item[key]
            cells.append(f"{value:.2f} [{ci[0]:.2f}, {ci[1]:.2f}]")
        cost_rows.append(f"| {typ} | {item['n_candidates']} ({item['positives']} positive) | "
                         f"{item['false_positive_auto_count']} | {item['positive_no_match_count']} | "
                         f"{item['review_candidate_count']} | " + " | ".join(cells) + " |")
    ablation_rows = []
    for name, item in ablations["ablations"].items():
        delta = item["paired_difference_ablation_minus_full_a2"]
        ci = item["paired_difference_headline_wider_ci95"]
        recall_deltas = "; ".join(
            f"{typ} {delta[f'recall_{typ}']*100:+.2f} pp {signed_range(ci[f'recall_{typ}'][0]*100, ci[f'recall_{typ}'][1]*100)}"
            for typ in ("one_to_one", "one_to_many", "many_to_one"))
        ablation_rows.append(f"| {name} | {delta['cost_per_1000_source_records']:+.2f} "
            f"{signed_range(*ci['cost_per_1000_source_records'])} | "
            f"{recall_deltas} | {delta['roc_auc']:+.6f} {signed_range(ci['roc_auc'][0], ci['roc_auc'][1], digits=6)} |")
    noise_rows = robust["noise_levels"]
    clean_level, hardest_level = noise_rows["0.0"], noise_rows["1.0"]
    a2_hard = hardest_level["systems"]["frozen_a2"]["overall"]
    a2_hard_cost_ci = a2_hard["ci95"]["cost_per_1000_source_records"]["headline_wider"]
    docker_before = phase_r["before_dockerignore"]
    docker_after = phase_r["after_dockerignore"]
    docker_error = phase_r["postgresql_16_benchmark"].get("exact_start_error") or "Docker Engine error not captured."
    systems_table, systems_detail = systems_summary()
    test_summary = load("test_suite_summary.json")
    test_counts = test_summary["pytest"]["counts"]
    coverage = load("backend_coverage.json")["totals"]
    systems_history = historical_systems_tables()
    systems_20k_delta = systems_20k_before_after()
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
        "# Results summary", "", "Generated from benchmark JSON files. Costs are abstract cost units from FP/FN/review weighting, not money. Intervals are the wider of the anchor-transaction and date-block bootstrap intervals unless otherwise stated.", "",
        "## Reader-facing baseline labels", "",
        "| Reader-facing label | Internal baseline key |", "|---|---|",
        *[f"| {BASELINE_LABELS[key]} | `{key}` |" for key in BASELINE_LABEL_ORDER], "",
        "## Chosen A2 on the realistic fresh test batch", "",
        f"- Cost per 1,000 source records: {a2['cost_per_1000_source_records']:.2f} cost units; 95% CI {signed_range(*a2['ci95']['cost_per_1000_source_records']['headline_wider'])} cost units; n={a2['n_candidates']} candidates.",
        f"- Recall: {pct(a2['recall'])}; 95% CI {interval(a2, 'recall')}; n={a2['positives']} positive candidate groups.",
        f"- F1: {pct(a2['f1'])}; 95% CI {interval(a2, 'f1')}; n={a2['n_candidates']} candidates.",
        f"- Precision: {pct(a2['precision'])}; 95% CI {interval(a2, 'precision')}; n={a2['n_candidates']} candidates.",
        "- JSON: `reports/benchmarks/baselines.json`; producing script: `benchmarks/compare_baselines.py`; reproduce with `python benchmarks/compare_baselines.py --allow-repeat` after the first guarded run (the script logs the override).", "",
        "## Structural validation diagnosis", "",
        "| Relationship | Positive groups | Not generated | Below LOW | Review | Above HIGH | Auto recall and wider 95% CI |",
        "|---|---:|---:|---:|---:|---:|---:|", *structural_lines,
        "\nJSON: `reports/benchmarks/phase_s2_structural_recall_validation.json`; producing script: `benchmarks/diagnose_structural_recall_s2.py`; reproduce with `python benchmarks/diagnose_structural_recall_s2.py`.", "",
        "## Candidate-density operating point", "",
        f"- On synthetic data, average candidate load stays below 50 candidates per source record up to about {crossing['records_per_window']:.2f} source records per four-day window (interpolated; bootstrap 95% CI {crossing['ci95']}; n={crossing['n_valid_bootstrap_crossings']} resamples). Production would need partitioned blocking for denser windows.",
        "- JSON: `reports/benchmarks/density_sweep.json`; producing script: `benchmarks/density_sweep.py`; reproduce with `python benchmarks/density_sweep.py --seed 42 --structural-share 0.14 --targets 16,24,32,48,64 --timeout-seconds 300`.", "",
        "## Systems benchmark: C3 bulk persistence", "", systems_table, "", systems_detail,
        "- C3 systems JSON: `reports/benchmarks/systems_c3.json`; SQLite in-memory; 3 repeats per size.", "",
        "## Before optimization (historical measurements)", "", systems_history, "",
        "## API and conservation measurements", "", *api_lines,
        "", "API and conservation JSON: `reports/benchmarks/systems.json`; system throughput and SQL reproduction details are in `reports/benchmarks/systems_c3.json`.", "",
        "## Validation policy", "",
        f"- Validation-selected policy thresholds: LOW={threshold['low']}, HIGH={threshold['high']}; sourced from `reports/benchmarks/a2_validation_fix_comparison.json`.",
        "- This validation comparison does not replace the frozen fresh-test evaluations.", "",
        "## Phase R robustness and validation cost", "",
        f"- Fresh-batch noise study: training noise level {robust['training_data_noise_level']}; each new batch uses {robust['ground_truth_transactions_per_batch']:,} transactions, structural share {robust['structural_share']:.2f}, and {robust['records_per_day']} records/day. Seeds, candidate counts, per-type scores, blocking recall and wider cluster-bootstrap 95% CIs are in `reports/benchmarks/phase_r_robustness.json`.",
        f"- At noise {hardest_level['noise_level']:.2f}, frozen A2 cost was {a2_hard['cost_per_1000_source_records']:.2f} cost units per 1,000 source records (95% CI {a2_hard_cost_ci} cost units; n={a2_hard['n_candidates']} candidates). The full curve is shown in [phase-r-noise-robustness.png](assets/phase-r-noise-robustness.png).",
        f"- Cost is abstract cost units, not money: FP = {cost_decomp['costs']['false_positive']} per auto-match false positive; FN = {cost_decomp['costs']['false_negative_no_match']} per positive routed NO_MATCH; review = {cost_decomp['costs']['review']} per review candidate. See the table below for per-type contributions.",
        "| Relationship | n (positive) | FP count | FN NO_MATCH count | Review count | FP cost units/1,000 [95% CI] | FN cost units/1,000 [95% CI] | Review cost units/1,000 [95% CI] | Total cost units/1,000 [95% CI] |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|", *cost_rows, "",
        f"### Robustness metrics (all CIs are the wider of {robust['bootstrap_resamples']:,}-resample anchor-ID and 14-day-block bootstrap)", "",
        "| Noise | System | n (positive) | Precision [95% CI] | Recall [95% CI] | F1 [95% CI] | Cost units/1,000 [95% CI] | Auto FP count [95% CI] |",
        "|---:|---|---:|---:|---:|---:|---:|---:|", *robustness_overall_rows, "",
        "### Per relationship type", "",
        "| Noise | System | Relationship | n (positive) | Precision [95% CI] | Recall [95% CI] | F1 [95% CI] | Cost units/1,000 [95% CI] | Auto FP [95% CI] |",
        "|---:|---|---|---:|---:|---:|---:|---:|---:|", *robustness_type_rows, "",
        "### Blocking recall", "",
        "| Noise | Relationship | Recovered / true | Recall [95% CI] |", "|---:|---|---:|---:|", *blocking_rows, "",
        "### Feature-group ablations (validation only; not shipped)", "",
        "Positive cost deltas mean higher cost than full A2; negative recall deltas mean lower recall. Hyperparameters and thresholds are fixed to the frozen model/policy.",
        "| Features removed | Δ cost units/1,000 [95% CI] | Δ recall by type [95% CI] | Δ ROC-AUC [95% CI] |",
        "|---|---:|---|---:|", *ablation_rows, "",
        f"- Docker context payload file-size sum: {docker_before['bytes']:,} bytes ({docker_before['gib']:.3f} GiB) before `.dockerignore`, {docker_after['bytes']:,} bytes ({docker_after['gib']:.3f} GiB) after; this is a workspace file-size sum, not Docker CLI transfer bytes.",
        f"- PostgreSQL 16 benchmark was not run because Compose could not reach Docker Engine: `{docker_error}`. SQLite results are not substituted.",
        "- Reproduce the data and checks with `benchmarks/phase_r_robustness.py`, `benchmarks/phase_r_feature_ablations.py`, and `benchmarks/phase_r_cost_decomposition.py`; full commands and generated results are in `reports/benchmarks/phase_r_robustness.json`.", "",
    ]
    notes = [
        "# Interview notes", "", "Generated from the repository's benchmark reports; use the linked JSONs as the source of truth.", "",
        "## Class-balance bug", "",
        f"The first pooled candidate construction had cross-split negatives excluded, inflating the labeled-pool positive rate. See `reports/benchmarks/class_balance_bias.json` for measured split counts and rates, and `reports/benchmarks/a2_independent_batches_ngram.json` for independent per-split batches.", "",
        "## Calibration and thresholds", "",
        f"The chosen policy uses LOW={threshold['low']} and HIGH={threshold['high']}, derived from the validation cost comparison in `reports/benchmarks/a2_validation_fix_comparison.json`. Costs use abstract units with FP={cost_decomp['costs']['false_positive']}, FN={cost_decomp['costs']['false_negative_no_match']}, and review={cost_decomp['costs']['review']} weights; they are not currency. Calibration comparisons and the uncalibrated choice are recorded there; the policy maps low probabilities to no-match, middle probabilities to review, and high probabilities to auto-match.", "",
        "## Density limit", "",
        f"On synthetic data, average candidate load stays below 50 candidates per source record up to about {crossing['records_per_window']:.2f} source records per four-day window. Production would need partitioned blocking for denser windows; this is an interpolated operating point, not a universal capacity guarantee. See `reports/benchmarks/density_sweep.json` (95% bootstrap interval {crossing['ci95']}).", "",
        "## Structural recall diagnosis", "",
        *structural_lines,
        "", "The full counts, probability distributions, uncertainty and missed-group records are in `reports/benchmarks/phase_s2_structural_recall_validation.json`.", "",
        "## Rule-baseline redesign", "",
        f"The first Phase B test batch informed the redesign; the newer fresh batch is the clean evaluation for the revised rules. The rule-v2 semantics and paired comparisons are documented in `reports/benchmarks/baselines.json` under methodology and paired differences. Costs use abstract cost units with weights FP={cost_decomp['costs']['false_positive']}, FN={cost_decomp['costs']['false_negative_no_match']}, and review={cost_decomp['costs']['review']}; they do not represent money.", "",
        "## Phase R robustness and cost", "",
        f"Training noise was {robust['training_data_noise_level']}. Across the fresh test noise levels, frozen A2 cost at noise {hardest_level['noise_level']:.2f} was {a2_hard['cost_per_1000_source_records']:.2f} cost units per 1,000 source records (95% CI {a2_hard_cost_ci} cost units, n={a2_hard['n_candidates']} candidate groups). Structural blocking recall and model recall are separated in `reports/benchmarks/phase_r_robustness.json`; on the highest noise batch, 1:many blocking recovered {hardest_level['blocking_recall_by_relationship_type']['one_to_many']['recovered_groups']} of {hardest_level['blocking_recall_by_relationship_type']['one_to_many']['ground_truth_groups']} groups while A2's downstream per-type recall is shown alongside it.", "",
        f"On validation, the largest cost component was `{cost_decomp['dominant_component_overall']}` and the highest-cost relationship type was `{cost_decomp['dominant_type_by_total_cost']}`. The component decomposition uses the frozen ({cost_decomp['low_threshold']:.6f}, {cost_decomp['high_threshold']:.2f}) policy, not fresh test outcomes.",
        "The feature ablations were retrained only on train and evaluated only on validation with fixed thresholds; they are diagnostic, not shipped. The strongest cost increase was the structural-feature ablation, which also shifted recall differently by relationship type. See the paired intervals in `reports/benchmarks/phase_r_robustness.json`.",
        f"Docker context payload file-size sum fell from {docker_before['gib']:.3f} GiB to {docker_after['gib']:.3f} GiB under `.dockerignore`. PostgreSQL benchmarking was blocked by Docker Engine availability; the exact error and log are included in the report.", "",
    ]
    return {
        "README.md": "\n".join([
            "# ReconGuard", "", "ReconGuard helps finance teams reconcile ledger entries with bank and payment settlement records, including one-to-one matches and transactions split or grouped across records. It blocks plausible candidates, scores them, routes uncertain decisions for review, and keeps an append-only audit trail. The reported evaluation uses synthetic test data.", "",
            opening_takeaway(), "",
            "## Architecture", "", "```mermaid", "flowchart TB\n  CSV[Ledger + settlement CSV] --> API[FastAPI validation]\n  API --> Block[Blocking V1 + indexed V2]\n  Block --> Features[Deterministic feature extraction]\n  Features --> Model[LightGBM + fixed policy]\n  Model --> Decisions[Immutable decisions]\n  Decisions --> Review[Review queue]\n  Decisions --> Audit[Append-only audit]\n  API <--> DB[(PostgreSQL)]\n  Web[Next.js] --> API", "```", "",
            "Stack: FastAPI, LightGBM, Next.js, PostgreSQL. The local demo and reported pipeline benchmarks use SQLite; PostgreSQL is not yet measured.",
            f"Backend checks: {test_counts['passed']} passed, {test_counts['skipped']} skipped, {test_counts['deselected']} deselected; line coverage {coverage['percent_covered']:.2f}% across {coverage['num_statements']:,} statements. Sources: [test suite report](reports/benchmarks/test_suite_summary.json), [coverage report](reports/benchmarks/backend_coverage.json).", "",
            "## Key results", "", metric_table(), "", "Costs are abstract cost units, not money: the configured weights are 10 for a false positive, 3 for a missed match, and 1 for a review, read from `configs/threshold_policy.json`. The comparison and uncertainty intervals are generated from benchmark JSONs; details are in [Results summary](docs/RESULTS_SUMMARY.md).", "",
            "| Reader-facing name | Internal report key |", "|---|---|",
            *[f"| {BASELINE_LABELS[key]} | `{key}` |" for key in BASELINE_LABEL_ORDER], "",
            "## Systems performance: C3 bulk persistence", "", systems_20k_delta, "", systems_table, "",
            "The local demo and reported pipeline benchmarks use SQLite; PostgreSQL is not yet measured. Runtime and throughput show p50 with min–max across the 3 repeats, not confidence intervals. Full stage breakdown, SQL counts and C2 comparison are in [systems_c3.json](reports/benchmarks/systems_c3.json); API load and conservation results are in [systems.json](reports/benchmarks/systems.json).", "",
            "## Known limitations", "", "- Evaluation data is synthetic; real-world generalization is unmeasured.",
            f"- In these synthetic batches, the average stayed below 50 candidates per source record up to about {crossing['records_per_window']:.2f} source records in a four-day window. Denser production traffic would need partitioned blocking.",
            f"- Structural validation recall: {structural_limit}. F1 counts review-routed matches as misses; see [Results summary](docs/RESULTS_SUMMARY.md) for methodology and intervals.",
            "- Authentication is not implemented.", "- Batch processing is synchronous.", "",
            "## Quickstart", "", "Commands below are shown for Windows PowerShell.", "",
            "### Local Python", "",
            "This local path uses a SQLite database file in the repository and API port 8000. Run the API commands from the repository root:", "",
            "```powershell\npython -m venv .venv\n.venv\\Scripts\\python.exe -m pip install -r requirements.txt\n$env:DATABASE_URL = 'sqlite:///./reconguard.db'\n.venv\\Scripts\\python.exe -m uvicorn backend.app.api.main:app --reload\n```", "",
            "In a separate PowerShell window, install and start the frontend:", "",
            "```powershell\ncd frontend\nnpm ci\n$env:NEXT_PUBLIC_API_BASE_URL = 'http://127.0.0.1:8000'\nnpm run dev\n```", "",
            "Open `http://localhost:3000/batches` and `http://localhost:3000/model-evaluation`. Check and load a demo scenario from a third PowerShell window:", "",
            "```powershell\nInvoke-RestMethod -Uri http://127.0.0.1:8000/health\n# Expected JSON: {\"status\":\"ok\"}\nInvoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/demo-datasets/clean-settlement/process | ConvertTo-Json -Depth 8\n```", "",
            "The API explicitly uses a repository-local SQLite file so an inherited machine-level `DATABASE_URL` cannot redirect the local demo to an external database. Local path verification: **tested on Windows, 2026-12-10, from a committed-state clean clone**.", "",
            "### Docker", "",
            "Run from the repository root in PowerShell. The Docker path is **not yet verified** because Docker Engine is unavailable.", "",
            "```powershell\ndocker compose up --build\n```", "",
            "Leave that terminal running. In a second PowerShell window, check the API and process a bundled demo scenario:", "",
            "```powershell\nInvoke-RestMethod -Uri http://localhost:8010/health\n# Expected JSON: {\"status\":\"ok\"}\nInvoke-RestMethod -Method Post -Uri http://localhost:8010/demo-datasets/clean-settlement/process | ConvertTo-Json -Depth 8\n```", "",
            "In a third PowerShell window, install and start the frontend:", "",
            "```powershell\ncd frontend\nnpm ci\n$env:NEXT_PUBLIC_API_BASE_URL = 'http://localhost:8010'\nnpm run dev\n```", "",
            "Open http://localhost:3000. The Compose startup runs Alembic migrations before starting the API. The Docker health check, demo request, and frontend install/dev steps are not yet verified because Docker Engine is unavailable.", "",
            "## Screenshots", "", "![Batch dashboard](docs/assets/batch-dashboard.png)", "",
            "![Decision detail](docs/assets/decision-detail.png)", "",
            "![Review queue](docs/assets/review-queue.png)", "",
            "![Exception intelligence](docs/assets/exception-intelligence.png)", "",
            "## More evidence", "", "See [Results summary](docs/RESULTS_SUMMARY.md), [interview notes](docs/INTERVIEW_NOTES.md), [evaluation protocol](docs/EVALUATION_PROTOCOL.md), and [baseline details](docs/BASELINES.md). Numeric claims above are generated from benchmark JSONs by `benchmarks/generate_presentation.py`.", "",
        ]),
        "docs/RESULTS_SUMMARY.md": "\n".join(summary) + "\n",
        "docs/INTERVIEW_NOTES.md": "\n".join(notes) + "\n",
        "docs/RESUME_FACTS.md": resume_facts(),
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
    raise SystemExit("Legacy documentation renderer retired. See BENCHMARKS.md and the preserved benchmark JSON files.")
