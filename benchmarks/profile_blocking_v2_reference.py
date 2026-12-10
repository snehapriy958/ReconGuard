"""Bounded baseline profile for the pre-indexed V2 candidate generator."""
from __future__ import annotations

import argparse
import cProfile
import json
import pstats
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def worker(n: int, seed: int, profile_path: Path | None, implementation: str) -> dict:
    from ml.data_generation.generate import generate
    if implementation == "reference":
        from ml.candidate_generation.blocking_v2_reference import generate_structural_candidates
    else:
        from ml.candidate_generation.blocking_v2 import generate_structural_candidates

    with tempfile.TemporaryDirectory(prefix=f"v2ref-{n}-") as td:
        path = Path(td)
        generate(n, seed, path)
        ledger = pd.read_csv(path / "ledger.csv")
        settlement = pd.read_csv(path / "settlement.csv")
        timer = time.perf_counter()
        if profile_path:
            profiler = cProfile.Profile()
            candidates = profiler.runcall(generate_structural_candidates, ledger, settlement)
            with profile_path.open("w", encoding="utf-8") as out:
                pstats.Stats(profiler, stream=out).strip_dirs().sort_stats("cumulative").print_stats(40)
        else:
            candidates = generate_structural_candidates(ledger, settlement)
        elapsed = time.perf_counter() - timer
        result = {"implementation": implementation, "n_transactions": n, "ledger_records": len(ledger), "settlement_records": len(settlement),
                  "v2_candidates": len(candidates), "runtime_seconds": round(elapsed, 6)}
        print("RESULT_JSON " + json.dumps(result), flush=True)
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--n", type=int)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--implementation", choices=("reference", "indexed"), default="reference")
    args = parser.parse_args()
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    if args.worker:
        worker(args.n, args.seed, args.profile, args.implementation)
        return

    rows = []
    for n in (500, 1000, 2000):
        log = logs / f"blocking_v2_{args.implementation}_{n}.log"
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", "--n", str(n), "--seed", str(args.seed)]
        profile = logs / f"blocking_v2_{args.implementation}_1000_cprofile.txt"
        if n == 1000:
            cmd += ["--profile", str(profile)]
        cmd += ["--implementation", args.implementation]
        try:
            with log.open("w", encoding="utf-8") as out:
                subprocess.run(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT, timeout=600, check=True)
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            result = json.loads(next(line.removeprefix("RESULT_JSON ") for line in lines if line.startswith("RESULT_JSON ")))
            rows.append(result)
            print(json.dumps(result))
        except subprocess.TimeoutExpired:
            rows.append({"n_transactions": n, "timeout_seconds": 600, "timed_out": True, "log": str(log)})
            print(json.dumps(rows[-1]), flush=True)
            break
    out_path = logs / f"blocking_v2_{args.implementation}_profile.json"
    out_path.write_text(json.dumps({"seed": args.seed, "results": rows}, indent=2) + "\n", encoding="utf-8")
    print("PROFILE_REPORT", out_path)


if __name__ == "__main__":
    main()
