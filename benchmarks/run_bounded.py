"""Run an arbitrary benchmark/test command with a hard timeout and persistent log."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
parser = argparse.ArgumentParser()
parser.add_argument("--timeout-seconds", type=int, required=True)
parser.add_argument("--log", type=Path, required=True)
parser.add_argument("--cwd", type=Path, default=ROOT)
parser.add_argument("command", nargs=argparse.REMAINDER)
args = parser.parse_args()
command = args.command[1:] if args.command[:1] == ["--"] else args.command
if not command:
    parser.error("provide a command after --")
log = args.log if args.log.is_absolute() else ROOT / args.log
cwd = args.cwd if args.cwd.is_absolute() else ROOT / args.cwd
log.parent.mkdir(parents=True, exist_ok=True)
with log.open("w", encoding="utf-8") as stream:
    stream.write(f"START_UTC {datetime.now(timezone.utc).isoformat()}\nCOMMAND {command!r}\n")
    stream.write("HF_HUB_OFFLINE=1\nTRANSFORMERS_OFFLINE=1\n")
    stream.flush()
    try:
        result = subprocess.run(command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT,
                                timeout=args.timeout_seconds, check=False)
    except subprocess.TimeoutExpired:
        stream.write(f"\nTIMED_OUT_SECONDS {args.timeout_seconds}\n")
        print(f"TIMED_OUT after {args.timeout_seconds}s; log={log}")
        raise SystemExit(124)
    stream.write(f"\nEXIT_CODE {result.returncode}\nEND_UTC {datetime.now(timezone.utc).isoformat()}\n")
print(f"EXIT_CODE {result.returncode}; log={log}")
raise SystemExit(result.returncode)
