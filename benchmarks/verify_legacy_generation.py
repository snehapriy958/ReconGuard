"""Verify the default 600-row generator is byte-identical to data/raw."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.data_generation.generate import generate
reference = ROOT / "data/raw"
with tempfile.TemporaryDirectory(prefix="reconguard-legacy-hash-") as temp:
    generated = Path(temp)
    generate(600, 42, generated)
    names = sorted(p.name for p in reference.iterdir() if p.is_file())
    generated_names = sorted(p.name for p in generated.iterdir() if p.is_file())
    if names != generated_names:
        raise SystemExit(f"file set differs: reference={names}, regenerated={generated_names}")
    hashes = {}
    for name in names:
        ref_hash = hashlib.sha256((reference / name).read_bytes()).hexdigest()
        gen_hash = hashlib.sha256((generated / name).read_bytes()).hexdigest()
        hashes[name] = {"reference_sha256": ref_hash, "regenerated_sha256": gen_hash,
                        "match": ref_hash == gen_hash}
    print(json.dumps({"n_transactions": 600, "seed": 42,
                      "all_files_byte_identical": all(x["match"] for x in hashes.values()),
                      "files": hashes}, indent=2))
    if not all(x["match"] for x in hashes.values()):
        raise SystemExit(1)
