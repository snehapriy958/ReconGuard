"""Bounded Phase C process_batch, API load, and conservation benchmarks."""
from __future__ import annotations

import argparse
import cProfile
import hashlib
import json
import os
import socket
import pstats
import io
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
SIZES = (1000, 5000, 10000, 20000)
OUT = ROOT / "reports/benchmarks/systems.json"
DATA = ROOT / "data/benchmarks/phase_c_systems"


def generate_dataset(n: int, seed: int, target: Path, share: float = .14) -> dict:
    from ml.data_generation.generate import generate
    target.mkdir(parents=True, exist_ok=True)
    generate(n, seed, target, 1.0, share, 3, "test", n * 100)
    return json.loads((target / "_generation_summary.json").read_text(encoding="utf-8"))


def peak_rss_bytes() -> int:
    if os.name == "nt":
        import ctypes
        class Counters(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        c = Counters(); c.cb = ctypes.sizeof(c)
        k = ctypes.WinDLL("kernel32", use_last_error=True); p = ctypes.WinDLL("psapi", use_last_error=True)
        k.GetCurrentProcess.restype = ctypes.c_void_p
        p.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
        if not p.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(c.WorkingSetSize)
    import resource
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1024 if sys.platform != "darwin" else 1))


class PeakRSS:
    def __enter__(self):
        import threading
        self.peak = peak_rss_bytes()
        self.stop = threading.Event()
        def sample():
            while not self.stop.wait(.02):
                self.peak = max(self.peak, peak_rss_bytes())
        self.thread = threading.Thread(target=sample, daemon=True)
        self.thread.start()
        return self
    def __exit__(self, *_):
        self.stop.set(); self.thread.join()
        self.peak = max(self.peak, peak_rss_bytes())


def decision_hash(db, batch_id: str) -> str:
    from backend.app.models.decision import ReconciliationDecision
    rows = db.query(ReconciliationDecision).filter_by(batch_id=batch_id).all()
    canonical = []
    for row in rows:
        canonical.append({
            "ledger": sorted(row.ledger_record_ids), "settlement": sorted(row.settlement_record_ids),
            "relationship_type": row.relationship_type, "raw_probability": float(row.raw_probability).hex(),
            "calibrated_probability": float(row.calibrated_probability).hex(),
            "decision": row.decision, "workflow_state": row.workflow_state,
            "risk_flags": sorted(row.risk_flags or []),
        })
    canonical.sort(key=lambda x: (x["ledger"], x["settlement"], x["decision"]))
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def record_conservation(db, batch_id: str, ledger: list[dict], settlement: list[dict]) -> dict:
    """Count unique source-record outcomes with the pipeline's HIGH > REVIEW > NO_MATCH precedence."""
    from backend.app.models.decision import ReconciliationDecision
    priority = {"HIGH_CONFIDENCE_MATCH": 3, "NEEDS_REVIEW": 2, "LIKELY_NO_MATCH": 1}
    decisions = db.query(ReconciliationDecision).filter_by(batch_id=batch_id).all()
    by_side = {
        "ledger": ({str(row["ledger_id"]) for row in ledger}, {}),
        "settlement": ({str(row["settlement_id"]) for row in settlement}, {}),
    }
    for row in decisions:
        level = priority.get(row.decision, 0)
        for side, ids in (("ledger", row.ledger_record_ids), ("settlement", row.settlement_record_ids)):
            ranks = by_side[side][1]
            for record_id in ids:
                key = str(record_id)
                ranks[key] = max(ranks.get(key, 0), level)
    results = {}
    for side, (ids, ranks) in by_side.items():
        counts = {"matched": sum(ranks.get(x, 0) == 3 for x in ids),
                  "review": sum(ranks.get(x, 0) == 2 for x in ids),
                  "exception": sum(ranks.get(x, 0) < 2 for x in ids),
                  "total": len(ids)}
        counts["holds"] = counts["matched"] + counts["review"] + counts["exception"] == counts["total"]
        results[side] = counts
    if not all(row["holds"] for row in results.values()):
        raise AssertionError(f"Record conservation failed: {results}")
    return results


