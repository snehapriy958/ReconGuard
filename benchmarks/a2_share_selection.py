"""Select the first measured structural share meeting the test positive-group minimum."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.candidate_generation.blocking_v1 import generate_candidates as blocking_v1
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.data_generation.generate import generate

TYPES = ("one_to_many", "many_to_one")


def evaluate_share(share: float) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"a2-share-{share:.2f}-") as td:
        path = Path(td)
        start = time.perf_counter()
        generate(20000, 42, path, 1.0, share, 3)
        generation_seconds = time.perf_counter() - start
        ledger = pd.read_csv(path / "ledger.csv")
        settlement = pd.read_csv(path / "settlement.csv")
        lt = pd.read_csv(path / "_hidden_ledger_truth.csv").set_index("ledger_id")
        st = pd.read_csv(path / "_hidden_settlement_truth.csv").set_index("settlement_id")
        matches = json.loads((path / "_hidden_match_map.json").read_text(encoding="utf-8"))
        positives = {(frozenset(m["ledger_ids"]), frozenset(m["settlement_ids"])): m["split"] for m in matches}
        gt_test = Counter()
        for match in matches:
            if match["split"] == "test" and (len(match["ledger_ids"]) > 1 or len(match["settlement_ids"]) > 1):
                rel = "one_to_many" if len(match["ledger_ids"]) == 1 else "many_to_one"
                gt_test[rel] += 1
        start = time.perf_counter()
        v1 = blocking_v1(ledger, settlement)
        v2 = generate_structural_candidates(ledger, settlement)
        blocking_seconds = time.perf_counter() - start
        ledger_split = lt["_split"].to_dict()
        settlement_split = st["_split"].to_dict()
        candidate_test = Counter()
        for lids, sids in [((l,), (s,)) for l, s in v1] + [(c.ledger_ids, c.settlement_ids) for c in v2]:
            split_names = {ledger_split[x] for x in lids} | {settlement_split[x] for x in sids}
            typ = "one_to_many" if len(lids) == 1 and len(sids) > 1 else (
                "many_to_one" if len(lids) > 1 and len(sids) == 1 else "one_to_one")
            if split_names == {"test"} and typ in TYPES and positives.get((frozenset(lids), frozenset(sids))) == "test":
                candidate_test[typ] += 1
        return {"structural_share": share, "generation_seconds": round(generation_seconds, 6),
                "blocking_seconds": round(blocking_seconds, 6), "v1_candidates": len(v1),
                "v2_candidates": len(v2), "ground_truth_test_positive_groups": {t: gt_test[t] for t in TYPES},
                "blocked_test_positive_groups": {t: candidate_test[t] for t in TYPES},
                "meets_300_candidate_positives_each_structural_type": all(candidate_test[t] >= 300 for t in TYPES)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker-share", type=float)
    parser.add_argument("--timeout-seconds", type=int, default=180)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/benchmarks/a2_share_selection.json")
    args = parser.parse_args()
    if args.worker_share is not None:
        print("A2_SHARE_RESULT " + json.dumps(evaluate_share(args.worker_share)), flush=True)
        return
    report = {"seed": 42, "n_transactions": 20000, "records_per_day": 3,
              "share_search_step": 0.01,
              "requirement": "at least 300 blocked ground-truth positive candidate groups in test for both structural types",
              "timeout_seconds_per_share": args.timeout_seconds, "results": []}
    # The .23 case is the first share that met the raw generated-positive
    # condition, but its blocked N:1 count was below 300; measure the next step.
    for share in (0.23, 0.24):
        log = ROOT / "logs" / f"a2_share_selection_{share:.2f}.log"
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker-share", str(share)]
        try:
            with log.open("w", encoding="utf-8") as out:
                subprocess.run(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                               timeout=args.timeout_seconds, check=True)
            line = next(x.removeprefix("A2_SHARE_RESULT ") for x in log.read_text(encoding="utf-8", errors="replace").splitlines()
                        if x.startswith("A2_SHARE_RESULT "))
            row = json.loads(line)
        except subprocess.TimeoutExpired:
            row = {"structural_share": share, "timed_out": True,
                   "timeout_seconds": args.timeout_seconds, "log": str(log)}
            report["results"].append(row)
            break
        report["results"].append(row)
        if row["meets_300_candidate_positives_each_structural_type"]:
            report["selected_structural_share"] = share
            break
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {args.output}")


if __name__ == "__main__":
    main()
