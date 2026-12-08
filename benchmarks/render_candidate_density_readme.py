"""Render the README density-limit section from the benchmark JSON."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = "<!-- BEGIN GENERATED CANDIDATE DENSITY -->"
END = "<!-- END GENERATED CANDIDATE DENSITY -->"


def main():
    report = json.loads((ROOT / "reports/benchmarks/density_sweep.json").read_text(encoding="utf-8"))
    completed = sorted((x for x in report["results"] if not x.get("timed_out")),
                       key=lambda x: (x["four_day_window_source_records"]["many_to_one"]["mean"]
                                      + x["four_day_window_source_records"]["one_to_many"]["mean"]) / 2)
    crossing50 = report["interpolated_candidate_load_crossings"]["50"]["records_per_window"]
    crossing200 = report["interpolated_candidate_load_crossings"]["200"]["records_per_window"]
    crossing50_ci = report["interpolated_candidate_load_crossings"]["50"]["ci95"]
    crossing200_ci = report["interpolated_candidate_load_crossings"]["200"]["ci95"]
    rows = []
    for point in completed:
        window = point["four_day_window_source_records"]
        load = point["candidates_per_record"]
        mean_window = round((window["many_to_one"]["mean"] + window["one_to_many"]["mean"]) / 2, 4)
        mean_ci = load["mean_candidates_per_record_ci95"]
        p95_ci = load["p95_candidates_per_record_ci95"]
        max_ci = load["max_candidates_per_record_ci95"]
        rows.append(f"| {mean_window} | {load['mean_candidates_per_record_including_zero']} ({mean_ci[0]}–{mean_ci[1]}, n={load['mean_candidates_per_record_n']}) | {load['p95_candidates_per_record_including_zero']} ({p95_ci[0]}–{p95_ci[1]}) | {load['max_candidates_per_record']} ({max_ci[0]}–{max_ci[1]}) | {point['v2_runtime_seconds']} s | {point['peak_working_set_mb']} MB |")
    timeout = next((x for x in report["results"] if x.get("timed_out")), None)
    timeout_note = (f" The next point ({timeout['target_four_day_records']}) timed out at {timeout['timeout_seconds']} seconds; its candidate load was not measured."
                    if timeout else "")
    threshold200_text = (f"The interpolated mean-load crossing for 200 candidates per record is about {crossing200} records/window."
                         if crossing200 is not None else "No 200-candidate crossing was bracketed by completed points.")
    section = f'''{START}
The indexed structural blocker was measured on a fixed {report['span_days']}-day synthetic date span at structural share {report['structural_share']}, with no candidate caps or drops. The candidate-load crossings below are linearly interpolated between measured points and are host-specific.

**Candidate load stays under 50 per record up to about {crossing50} records per 4-day window on this host** (interpolated; 95% bootstrap CI {crossing50_ci[0]}–{crossing50_ci[1]}, n={report['interpolated_candidate_load_crossings']['50']['n_valid_bootstrap_crossings']} valid draws). {threshold200_text} 95% bootstrap CI for the 200-candidate crossing: {crossing200_ci[0]}–{crossing200_ci[1]} ({report['interpolated_candidate_load_crossings']['200']['n_valid_bootstrap_crossings']} valid draws).{timeout_note}

| Mean source rows per 4-day window | Mean candidates/record (95% CI, n) | p95 candidates/record (95% CI) | Maximum candidates/record (95% CI) | V2 runtime | Peak working set |
| ---: | ---: | ---: | ---: | ---: | ---: |
{chr(10).join(rows)}

See the full [density sweep report](reports/benchmarks/density_sweep.json). Regenerate this README block with `python benchmarks/render_candidate_density_readme.py`.
{END}'''
    readme_path = ROOT / "README.md"
    text = readme_path.read_text(encoding="utf-8")
    if START in text and END in text:
        before, rest = text.split(START, 1)
        _, after = rest.split(END, 1)
        text = before + section + after
    else:
        text = text.rstrip() + "\n\n## Candidate blocking density limit\n\n" + section + "\n"
    readme_path.write_text(text, encoding="utf-8", newline="")
    print(section)


if __name__ == "__main__":
    main()
