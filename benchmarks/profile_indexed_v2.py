"""Profile indexed V2 on one constant-density dataset size."""
from __future__ import annotations

import argparse
import cProfile
import json
import pstats
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from ml.candidate_generation.blocking_v2 import generate_structural_candidates
from ml.data_generation.generate import generate


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--records-per-day", type=int, default=3)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix=f"profile-v2-{args.size}-") as td:
        out = Path(td)
        generate(args.size, args.seed, out, 1.0, 0.14, args.records_per_day)
        ledger = pd.read_csv(out / "ledger.csv")
        settlement = pd.read_csv(out / "settlement.csv")
        profiler = cProfile.Profile()
        profiler.enable()
        candidates = generate_structural_candidates(ledger, settlement)
        profiler.disable()
        stats = pstats.Stats(profiler)
        selected = []
        for (filename, line, name), (cc, nc, tt, ct, callers) in stats.stats.items():
            if name in {"_records_by_day", "_target_records", "_within_date_window", "_pair_sum_index", "add_candidate", "_candidate", "_search_direction"}:
                selected.append({"function": name, "file": Path(filename).name, "line": line,
                                 "calls": nc, "self_seconds": round(tt, 6),
                                 "cumulative_seconds": round(ct, 6)})
        selected.sort(key=lambda x: x["cumulative_seconds"], reverse=True)
        result = {"n": args.size, "seed": args.seed, "records_per_day": args.records_per_day,
                  "candidate_count": len(candidates), "profiled_v2_seconds": round(stats.total_tt, 6),
                  "functions": selected,
                  "top_functions": [{"function": name, "calls": nc, "self_seconds": round(tt, 6),
                                     "cumulative_seconds": round(ct, 6)}
                                    for (filename, line, name), (cc, nc, tt, ct, callers)
                                    in sorted(stats.stats.items(), key=lambda x: x[1][3], reverse=True)[:30]]}
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
