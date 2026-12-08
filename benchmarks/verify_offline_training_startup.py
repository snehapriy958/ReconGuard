"""Prove A2 training imports and MiniLM fingerprint resolution stay offline."""
import os
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["RECONGUARD_EMBEDDING_BACKEND"] = "sentence-transformers/all-MiniLM-L6-v2"

import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

attempts = []
def deny_network(*_args, **_kwargs):
    attempts.append(True)
    raise RuntimeError("network call attempted during offline startup")

socket.create_connection = deny_network
socket.socket.connect = deny_network

started = time.perf_counter()
from benchmarks import train_a2_models  # noqa: F401
from ml.features.embeddings import get_shared_backend
backend = get_shared_backend()
elapsed = time.perf_counter() - started
if attempts:
    raise SystemExit(f"NETWORK_ATTEMPTS={len(attempts)}")
print(f"NETWORK_ATTEMPTS=0 STARTUP_SECONDS={elapsed:.6f} BACKEND={backend.backend_name}")
print(f"FINGERPRINT={backend.fingerprint}")
