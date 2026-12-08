"""Regenerate legacy 600-row files and compare byte-for-byte SHA-256 hashes."""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from ml.data_generation.generate import generate


def main():
    expected_dir = ROOT / "data" / "raw"
    with tempfile.TemporaryDirectory(prefix="reconguard-legacy-hash-") as td:
        generated_dir = Path(td)
        generate(600, 42, generated_dir)
        files = sorted(p.name for p in expected_dir.iterdir() if p.is_file())
        checks = []
        for name in files:
            expected = (expected_dir / name).read_bytes()
            actual = (generated_dir / name).read_bytes()
            checks.append({"file": name, "expected_sha256": hashlib.sha256(expected).hexdigest(),
                           "regenerated_sha256": hashlib.sha256(actual).hexdigest(),
                           "byte_identical": expected == actual})
        result = {"transactions": 600, "seed": 42, "all_files_byte_identical": all(x["byte_identical"] for x in checks),
                  "files": checks}
    out = ROOT / "reports" / "benchmarks" / "legacy_600_generation_hashes.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if not result["all_files_byte_identical"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
