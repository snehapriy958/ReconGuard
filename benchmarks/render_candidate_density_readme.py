"""Render the README density-limit section from the benchmark JSON."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = "<!-- BEGIN GENERATED CANDIDATE DENSITY -->"
END = "<!-- END GENERATED CANDIDATE DENSITY -->"


def main():
    report = json.loads((ROOT / "reports/benchmarks/density_sweep.json").read_text(encoding="utf-8"))
    completed = next(x for x in report["results"] if not x.get("timed_out"))
    timed_out = next((x for x in report["results"] if x.get("timed_out")), None)
    volumes = completed["four_day_window_source_records"]
    load = completed["candidates_per_record"]
    n1n = volumes["one_to_many"]["mean"]
    nn1 = volumes["many_to_one"]["mean"]
    ci = load["mean_candidates_per_record_ci95"]
    outlier_text = (
        f"The next attempted point timed out after {timed_out['timeout_seconds']} seconds: "
        f"mean directional windows were {timed_out['partial_metadata']['four_day_window_source_records']['many_to_one']['mean']} "
        f"(N:1) and {timed_out['partial_metadata']['four_day_window_source_records']['one_to_many']['mean']} (1:N) records. "
        "Candidate count and candidate load were not returned for that point."
        if timed_out else "No higher-density timeout was recorded."
    )
    threshold_text = []
    if completed["above_50_candidates_per_record"]:
        threshold_text.append("50")
    if completed["above_200_candidates_per_record"]:
        threshold_text.append("200")
    crossed = " and ".join(threshold_text) if threshold_text else "neither"
    section = f'''{START}
The indexed structural blocker was measured on a fixed 180-day synthetic date span with structural share {report['structural_share']}. This is a measured host-and-timeout boundary, not a universal throughput guarantee.

| Completed point | Mean source rows per four-day window (N:1 / 1:N) | Candidate groups per record (mean, 95% bootstrap CI, n) | Maximum per record | V2 runtime | Peak working set | Thresholds crossed |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| {completed['target_four_day_records']} target rows | {nn1} / {n1n} | {load['mean_candidates_per_record_including_zero']} ({ci[0]}–{ci[1]}, n={load['mean_candidates_per_record_n']}) | {load['max_candidates_per_record']} | {completed['v2_runtime_seconds']} s | {completed['peak_working_set_mb']} MB | {crossed} candidates/record |

**Observed operating limit:** the largest completed point had directional window means of {nn1} and {n1n} records. {outlier_text} Do not assume densities between those observations are tractable without measuring them.

At the completed point, the candidate load exceeded the {crossed} candidates-per-record thresholds. See the full [density sweep report](reports/benchmarks/density_sweep.json) and [date-density diagnosis](reports/benchmarks/candidate_density_diagnosis.json). Regenerate this README section with `python benchmarks/render_candidate_density_readme.py`.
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
