"""Run an arbitrary benchmark/test command with a hard timeout and persistent log."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.process_utils import ProcessTreeTimeout, run_with_timeout
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
parser = argparse.ArgumentParser()
parser.add_argument("--timeout-seconds", type=int, required=True)
parser.add_argument("--log", type=Path, required=True)
parser.add_argument("--timeout-report", type=Path, default=Path("reports/benchmarks/process_timeouts.json"))
parser.add_argument("--cwd", type=Path, default=ROOT)
parser.add_argument("command", nargs=argparse.REMAINDER)
args = parser.parse_args()
command = args.command[1:] if args.command[:1] == ["--"] else args.command
if not command:
    parser.error("provide a command after --")
log = args.log if args.log.is_absolute() else ROOT / args.log
timeout_report = args.timeout_report if args.timeout_report.is_absolute() else ROOT / args.timeout_report
cwd = args.cwd if args.cwd.is_absolute() else ROOT / args.cwd
log.parent.mkdir(parents=True, exist_ok=True)
with log.open("w", encoding="utf-8") as stream:
    stream.write(f"START_UTC {datetime.now(timezone.utc).isoformat()}\nCOMMAND {command!r}\n")
    stream.write("HF_HUB_OFFLINE=1\nTRANSFORMERS_OFFLINE=1\n")
    stream.flush()
    try:
        result = run_with_timeout(command, cwd=cwd, timeout_seconds=args.timeout_seconds,
                                  stdout=stream, check=False)
    except ProcessTreeTimeout as exc:
        stream.write(f"\nTIMED_OUT_SECONDS {args.timeout_seconds}\n")
        stream.write(f"TIMEOUT_ELAPSED_SECONDS {exc.elapsed_seconds:.6f}\n")
        stream.write(f"PROCESS_TREE_TERMINATED {str(exc.tree_terminated).lower()}\n")
        stream.write("EXIT_CODE 124\n")
        stream.write(f"END_UTC {datetime.now(timezone.utc).isoformat()}\n")
        stream.flush()
        timeout_report.parent.mkdir(parents=True, exist_ok=True)
        entries = json.loads(timeout_report.read_text(encoding="utf-8")) if timeout_report.exists() else {
            "schema_version": 1, "timeouts": []}
        entries.setdefault("timeouts", []).append({
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "command": command, "timeout_seconds": args.timeout_seconds,
            "elapsed_seconds": exc.elapsed_seconds,
            "process_tree_terminated": exc.tree_terminated, "log": str(log.relative_to(ROOT)),
        })
        timeout_report.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
        print(f"TIMED_OUT after {exc.elapsed_seconds:.3f}s; tree_terminated={exc.tree_terminated}; log={log}")
        raise SystemExit(124)
    stream.write(f"\nEXIT_CODE {result.returncode}\nEND_UTC {datetime.now(timezone.utc).isoformat()}\n")
print(f"EXIT_CODE {result.returncode}; log={log}")
raise SystemExit(result.returncode)
