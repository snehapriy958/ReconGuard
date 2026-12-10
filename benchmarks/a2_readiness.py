"""Measure blocking, 22-feature extraction, frozen LightGBM scoring, and A2 data readiness."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import time
import shutil
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.data_and_blocking import PeakRss
from ml.candidate_generation.blocking_v1 import generate_candidates as blocking_v1
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.data_generation.generate import generate
from ml.features import embeddings, group_extractor
from ml.features.group_extractor import build_all_candidate_groups, extract_group_features

SEED = 42
RECORDS_PER_DAY = 3
SPLITS = ("train", "calibration", "val", "test")
TYPES = ("one_to_one", "one_to_many", "many_to_one")


def relationship(lids: list[str], sids: list[str]) -> str:
    if len(lids) == len(sids) == 1:
        return "one_to_one"
    return "one_to_many" if len(lids) == 1 else "many_to_one"


def positive_counts(matches: list[dict]) -> dict:
    counts = Counter()
    for match in matches:
        typ = relationship(match["ledger_ids"], match["settlement_ids"])
        counts[(match["split"], typ)] += 1
    return {split: {typ: counts[(split, typ)] for typ in TYPES} for split in SPLITS}


def candidate_label_summary(groups, positive_keys, ledger_truth, settlement_truth) -> dict:
    counts = Counter()
    cross_split = Counter()
    for group in groups:
        typ = group.relationship_type_candidate
        split_names = {str(ledger_truth.loc[x, "_split"]) for x in group.ledger_ids}
        split_names.update(str(settlement_truth.loc[x, "_split"]) for x in group.settlement_ids)
        label = int((frozenset(group.ledger_ids), frozenset(group.settlement_ids)) in positive_keys)
        if len(split_names) != 1:
            cross_split[(typ, label)] += 1
            continue
        counts[(next(iter(split_names)), typ, label)] += 1
    summary = {}
    for split in SPLITS:
        summary[split] = {}
        for typ in TYPES:
            positive = counts[(split, typ, 1)]
            negative = counts[(split, typ, 0)]
            total = positive + negative
            summary[split][typ] = {"candidate_groups": total, "positive": positive,
                                   "negative": negative,
                                   "positive_fraction": round(positive / total, 8) if total else None}
    return {"by_split_and_type": summary,
            "cross_split_excluded_from_split_class_balance": {
                typ: {"positive": cross_split[(typ, 1)], "negative": cross_split[(typ, 0)]}
                for typ in TYPES}}


def run_worker(args) -> dict:
    data_path = (Path(args.data_dir) if args.data_dir else
                 ROOT / "data" / "benchmarks" / ".scratch" / f"a2_{args.name}_seed{SEED}")
    data_path.mkdir(parents=True, exist_ok=True)
    share = args.share
    share_trials = []

    gen_start = time.perf_counter()
    with contextlib.redirect_stdout(io.StringIO()):
        generate(args.size, SEED, data_path, 1.0, share, RECORDS_PER_DAY)
    generation_seconds = time.perf_counter() - gen_start
    generation = json.loads((data_path / "_generation_summary.json").read_text(encoding="utf-8"))
    matches = json.loads((data_path / "_hidden_match_map.json").read_text(encoding="utf-8"))
    ledger = pd.read_csv(data_path / "ledger.csv")
    settlement = pd.read_csv(data_path / "settlement.csv")
    ledger_truth = pd.read_csv(data_path / "_hidden_ledger_truth.csv").set_index("ledger_id")
    settlement_truth = pd.read_csv(data_path / "_hidden_settlement_truth.csv").set_index("settlement_id")
    positive_keys = {(frozenset(m["ledger_ids"]), frozenset(m["settlement_ids"])) for m in matches}
    split_positive_groups = positive_counts(matches)
    print("A2_GENERATED " + json.dumps({"n": args.size, "structural_share": share,
          "generation_seconds": round(generation_seconds, 6), "generation": generation,
          "positive_groups_by_split_and_type": split_positive_groups,
          "data_dir": str(data_path)}), flush=True)

    stage = {}
    with PeakRss() as rss:
        started = time.perf_counter()
        v1 = blocking_v1(ledger, settlement)
        stage["v1_blocking_seconds"] = round(time.perf_counter() - started, 6)
        stage["v1_peak_working_set_mb"] = round(rss.peak / 2**20, 3)
    with PeakRss() as rss:
        started = time.perf_counter()
        v2 = generate_structural_candidates(ledger, settlement)
        stage["v2_blocking_seconds"] = round(time.perf_counter() - started, 6)
        stage["v2_peak_working_set_mb"] = round(rss.peak / 2**20, 3)
    groups = build_all_candidate_groups(v1, v2)
    labels = candidate_label_summary(groups, positive_keys, ledger_truth, settlement_truth)
    partial = {"name": args.name, "size": args.size, "seed": SEED, "noise_level": 1.0,
               "records_per_day": RECORDS_PER_DAY, "structural_share": share,
               "share_search_trials": share_trials, "data_dir": str(data_path),
               "persisted": args.persist, "generation": generation,
               "ground_truth_positive_groups_by_split_and_type": split_positive_groups,
               "blocking": {"v1_candidates": len(v1), "v2_candidates": len(v2),
                            "combined_candidates": len(groups)},
               "blocking_timings_and_memory": {k: v for k, v in stage.items()
                                               if k.startswith("v1_") or k.startswith("v2_")},
               "candidate_class_balance": labels, "blocking_complete": True,
               "feature_extraction_complete": False, "model_retrained": False}
    report_path = ROOT / "reports" / "benchmarks" / f"a2_readiness_{args.name}.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(partial, indent=2) + "\n", encoding="utf-8")
    print("A2_BLOCKED " + json.dumps({"n_v1": len(v1), "n_v2": len(v2), "n_combined": len(groups),
                                     "v1_seconds": stage["v1_blocking_seconds"],
                                     "v2_seconds": stage["v2_blocking_seconds"]}), flush=True)
    print("A2_LABELS_JSON " + json.dumps(labels), flush=True)

    fallback = object.__new__(embeddings.EmbeddingBackend)
    fallback.backend_name = "fallback_ngram_hash"
    fallback.dim = embeddings.FALLBACK_DIM
    fallback._model = None
    embeddings._shared_backend = fallback
    cache_cls = group_extractor.EmbeddingCache
    cache_path = ROOT / "data" / "benchmarks" / ".embedding_cache"
    group_extractor.EmbeddingCache = lambda backend_name: cache_cls(backend_name, cache_dir=cache_path)
    try:
        with PeakRss() as rss:
            started = time.perf_counter()
            features, feature_metadata = extract_group_features(
                groups, ledger.set_index("ledger_id"), settlement.set_index("settlement_id"),
                "description" in ledger.columns and "description" in settlement.columns)
            stage["feature_extraction_seconds"] = round(time.perf_counter() - started, 6)
            stage["feature_extraction_peak_working_set_mb"] = round(rss.peak / 2**20, 3)
    finally:
        group_extractor.EmbeddingCache = cache_cls

    bundle = joblib.load(ROOT / "models" / "reconlens_phase4_final.joblib")
    x = features[bundle["feature_cols"]].to_numpy(dtype=np.float64)
    if len(bundle["feature_cols"]) != 22:
        raise AssertionError(f"Frozen model has {len(bundle['feature_cols'])} feature columns, expected 22")
    with PeakRss() as rss:
        started = time.perf_counter()
        probabilities = bundle["model"].predict_proba(x)[:, 1]
        stage["lightgbm_scoring_seconds"] = round(time.perf_counter() - started, 6)
        stage["lightgbm_peak_working_set_mb"] = round(rss.peak / 2**20, 3)
    n_candidates = len(groups)
    for key in ("feature_extraction_seconds", "lightgbm_scoring_seconds"):
        stage[key.replace("seconds", "seconds_per_10k_candidates")] = round(stage[key] * 10000 / max(n_candidates, 1), 6)
    stage["feature_plus_scoring_seconds"] = round(stage["feature_extraction_seconds"] + stage["lightgbm_scoring_seconds"], 6)
    stage["generation_blocking_features_scoring_seconds"] = round(
        generation_seconds + stage["v1_blocking_seconds"] + stage["v2_blocking_seconds"]
        + stage["feature_extraction_seconds"] + stage["lightgbm_scoring_seconds"], 6)
    stage["whole_process_peak_working_set_mb"] = max(stage[k] for k in (
        "v1_peak_working_set_mb", "v2_peak_working_set_mb",
        "feature_extraction_peak_working_set_mb", "lightgbm_peak_working_set_mb"))
    result = {"name": args.name, "size": args.size, "seed": SEED, "noise_level": 1.0,
              "records_per_day": RECORDS_PER_DAY, "structural_share": share,
              "share_search_trials": share_trials, "data_dir": str(data_path),
              "persisted": args.persist, "generation": generation,
              "ground_truth_positive_groups_by_split_and_type": split_positive_groups,
              "blocking": {"v1_candidates": len(v1), "v2_candidates": len(v2),
                           "combined_candidates": n_candidates},
              "candidate_class_balance": labels,
              "feature_count_for_model": len(bundle["feature_cols"]),
              "extracted_dataframe_column_count_including_ids": int(features.shape[1]),
              "feature_names": list(bundle["feature_cols"]),
              "embedding_backend": feature_metadata["embedding_backend"],
              "scored_candidates": len(probabilities), "model_retrained": False,
              "blocking_complete": True, "feature_extraction_complete": True,
              "timings_and_memory": stage}
    report_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if not args.persist:
        shutil.rmtree(data_path)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--name", default="")
    parser.add_argument("--size", type=int)
    parser.add_argument("--share", type=float, default=0.14)
    parser.add_argument("--persist", action="store_true")
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--timeout-seconds", type=int, default=300)
    parser.add_argument("--case-names", default="throughput_5000,realistic_20000,structural_enriched_20000")
    parser.add_argument("--output", type=Path, default=ROOT / "reports/benchmarks/a2_readiness.json")
    args = parser.parse_args()
    if args.worker:
        print("A2_STAGE|GENERATION_STARTED", flush=True)
        result = run_worker(args)
        print("A2_RESULT_JSON " + json.dumps(result), flush=True)
        return

    cases = [
        {"name": "throughput_5000", "size": 5000, "share": 0.14, "persist": False,
         "data_dir": ""},
        {"name": "realistic_20000", "size": 20000, "share": 0.14, "persist": True,
         "data_dir": str(ROOT / "data/benchmarks/a2_realistic_20k_seed42")},
        {"name": "structural_enriched_20000", "size": 20000, "share": 0.24, "persist": True,
         "data_dir": str(ROOT / "data/benchmarks/a2_structural_enriched_20k_seed42"),
         "share_selection_report": "reports/benchmarks/a2_share_selection.json"},
    ]
    selected_names = set(args.case_names.split(","))
    cases = [case for case in cases if case["name"] in selected_names]
    report = {"seed": SEED, "records_per_day": RECORDS_PER_DAY,
              "timeout_seconds_per_dataset": args.timeout_seconds, "model_retrained": False,
              "feature_count_expected": 22, "embedding_backend_pinned": "fallback_ngram_hash",
              "cases": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for case in cases:
        log = ROOT / "logs" / f"a2_{case['name']}.log"
        log.parent.mkdir(exist_ok=True)
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", "--name", case["name"],
               "--size", str(case["size"]), "--share", str(case["share"]),
               "--timeout-seconds", str(args.timeout_seconds)]
        if case["persist"]:
            cmd += ["--persist", "--data-dir", case["data_dir"]]
        try:
            with log.open("w", encoding="utf-8") as out:
                subprocess.run(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                               timeout=args.timeout_seconds, check=True)
            line = next(x.removeprefix("A2_RESULT_JSON ") for x in log.read_text(encoding="utf-8", errors="replace").splitlines()
                        if x.startswith("A2_RESULT_JSON "))
            result = json.loads(line)
        except subprocess.TimeoutExpired:
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            partial_path = ROOT / "reports" / "benchmarks" / f"a2_readiness_{case['name']}.json"
            result = (json.loads(partial_path.read_text(encoding="utf-8")) if partial_path.exists()
                      else {"name": case["name"], "size": case["size"]})
            result.update({"timed_out": True,
                      "timeout_seconds": args.timeout_seconds,
                      "last_stage": next((x for x in reversed(lines) if x.startswith("A2_")), None),
                      "persisted_data_dir": case["data_dir"] or None, "log": str(log)})
        if case.get("share_selection_report"):
            result["share_selection_report"] = case["share_selection_report"]
            per_case_report = ROOT / "reports" / "benchmarks" / f"a2_readiness_{case['name']}.json"
            if per_case_report.exists():
                per_case = json.loads(per_case_report.read_text(encoding="utf-8"))
                per_case["share_selection_report"] = case["share_selection_report"]
                per_case_report.write_text(json.dumps(per_case, indent=2) + "\n", encoding="utf-8")
        report["cases"].append(result)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Finished A2 case {case['name']}; report updated", flush=True)


if __name__ == "__main__":
    main()
