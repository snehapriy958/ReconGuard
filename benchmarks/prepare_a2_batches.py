"""Generate, block, label, and feature each independent A2 split batch.

Each split is isolated in a subprocess. Feature parquet files are content-addressed
and may be reused after an interrupted run when the manifest hash still matches.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pandas as pd
import joblib
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEFAULT_EMBEDDING_BACKEND = "sentence-transformers/all-MiniLM-L6-v2"
SPLIT_CONFIGS = {
    "realistic": {"share": 0.14, "sizes": {"train": 10000, "calibration": 2000, "val": 3000, "test": 5000}},
    "structural_enriched": {"share": 0.26, "sizes": {"train": 10000, "calibration": 2000, "val": 3000, "test": 5000}},
}
ID_BASE = {"realistic": 0, "structural_enriched": 100000}
SPLIT_ORDER = ("train", "calibration", "val", "test")


def derived_seed(root_seed: int, dataset: str, split: str) -> int:
    digest = hashlib.sha256(f"{root_seed}:{dataset}:{split}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def hash_inputs(data_dir: Path, split: str, seed: int, size: int, share: float,
                rpd: int, backend: str, noise_level: float = 1.0) -> str:
    digest = hashlib.sha256()
    for name in ("ledger.csv", "settlement.csv", "_hidden_ledger_truth.csv",
                 "_hidden_settlement_truth.csv", "_hidden_match_map.json"):
        digest.update(name.encode())
        digest.update((data_dir / name).read_bytes())
    for name in ("ml/data_generation/generate.py", "ml/candidate_generation/blocking_v1.py",
                 "ml/candidate_generation/blocking_v2.py", "ml/features/group_extractor.py",
                 "ml/features/embeddings.py"):
        digest.update(Path(ROOT / name).read_bytes())
    digest.update(json.dumps({"split": split, "seed": seed, "size": size, "share": share,
                              "records_per_day": rpd, "noise_level": noise_level,
                              "embedding_backend": backend,
                              "feature_schema": 22}, sort_keys=True).encode())
    return digest.hexdigest()


def prewarm_embeddings(cache_cls, backend, ledger: pd.DataFrame, settlement: pd.DataFrame,
                       cache_dir: Path) -> None:
    """Batch-cache texts before row-wise feature extraction to avoid singleton transformer calls."""
    from ml.features.normalize import normalize_vendor

    texts = set()
    for frame in (ledger, settlement):
        for value in frame["vendor_name"].dropna().astype(str):
            texts.add(normalize_vendor(value))
        if "description" in frame:
            texts.update(value for value in frame["description"].dropna().astype(str) if value)
    texts.discard("")
    cache = cache_cls(backend.backend_name, cache_dir=cache_dir)
    missing = sorted(text for text in texts if cache.get(text) is None)
    for start in range(0, len(missing), 128):
        batch = missing[start:start + 128]
        if backend._model is not None:
            vectors = backend._model.encode(batch, batch_size=128, convert_to_numpy=True,
                normalize_embeddings=True, show_progress_bar=False)
        else:
            vectors = [backend.encode(text) for text in batch]
        for text, vector in zip(batch, vectors):
            cache.put(text, vector)
    cache.flush()


def worker(args: argparse.Namespace) -> dict:
    os.environ["RECONGUARD_EMBEDDING_BACKEND"] = args.embedding_backend
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from ml.data_generation.generate import generate
    from ml.candidate_generation.blocking_v1 import generate_candidates as blocking_v1
    from ml.candidate_generation.blocking_v2 import generate_structural_candidates
    from ml.features import embeddings, group_extractor
    from ml.features.group_extractor import build_all_candidate_groups, extract_group_features

    data_dir = Path(args.data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    generate(args.size, args.seed, data_dir, args.noise_level, args.share, args.records_per_day,
             independent_split=args.split, id_offset=args.id_offset)
    generation = json.loads((data_dir / "_generation_summary.json").read_text(encoding="utf-8"))
    ledger, settlement = pd.read_csv(data_dir / "ledger.csv"), pd.read_csv(data_dir / "settlement.csv")
    ledger_truth = pd.read_csv(data_dir / "_hidden_ledger_truth.csv").set_index("ledger_id")
    settlement_truth = pd.read_csv(data_dir / "_hidden_settlement_truth.csv").set_index("settlement_id")
    match_map = json.loads((data_dir / "_hidden_match_map.json").read_text(encoding="utf-8"))
    positive_keys = {(frozenset(m["ledger_ids"]), frozenset(m["settlement_ids"])) for m in match_map}

    started = time.perf_counter()
    v1 = blocking_v1(ledger, settlement)
    v2 = generate_structural_candidates(ledger, settlement)
    from ml.features.group_extractor import build_all_candidate_groups
    groups = build_all_candidate_groups(v1, v2)
    blocking_seconds = time.perf_counter() - started
    candidate_keys = {(frozenset(group.ledger_ids), frozenset(group.settlement_ids)) for group in groups}
    true_by_type, recovered_by_type = Counter(), Counter()
    truth_rows_by_type = {typ: [] for typ in ("one_to_one", "one_to_many", "many_to_one")}
    source_date = dict(zip(ledger.ledger_id.astype(str), pd.to_datetime(ledger.txn_date)))
    source_date.update(dict(zip(settlement.settlement_id.astype(str), pd.to_datetime(settlement.txn_date))))
    date_origin = min(source_date.values())
    for truth in match_map:
        n_ledger, n_settlement = len(truth["ledger_ids"]), len(truth["settlement_ids"])
        rel = "one_to_many" if n_ledger == 1 and n_settlement > 1 else (
            "many_to_one" if n_ledger > 1 and n_settlement == 1 else "one_to_one")
        if rel in ("one_to_one", "one_to_many", "many_to_one"):
            true_by_type[rel] += 1
            recovered = ((frozenset(truth["ledger_ids"]),
                          frozenset(truth["settlement_ids"])) in candidate_keys)
            recovered_by_type[rel] += recovered
            transaction_ids = {str(ledger_truth.loc[x, "_gt_txn_id"]) for x in truth["ledger_ids"]}
            transaction_ids |= {part for x in truth["settlement_ids"]
                                for part in str(settlement_truth.loc[x, "_gt_txn_id"]).split("|")}
            truth_date = min(source_date[x] for x in (*truth["ledger_ids"], *truth["settlement_ids"]))
            truth_rows_by_type[rel].append({"recovered": int(recovered),
                "anchor": min(transaction_ids), "date_block": str((truth_date - date_origin).days // 14)})
    blocking_ci = {}
    rng_block = np.random.default_rng(args.seed + 91)
    for typ, rows in truth_rows_by_type.items():
        blocking_ci[typ] = {}
        for unit, key in (("anchor_transaction_id", "anchor"), ("14_day_date_block", "date_block")):
            keys = np.asarray([row[key] for row in rows], dtype=str)
            found = np.asarray([row["recovered"] for row in rows], dtype=np.float64)
            unique, inv = np.unique(keys, return_inverse=True)
            draws = []
            for _ in range(1000):
                multiplicity = np.bincount(rng_block.integers(0, len(unique), size=len(unique)),
                                           minlength=len(unique))[inv]
                draws.append(float((multiplicity * found).sum() / max(multiplicity.sum(), 1)))
            blocking_ci[typ][unit] = np.quantile(draws, [.025, .975]).tolist()
        a, b = blocking_ci[typ]["anchor_transaction_id"], blocking_ci[typ]["14_day_date_block"]
        blocking_ci[typ]["headline_wider"] = [min(a[0], b[0]), max(a[1], b[1])]

    labels, relation_types, txn_ids, ledger_ids, settlement_ids, anchor_ids = [], [], [], [], [], []
    degree = Counter()
    for group in groups:
        labels.append(int((frozenset(group.ledger_ids), frozenset(group.settlement_ids)) in positive_keys))
        relation_types.append(group.relationship_type_candidate)
        ledger_ids.append("|".join(group.ledger_ids))
        settlement_ids.append("|".join(group.settlement_ids))
        anchor_ids.append(min(str(ledger_truth.loc[x, "_gt_txn_id"]) for x in group.ledger_ids))
        degree.update((*group.ledger_ids, *group.settlement_ids))
        txn_ids.append(sorted({str(ledger_truth.loc[x, "_gt_txn_id"]) for x in group.ledger_ids}
                              | {part for x in group.settlement_ids
                                 for part in str(settlement_truth.loc[x, "_gt_txn_id"]).split("|")}))
    pos_by_type, total_by_type = Counter(), Counter()
    for label, typ in zip(labels, relation_types):
        total_by_type[typ] += 1
        pos_by_type[typ] += label
    n_records = len(ledger) + len(settlement)
    all_transactions = sorted({tx for row in txn_ids for tx in row})
    transaction_index = {tx: i for i, tx in enumerate(all_transactions)}
    width = max(map(len, txn_ids))
    candidate_tx_index = np.zeros((len(txn_ids), width), dtype=np.int32)
    candidate_tx_valid = np.zeros((len(txn_ids), width), dtype=bool)
    for i, row in enumerate(txn_ids):
        candidate_tx_index[i, :len(row)] = [transaction_index[x] for x in row]
        candidate_tx_valid[i, :len(row)] = True
    label_array = np.asarray(labels, dtype=np.float64)
    rng_ci = np.random.default_rng(args.seed + 17)
    rate_draws, degree_draws = [], []
    degree_array = np.asarray([degree.get(str(x), 0) for x in
        list(ledger.ledger_id.astype(str)) + list(settlement.settlement_id.astype(str))], dtype=np.float64)
    for _ in range(1000):
        multiplicity = np.bincount(rng_ci.integers(0, len(all_transactions), size=len(all_transactions)),
                                   minlength=len(all_transactions))
        candidate_weights = (multiplicity[candidate_tx_index] * candidate_tx_valid).sum(axis=1) / candidate_tx_valid.sum(axis=1)
        rate_draws.append(float(np.average(label_array, weights=candidate_weights)))
        degree_draws.append(float(degree_array[rng_ci.integers(0, len(degree_array), size=len(degree_array))].mean()))
    positive_ci = np.quantile(rate_draws, [.025, .975]).tolist()
    degree_ci = np.quantile(degree_draws, [.025, .975]).tolist()
    candidate_counts = {"candidate_groups": len(groups), "positive": sum(labels),
                        "negative": len(labels) - sum(labels),
                        "positive_rate": sum(labels) / max(len(labels), 1),
                        "positive_rate_ci95": positive_ci, "positive_rate_bootstrap_resamples": 1000,
                        "positive_rate_bootstrap_unit": "ground-truth transaction ID; mean member multiplicity",
                        "candidate_groups_per_source_record": len(groups) / max(n_records, 1),
                        "record_degree_mean": sum(degree.values()) / max(n_records, 1),
                        "record_degree_mean_ci95": degree_ci,
                        "record_degree_bootstrap_resamples": 1000,
                        "record_degree_bootstrap_unit": "source record",
                        "record_degree_p95_including_zero": float(pd.Series(
                            [*degree.values(), *([0] * (n_records - len(degree))) ]).quantile(.95)),
                        "record_degree_max": max(degree.values(), default=0),
                        "by_relationship_type": {typ: {"candidates": total_by_type[typ],
                            "positives": pos_by_type[typ], "negatives": total_by_type[typ] - pos_by_type[typ],
                            "positive_rate": pos_by_type[typ] / max(total_by_type[typ], 1)}
                            for typ in ("one_to_one", "one_to_many", "many_to_one")}}
    label_frame = pd.DataFrame({"label": labels, "relationship_type": relation_types,
                                "ground_truth_transaction_ids": [json.dumps(row) for row in txn_ids],
                                "ledger_public_id": ledger_ids, "settlement_public_id": settlement_ids,
                                "anchor_transaction_id": anchor_ids})
    backend = args.embedding_backend
    cache_hash = hash_inputs(data_dir, args.split, args.seed, args.size, args.share,
                             args.records_per_day, backend, args.noise_level)
    parquet = data_dir / "features.parquet"
    manifest_path = data_dir / "features.manifest.json"
    cache_hit = False
    feature_seconds = None
    if parquet.exists() and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("content_sha256") == cache_hash:
            feature_frame = pd.read_parquet(parquet)
            cache_hit = len(feature_frame) == len(groups)
    if not cache_hit:
        embeddings._shared_backend = None
        backend_object = embeddings.get_shared_backend()
        if backend_object.backend_name != backend:
            raise RuntimeError(f"Requested {backend}, loaded {backend_object.backend_name}")
        cache_cls = group_extractor.EmbeddingCache
        cache_dir = ROOT / "data/benchmarks/.embedding_cache"
        prewarm_embeddings(cache_cls, backend_object, ledger, settlement, cache_dir)
        group_extractor.EmbeddingCache = lambda backend_name: cache_cls(
            backend_name, cache_dir=cache_dir)
        feature_started = time.perf_counter()
        try:
            feature_frame, feature_meta = extract_group_features(
                groups, ledger.set_index("ledger_id"), settlement.set_index("settlement_id"),
                "description" in ledger.columns and "description" in settlement.columns)
        finally:
            group_extractor.EmbeddingCache = cache_cls
        feature_seconds = time.perf_counter() - feature_started
        if feature_meta["embedding_backend"] != backend:
            raise RuntimeError(f"Embedding backend mismatch: {feature_meta}")
        # Preserve exactly the frozen Phase 4 feature schema for the before/after comparison.
        feature_cols = joblib.load(ROOT / "models/reconlens_phase4_final.joblib")["feature_cols"]
        if len(feature_cols) != 22:
            raise RuntimeError(f"Expected 22 model features, found {len(feature_cols)}")
        feature_frame = feature_frame[feature_cols].reset_index(drop=True)
        for column in label_frame:
            feature_frame[column] = label_frame[column]
        tmp = parquet.with_suffix(".parquet.tmp")
        feature_frame.to_parquet(tmp, index=False)
        tmp.replace(parquet)
        manifest_path.write_text(json.dumps({"content_sha256": cache_hash,
            "embedding_backend": backend, "feature_count": len(groups),
            "feature_extraction_seconds": feature_seconds,
            "model_feature_count": len(feature_cols),
            "parquet": parquet.name}, indent=2) + "\n", encoding="utf-8")
    else:
        feature_meta = {"embedding_backend": backend, "cache_hit": True}
    # Backfill non-model audit metadata when resuming a Parquet cache created by an older runner.
    missing_metadata = [column for column in label_frame if column not in feature_frame]
    if missing_metadata:
        for column in missing_metadata:
            feature_frame[column] = label_frame[column]
        tmp = parquet.with_suffix(".parquet.tmp")
        feature_frame.to_parquet(tmp, index=False)
        tmp.replace(parquet)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        feature_seconds = manifest.get("feature_extraction_seconds")
        manifest["metadata_columns_backfilled"] = missing_metadata
        manifest["parquet_sha256"] = hashlib.sha256(parquet.read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps(manifest, indent=2)+"\n", encoding="utf-8")
    elif not cache_hit:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["parquet_sha256"] = hashlib.sha256(parquet.read_bytes()).hexdigest()
        manifest["feature_extraction_seconds"] = feature_seconds
        manifest_path.write_text(json.dumps(manifest, indent=2)+"\n", encoding="utf-8")
    if len(feature_frame) != len(groups):
        raise RuntimeError(f"Feature rows {len(feature_frame)} do not match candidate count {len(groups)}")
    report = {"dataset": args.dataset, "split": args.split, "seed": args.seed,
        "id_offset": args.id_offset, "transactions": args.size, "records_per_day": args.records_per_day,
        "structural_share": args.share, "noise_level": args.noise_level,
        "generation": generation, "positive_groups_by_type":
            {typ: pos_by_type[typ] for typ in ("one_to_one", "one_to_many", "many_to_one")},
        "blocking_recall_by_relationship_type": {
            typ: {"ground_truth_groups": true_by_type[typ], "recovered_groups": recovered_by_type[typ],
                  "recall": recovered_by_type[typ] / max(true_by_type[typ], 1),
                  "ci95": blocking_ci[typ], "bootstrap_resamples": 1000}
            for typ in ("one_to_one", "one_to_many", "many_to_one")},
        "candidate_balance": candidate_counts, "blocking_seconds": blocking_seconds,
        "candidate_load": {"candidates_per_source_record": candidate_counts["candidate_groups_per_source_record"],
                            "mean_record_degree": candidate_counts["record_degree_mean"],
                            "mean_record_degree_comparison_range": [25, 30],
                            "structural_share_note": ("Enriched batches have larger structural group share (0.26), increasing the candidate combinations generated per record." if args.share > 0.14 else "Realistic structural share (0.14).")},
        "feature_cache": str(parquet.relative_to(ROOT)), "feature_cache_sha256": cache_hash,
        "feature_cache_hit": cache_hit, "feature_rows": len(feature_frame),
        "feature_columns_including_metadata": len(feature_frame.columns),
        "feature_extraction_seconds": feature_seconds,
        "embedding_backend": backend, "model_retrained": False}
    (data_dir / "split_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("SPLIT_RESULT " + json.dumps(report), flush=True)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--dataset", choices=tuple(SPLIT_CONFIGS), default="realistic")
    parser.add_argument("--split", choices=SPLIT_ORDER, default="train")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--embedding-backend", choices=(DEFAULT_EMBEDDING_BACKEND, "fallback_ngram_hash"),
                        default=DEFAULT_EMBEDDING_BACKEND)
    parser.add_argument("--share", type=float)
    parser.add_argument("--size", type=int)
    parser.add_argument("--records-per-day", type=int, default=3)
    parser.add_argument("--noise-level", type=float, default=1.0)
    parser.add_argument("--id-offset", type=int, default=0)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--split-timeout-seconds", type=int, default=1800)
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    if args.worker:
        if args.share is None or args.size is None or args.data_dir is None:
            parser.error("worker requires --share, --size, and --data-dir")
        worker(args)
        return
    selected = set(args.only.split(",")) if args.only else {
        f"{dataset}:{split}" for dataset in SPLIT_CONFIGS for split in SPLIT_ORDER}
    out = ROOT / "reports/benchmarks/a2_independent_batches.json"
    output = out if args.embedding_backend == DEFAULT_EMBEDDING_BACKEND else out.with_name("a2_independent_batches_ngram.json")
    reports = json.loads(output.read_text(encoding="utf-8")).get("splits", []) if output.exists() else []
    for dataset, config in SPLIT_CONFIGS.items():
        for split in SPLIT_ORDER:
            if f"{dataset}:{split}" not in selected:
                continue
            split_seed = derived_seed(args.seed, dataset, split)
            size = config["sizes"][split]
            offset = ID_BASE[dataset] + sum(config["sizes"][x] for x in SPLIT_ORDER[:SPLIT_ORDER.index(split)])
            suffix = "" if args.embedding_backend == DEFAULT_EMBEDDING_BACKEND else "_ngram"
            data_dir = ROOT / "data/benchmarks" / f"a2_{dataset}_seed{args.seed}{suffix}" / split
            log_suffix = "" if args.embedding_backend == DEFAULT_EMBEDDING_BACKEND else "_ngram"
            log = ROOT / "logs" / f"a2_{dataset}_{split}_seed{args.seed}{log_suffix}.log"
            cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", "--dataset", dataset,
                   "--split", split, "--seed", str(split_seed), "--share", str(config["share"]),
                   "--embedding-backend", args.embedding_backend,
                   "--noise-level", str(args.noise_level),
                   "--size", str(size), "--records-per-day", str(args.records_per_day),
                   "--id-offset", str(offset), "--data-dir", str(data_dir)]
            log.parent.mkdir(parents=True, exist_ok=True)
            try:
                with log.open("w", encoding="utf-8") as stream:
                    subprocess.run(cmd, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
                                   timeout=args.split_timeout_seconds, check=True)
                line = next(x.removeprefix("SPLIT_RESULT ") for x in
                            log.read_text(encoding="utf-8", errors="replace").splitlines()
                            if x.startswith("SPLIT_RESULT "))
                split_report = json.loads(line)
                reports = [r for r in reports if (r.get("dataset"), r.get("split")) != (dataset, split)]
                reports.append(split_report)
            except subprocess.TimeoutExpired:
                reports = [r for r in reports if (r.get("dataset"), r.get("split")) != (dataset, split)]
                reports.append({"dataset": dataset, "split": split, "seed": split_seed,
                    "timed_out": True, "timeout_seconds": args.split_timeout_seconds,
                    "log": str(log.relative_to(ROOT)), "cache_may_be_resumed": True})
            output.write_text(json.dumps({"root_seed": args.seed, "records_per_day": args.records_per_day,
                "split_sizes": config["sizes"], "split_timeout_seconds": args.split_timeout_seconds,
                "embedding_backend": args.embedding_backend, "splits": reports}, indent=2) + "\n",
                encoding="utf-8")
            print(f"Completed {dataset}/{split}; report checkpoint saved", flush=True)


if __name__ == "__main__":
    main()