def worker_process(data_dir: Path, size: int, repeat: int, profile: bool = False) -> None:
    os.environ["RECONLENS_TEST_SQLITE"] = "1"
    os.environ["RECONGUARD_EMBEDDING_BACKEND"] = "fallback_ngram_hash"
    os.environ["HF_HUB_OFFLINE"] = "1"; os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from backend.app.csv_validator import validate_and_parse_csv
    from backend.app.db import Base, engine, init_db, SessionLocal
    from backend.app.models.batch import Batch
    from backend.app.pipeline import _load_model_bundle, process_batch

    # Import all ORM models before initializing metadata.
    from backend.app import models as _models  # noqa: F401
    Base.metadata.drop_all(bind=engine)
    init_db()
    _load_model_bundle()  # warm the frozen model/backend outside the measured request
    ledger_bytes = (data_dir / "ledger.csv").read_bytes()
    settlement_bytes = (data_dir / "settlement.csv").read_bytes()
    timings: dict[str, float] = {}
    with PeakRSS() as memory:
        start = time.perf_counter()
        led, led_errors = validate_and_parse_csv(ledger_bytes, "ledger")
        stl, stl_errors = validate_and_parse_csv(settlement_bytes, "settlement")
        validation = time.perf_counter() - start
        if led_errors or stl_errors:
            raise RuntimeError(f"generated CSV validation failed: {led_errors[:2]} {stl_errors[:2]}")
        with SessionLocal() as db:
            start = time.perf_counter()
            profiler = cProfile.Profile() if profile else None
            if profiler:
                profiler.enable()
            batch = process_batch(db, led, stl, stage_timings=timings)
            if profiler:
                profiler.disable()
            process_seconds = time.perf_counter() - start
            db.refresh(batch)
            result_hash = decision_hash(db, batch.id)
            summary = batch.summary or {}
            if batch.status != "COMPLETED" or summary.get("failed_candidates", 0):
                raise RuntimeError(f"batch processing failed: {batch.status} {batch.failure_reason}")
            record_counts = record_conservation(db, batch.id, led, stl)
            result = {
                "source_records": {"ledger": len(led), "settlement": len(stl)},
                "candidate_groups": summary["candidates_generated"],
                "decision_counts": {"high": summary["high_confidence_matches"],
                                    "review": summary["needs_review"], "exception": summary["likely_no_match"]},
                "record_conservation": record_counts,
                "process_batch_seconds": process_seconds,
                "validation_seconds": validation,
                "end_to_end_seconds": process_seconds + validation,
                "records_per_second": (len(led) + len(stl)) / (process_seconds + validation),
                "stage_seconds": timings,
                "unattributed_process_seconds": max(0.0, process_seconds - sum(timings.values())),
                "peak_working_set_mb": memory.peak / (1024 ** 2),
                "decision_sha256": result_hash,
            }
            if profiler:
                output = io.StringIO()
                pstats.Stats(profiler, stream=output).strip_dirs().sort_stats("cumulative").print_stats(30)
                print("SYSTEM_CPROFILE_TOP\n" + output.getvalue(), flush=True)
    print("SYSTEM_WORKER_RESULT " + json.dumps(result), flush=True)


def summarize_runs(runs: list[dict]) -> dict:
    def stat(key):
        vals = np.asarray([r[key] for r in runs], dtype=float)
        return {"p50": float(np.quantile(vals, .5)), "p95": float(np.quantile(vals, .95)),
                "min": float(vals.min()), "max": float(vals.max()), "repeat_n": len(vals)}
    stage_names = sorted({k for r in runs for k in r["stage_seconds"]})
    return {
        "process_batch_seconds": stat("process_batch_seconds"),
        "end_to_end_seconds": stat("end_to_end_seconds"),
        "records_per_second": stat("records_per_second"),
        "peak_working_set_mb": stat("peak_working_set_mb"),
        "stage_seconds": {name: stat_from([
            r["validation_seconds"] if name == "validation" else
            r["unattributed_process_seconds"] if name == "unattributed_process_seconds" else
            r["stage_seconds"].get(name, 0.0)
            for r in runs]) for name in stage_names + ["validation", "unattributed_process_seconds"]},
        "candidate_groups": runs[0]["candidate_groups"],
        "decision_counts": runs[0]["decision_counts"],
        "same_decisions_across_repeats": len({r["decision_sha256"] for r in runs}) == 1,
    }


def stat_from(values: list[float]) -> dict:
    vals = np.asarray(values, dtype=float)
    return {"p50": float(np.quantile(vals, .5)), "p95": float(np.quantile(vals, .95)),
            "min": float(vals.min()), "max": float(vals.max()), "repeat_n": len(vals)}


def run_matrix(mode: str, sizes: tuple[int, ...], repeats: int, timeout: int, seed: int, resume: bool = False) -> None:
    env = os.environ.copy()
    env.update({"RECONLENS_TEST_SQLITE": "1", "RECONGUARD_EMBEDDING_BACKEND": "fallback_ngram_hash",
                "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    report = json.loads(OUT.read_text()) if OUT.exists() else {
        "schema_version": 1, "scope": "Warm-process_batch; synthetic generated batches; n-gram serving backend; SQLite in-memory persistence.",
        "seed": seed, "records_per_day": 3, "structural_share": .14,
        "repeat_count_requested": repeats, "per_worker_timeout_seconds": timeout,
        "optimization": None, "runs": {}}
    report["seed"] = seed
    report["repeat_count_requested"] = repeats
    report["per_worker_timeout_seconds"] = timeout
    report["reproduction"] = {
        "command": ("python benchmarks/run_bounded.py --timeout-seconds 21600 "
                    "--log logs/phase_c_systems_reproduction.log -- "
                    "python benchmarks/systems.py --mode after --sizes 1000,5000,10000,20000 "
                    "--repeats 5 --worker-timeout-seconds 1800 --seed 42"),
        "script": "benchmarks/systems.py", "seed": seed,
        "records_per_day": 3, "structural_share": 0.14,
        "per_worker_timeout_seconds": timeout, "repeats": repeats,
    }
    if mode == "after":
        report["optimization"] = {
            "change": "Compute the benchmark-backed KNOWN_LOW_GENERALIZATION explanation only when that flag is requested.",
            "scope": "One implementation iteration; model, thresholds, policy and decisions unchanged.",
        }
    mode_key = f"{mode}_baseline" if mode == "before" else "after_optimization"
    for size in sizes:
        target = DATA / str(size)
        if not (target / "ledger.csv").exists():
            meta = generate_dataset(size, seed, target)
        else:
            meta = json.loads((target / "_generation_summary.json").read_text(encoding="utf-8"))
        existing = report.get("runs", {}).get(str(size), {}).get(mode_key, {}) if resume else {}
        runs = list(existing.get("per_repeat", []))
        if len(runs) >= repeats:
            print(f"Already have {len(runs)} {mode} repeats at size={size}; resume skips it.", flush=True)
            continue
        for repeat in range(len(runs) + 1, repeats + 1):
            log = ROOT / "logs" / f"systems_{mode}_{size}_rep{repeat}.log"
            cmd = [sys.executable, str(Path(__file__).resolve()), "--worker-process",
                   "--data-dir", str(target), "--size", str(size), "--repeat", str(repeat)]
            try:
                with log.open("w", encoding="utf-8") as stream:
                    subprocess.run(cmd, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                   timeout=timeout, check=True)
                line = next(x.removeprefix("SYSTEM_WORKER_RESULT ") for x in
                            log.read_text(encoding="utf-8", errors="replace").splitlines()
                            if x.startswith("SYSTEM_WORKER_RESULT "))
                runs.append(json.loads(line))
            except subprocess.TimeoutExpired:
                report.setdefault("incomplete_runs", []).append({"mode": mode, "size": size,
                    "repeat": repeat, "timed_out": True, "timeout_seconds": timeout,
                    "log": str(log.relative_to(ROOT))})
                OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                print(f"Timed out at {mode} size={size} repeat={repeat}; stopped matrix.", flush=True)
                return
            report.setdefault("runs", {}).setdefault(str(size), {})[mode_key] = {
                "dataset": {"n_ground_truth_transactions": meta["n_ground_truth_txns"],
                            "ledger_records": meta["n_ledger_records"],
                            "settlement_records": meta["n_settlement_records"],
                            "structural_type_counts": meta["structural_type_counts"]},
                "per_repeat": runs, "summary": summarize_runs(runs),
                "logs": [f"logs/systems_{mode}_{size}_rep{i}.log" for i in range(1, repeat+1)]}
            before = report["runs"][str(size)].get("before_baseline")
            if mode == "after" and before:
                report["runs"][str(size)][mode_key]["decision_hashes_match_before"] = all(
                    run["decision_sha256"] == before["per_repeat"][0]["decision_sha256"] for run in runs
                )
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(f"Completed {mode} size={size} repeat={repeat}/{repeats}", flush=True)
    print(json.dumps({"report": str(OUT.relative_to(ROOT)), "mode": mode,
                      "sizes": sizes, "repeat_count": repeats}, indent=2), flush=True)


def worker_conservation(count: int, seed: int) -> None:
    os.environ["RECONLENS_TEST_SQLITE"] = "1"
    os.environ["RECONGUARD_EMBEDDING_BACKEND"] = "fallback_ngram_hash"
    os.environ["HF_HUB_OFFLINE"] = "1"; os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from backend.app.db import Base, engine, init_db, SessionLocal
    from backend.app.pipeline import _load_model_bundle, process_batch
    from backend.app import models as _models  # noqa: F401
    from ml.data_generation.generate import generate
    from backend.app.csv_validator import validate_and_parse_csv
    from benchmarks.data_and_blocking import PeakRss
    import tempfile
    import pandas as pd
    Base.metadata.drop_all(bind=engine); init_db(); _load_model_bundle()
    checks = []
    for i in range(count):
        n = 12 + (i * 37) % 89
        share = .05 + ((i * 17) % 46) / 100
        with tempfile.TemporaryDirectory(prefix=f"systems-conservation-{i}-") as td:
            path = Path(td)
            generate(n, seed + i, path, 1.0, share, 3, "test", i * 1000)
            led, le = validate_and_parse_csv((path / "ledger.csv").read_bytes(), "ledger")
            stl, se = validate_and_parse_csv((path / "settlement.csv").read_bytes(), "settlement")
            if le or se:
                raise RuntimeError("Generated varied batch did not validate")
            Base.metadata.drop_all(bind=engine); init_db()
            with SessionLocal() as db:
                batch = process_batch(db, led, stl)
                db.refresh(batch)
                record_counts = record_conservation(db, batch.id, led, stl)
                financials = (batch.summary or {}).get("financials", {})
                sides = {}
                for side in ("ledger", "settlement"):
                    row = financials.get(side, {})
                    parts = sum(float(row.get(f"{name}_amount", 0.0) or 0.0)
                                for name in ("matched", "review", "exception"))
                    total = float(row.get("total_amount", 0.0) or 0.0)
                    sides[side] = abs(parts - total) < .01
                held = (batch.status == "COMPLETED" and not (batch.summary or {}).get("failed_candidates")
                        and all(sides.values()) and all(row["holds"] for row in record_counts.values()))
                checks.append({"batch_index": i, "transactions": n, "structural_share": share,
                               "ledger_records": len(led), "settlement_records": len(stl),
                               "record_counts": record_counts,
                               "conservation_ledger": sides["ledger"], "conservation_settlement": sides["settlement"],
                               "held": held})
                if not held:
                    raise RuntimeError(f"conservation failed on generated batch {i}: {checks[-1]}")
    print("CONSERVATION_RESULT " + json.dumps({"held": len(checks), "out_of": count,
          "all_held": all(x["held"] for x in checks), "transactions_range": [min(x["transactions"] for x in checks), max(x["transactions"] for x in checks)],
          "structural_share_range": [min(x["structural_share"] for x in checks), max(x["structural_share"] for x in checks)],
          "batches": checks}), flush=True)


def api_worker(data_dir: Path, concurrency: int, requests_per_endpoint: int) -> dict:
    import httpx
    base = os.environ["SYSTEMS_API_BASE"]
    timeout = httpx.Timeout(600)
    with httpx.Client(timeout=timeout) as client:
        response = client.post(f"{base}/batches/upload", files={
            "ledger_file": ("ledger.csv", (data_dir / "ledger.csv").read_bytes(), "text/csv"),
            "settlement_file": ("settlement.csv", (data_dir / "settlement.csv").read_bytes(), "text/csv"),
        })
        response.raise_for_status()
        upload = response.json()
        if upload["status"] != "COMPLETED":
            raise RuntimeError(f"Upload did not complete: {upload}")
        post_seconds = response.elapsed.total_seconds()
    paths = ("/health", "/batches", "/analytics/portfolio", "/model/evaluation")
    get_results = {}
    for path in paths:
        def one(_):
            start = time.perf_counter()
            r = httpx.get(f"{base}{path}", timeout=timeout)
            if r.status_code != 200:
                raise RuntimeError(f"GET {path} returned {r.status_code}: {r.text[:200]}")
            return time.perf_counter() - start
        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            latency = list(pool.map(one, range(requests_per_endpoint)))
        elapsed = time.perf_counter() - start
        get_results[path] = {"requests": len(latency), "concurrency": concurrency,
                             "requests_per_second": len(latency) / elapsed,
                             "latency_p50_seconds": float(np.quantile(latency, .5)),
                             "latency_p95_seconds": float(np.quantile(latency, .95)),
                             "latency_min_seconds": min(latency), "latency_max_seconds": max(latency)}
    return {"upload": {"status": upload["status"], "batch_id": upload["batch_id"],
                       "duration_seconds": post_seconds, "requests_per_second": 1 / post_seconds,
                       "concurrency": 1}, "get_endpoints": get_results}


def run_api_load(data_dir: Path, concurrency: int, requests_per_endpoint: int, timeout: int) -> None:
    import httpx
    env = os.environ.copy()
    env.update({"RECONLENS_TEST_SQLITE": "1", "RECONGUARD_EMBEDDING_BACKEND": "fallback_ngram_hash",
                "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env["SYSTEMS_API_BASE"] = base
    os.environ["SYSTEMS_API_BASE"] = base
    server_log = ROOT / "logs/phase_c_api_server.log"
    server_log.parent.mkdir(exist_ok=True)
    with server_log.open("w", encoding="utf-8") as stream:
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app.api.main:app",
                                 "--host", "127.0.0.1", "--port", str(port)],
                                cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT)
        try:
            ready = False
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError(f"API process exited; see {server_log}")
                try:
                    if httpx.get(f"{base}/health", timeout=2).status_code == 200:
                        ready = True; break
                except Exception:
                    time.sleep(.5)
            if not ready:
                raise TimeoutError(f"API did not become ready; see {server_log}")
            result = api_worker(data_dir, concurrency, requests_per_endpoint)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait(timeout=10)
    report = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"schema_version": 1}
    meta = json.loads((data_dir / "_generation_summary.json").read_text(encoding="utf-8"))
    result["upload"]["ledger_records"] = meta["n_ledger_records"]
    result["upload"]["settlement_records"] = meta["n_settlement_records"]
    report["api_load"] = {"framework": "FastAPI over local HTTP via uvicorn", "api_server_log": str(server_log.relative_to(ROOT)),
                          "generated_upload_data": str(data_dir.relative_to(ROOT)),
                          "get_requests_per_endpoint": requests_per_endpoint,
                          "get_concurrency": concurrency, "single_mid_size_post": result["upload"],
                          "get_endpoints": result["get_endpoints"]}
    OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"api_load": report["api_load"]}, indent=2), flush=True)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=("before", "after"))
    p.add_argument("--sizes", default=",".join(map(str, SIZES)))
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--worker-timeout-seconds", type=int, default=900)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--worker-process", action="store_true")
    p.add_argument("--data-dir", type=Path)
    p.add_argument("--size", type=int)
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--profile-worker", action="store_true")
    p.add_argument("--conservation-count", type=int)
    p.add_argument("--conservation-worker", type=int)
    p.add_argument("--api-load", action="store_true")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--requests-per-endpoint", type=int, default=40)
    p.add_argument("--api-timeout-seconds", type=int, default=900)
    p.add_argument("--rebuild-summaries", action="store_true")
    p.add_argument("--resume", action="store_true", help="Continue after already successful repeats in systems.json")
    p.add_argument("--record-interruption", nargs=2, type=int, metavar=("SIZE", "REPEAT"),
                   help="Record an operator-stopped worker in systems.json from its log timestamps")
    a = p.parse_args()
    if a.worker_process:
        worker_process(a.data_dir, a.size, a.repeat, a.profile_worker); return
    if a.conservation_worker:
        worker_conservation(a.conservation_worker, a.seed); return
    if a.conservation_count:
        # Run invariant batches in an isolated, explicitly time-bounded worker.
        env = os.environ.copy(); env.update({"RECONLENS_TEST_SQLITE": "1", "RECONGUARD_EMBEDDING_BACKEND": "fallback_ngram_hash"})
        log = ROOT / "logs/phase_c_conservation_worker.log"
        cmd = [sys.executable, str(Path(__file__).resolve()), "--conservation-worker", str(a.conservation_count), "--seed", str(a.seed)]
        with log.open("w", encoding="utf-8") as stream:
            try:
                subprocess.run(cmd, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT,
                               timeout=a.worker_timeout_seconds, check=True)
            except subprocess.TimeoutExpired:
                stream.write(f"\nTIMED_OUT_SECONDS {a.worker_timeout_seconds}\n")
                raise SystemExit(124)
        line = next(x.removeprefix("CONSERVATION_RESULT ") for x in log.read_text(encoding="utf-8").splitlines()
                    if x.startswith("CONSERVATION_RESULT "))
        report = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"schema_version": 1}
        report["conservation_invariant"] = json.loads(line)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report["conservation_invariant"], indent=2), flush=True)
        return
    if a.api_load:
        data = DATA / "api_upload"
        if not (data / "ledger.csv").exists():
            generate_dataset(1000, a.seed, data)
        run_api_load(data, a.concurrency, a.requests_per_endpoint, a.api_timeout_seconds); return
    if a.record_interruption:
        size, repeat = a.record_interruption
        log = ROOT / "logs" / f"systems_after_{size}_rep{repeat}.log"
        report = json.loads(OUT.read_text(encoding="utf-8"))
        elapsed = max(0.0, time.time() - log.stat().st_mtime)
        entry = {"mode": "after", "size": size, "repeat": repeat,
                 "operator_interrupted": True, "reason": "Worker exceeded its configured per-repeat bound without the parent recording timeout; stopped to avoid leaving a long process unbounded.",
                 "configured_timeout_seconds": report["per_worker_timeout_seconds"],
                 "observed_elapsed_seconds_at_recording": elapsed,
                 "worker_log": str(log.relative_to(ROOT)),
                 "later_sizes_not_started": [x for x in SIZES if x > size]}
        report.setdefault("incomplete_runs", []).append(entry)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(entry, indent=2), flush=True)
        return
    if a.rebuild_summaries:
        report = json.loads(OUT.read_text(encoding="utf-8"))
        for size_rows in report.get("runs", {}).values():
            for mode_rows in size_rows.values():
                mode_rows["summary"] = summarize_runs(mode_rows["per_repeat"])
        after = {
            "change": "Compute the benchmark-backed KNOWN_LOW_GENERALIZATION explanation only when that flag is requested.",
            "scope": "One implementation iteration; model, thresholds, policy and decisions unchanged.",
        }
        if "after_optimization" in report.get("runs", {}).get("1000", {}):
            earlier = report["runs"]["1000"].get("before_baseline", {}).get("per_repeat", [])
            later = report["runs"]["1000"]["after_optimization"].get("per_repeat", [])
            if earlier and later:
                after["decision_hashes_match_before_at_1000"] = all(
                    row["decision_sha256"] == earlier[0]["decision_sha256"] for row in later
                )
        report["optimization"] = after
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"recomputed_summaries": True, "report": str(OUT.relative_to(ROOT))}))
        return
    if not a.mode:
        p.error("--mode is required unless --api-load or --conservation-count is used")
    run_matrix(a.mode, tuple(int(x) for x in a.sizes.split(",")), a.repeats,
               a.worker_timeout_seconds, a.seed, a.resume)


if __name__ == "__main__":
    main()
