"""
ReconLens — semantic embedding features.

Primary backend: local sentence-transformers model (no OpenAI, no API key —
see ARCHITECTURE.md Phase 2 notes for why, and for the caveat about
needing the model weights pre-baked into the Docker image for the "no
external dependency at demo time" property to actually hold).

Fallback backend: a deterministic, dependency-free character n-gram hashing
vector. This exists ONLY so the pipeline can run in network-restricted
environments (this build sandbox has no route to huggingface.co). It is
NOT a semantic embedding — it will catch some lexical overlap but nothing
like true synonymy/abbreviation understanding. Every feature row and the
feature-quality report record which backend actually produced the numbers,
so results are never silently mislabeled as "semantic similarity" when
they're really "character overlap similarity."
"""

from __future__ import annotations

import hashlib
import json
import os
import importlib.metadata
from pathlib import Path
from typing import Optional
import zipfile

import numpy as np

# All inference is strictly offline, including imports that may transitively
# initialize Hugging Face clients.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
FALLBACK_DIM = 256
CACHE_DIR = Path(__file__).parent.parent.parent / "cache" / "embeddings"


def resolve_minilm_snapshot() -> Path:
    """Resolve the pinned local snapshot without consulting the network."""
    override = os.environ.get("RECONGUARD_MINILM_SNAPSHOT")
    if override:
        path = Path(override).expanduser()
        if not path.is_dir():
            raise RuntimeError(f"MiniLM local snapshot is missing: {path}")
        return path
    hub_cache = Path(os.environ.get("HF_HUB_CACHE", Path.home() / ".cache" / "huggingface" / "hub"))
    model_cache = hub_cache / "models--sentence-transformers--all-MiniLM-L6-v2"
    ref = model_cache / "refs" / "main"
    if not ref.is_file():
        raise RuntimeError(f"MiniLM cached model weights are missing under {model_cache}; network downloads are disabled")
    snapshot = model_cache / "snapshots" / ref.read_text(encoding="utf-8").strip()
    if not snapshot.is_dir():
        raise RuntimeError(f"MiniLM cached model snapshot is missing: {snapshot}; network downloads are disabled")
    return snapshot


def cached_model_fingerprint(snapshot: Path | None = None) -> dict[str, str]:
    path = snapshot or resolve_minilm_snapshot()
    required = ("model.safetensors", "config.json", "modules.json")
    missing = [name for name in required if not (path / name).is_file()]
    if missing:
        raise RuntimeError(f"MiniLM cached weights/config missing {missing} under {path}; network downloads are disabled")
    digest = hashlib.sha256()
    files = sorted(p for p in path.rglob("*") if p.is_file() and (
        p.name.endswith((".safetensors", ".bin")) or p.name in {"modules.json", "sentence_bert_config.json"}
        or p.name.startswith(("config", "tokenizer", "special_tokens", "vocab"))))
    for file in files:
        rel = file.relative_to(path).as_posix()
        digest.update(rel.encode("utf-8")); digest.update(b"\0")
        with file.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    return {"backend_name": EMBEDDING_MODEL_NAME,
            "package_version": importlib.metadata.version("sentence-transformers"),
            "files_sha256": digest.hexdigest(), "snapshot_revision": path.name}


class EmbeddingBackend:
    """Loads the real model if possible; otherwise activates the fallback
    and makes that fact loudly visible rather than silently degrading.
    """

    def __init__(self):
        self.backend_name: str
        self.backend_version: str
        self.dim: int
        self._model = None
        self._load()

    def _load(self):
        requested = os.environ.get("RECONGUARD_EMBEDDING_BACKEND")
        if requested == "fallback_ngram_hash":
            self._model = None
            self.dim = FALLBACK_DIM
            self.backend_name = "fallback_ngram_hash"
            self.backend_version = "1"
            self.fingerprint = {"backend_name": self.backend_name, "package_version": "1", "files_sha256": ""}
            return
        if requested not in (None, EMBEDDING_MODEL_NAME):
            raise ValueError(f"Unsupported RECONGUARD_EMBEDDING_BACKEND={requested!r}")
        if requested == EMBEDDING_MODEL_NAME:
            snapshot = resolve_minilm_snapshot()
            fingerprint = cached_model_fingerprint(snapshot)
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(str(snapshot), local_files_only=True)
            self.dim = self._model.get_sentence_embedding_dimension()
            self.backend_name = EMBEDDING_MODEL_NAME
            self.fingerprint = fingerprint
            self.backend_version = f"{fingerprint['package_version']}:{fingerprint['files_sha256']}"
            return
        try:
            from sentence_transformers import SentenceTransformer
            snapshot = resolve_minilm_snapshot()
            fingerprint = cached_model_fingerprint(snapshot)
            self._model = SentenceTransformer(str(snapshot), local_files_only=True)
            self.dim = self._model.get_sentence_embedding_dimension()
            self.backend_name = EMBEDDING_MODEL_NAME
            self.fingerprint = fingerprint
            self.backend_version = f"{fingerprint['package_version']}:{fingerprint['files_sha256']}"
        except Exception as e:
            print(
                f"[embeddings] WARNING: could not load '{EMBEDDING_MODEL_NAME}' "
                f"({type(e).__name__}: {e}). Falling back to a deterministic "
                f"character n-gram hashing embedder. This is NOT a semantic "
                f"embedding — see ml/features/embeddings.py module docstring. "
                f"Every downstream report will be tagged with backend="
                f"'fallback_ngram_hash' so this is never confused with real "
                f"model output."
            )
            self._model = None
            self.dim = FALLBACK_DIM
            self.backend_name = "fallback_ngram_hash"
            self.backend_version = "1"
            self.fingerprint = {"backend_name": self.backend_name, "package_version": "1", "files_sha256": ""}

    def encode(self, text: str) -> np.ndarray:
        if not text:
            return np.zeros(self.dim, dtype=np.float32)
        if self._model is not None:
            vec = self._model.encode(text, convert_to_numpy=True, normalize_embeddings=True)
            return vec.astype(np.float32)
        return self._ngram_hash_embed(text)

    def _ngram_hash_embed(self, text: str, n: int = 3) -> np.ndarray:
        """Deterministic: hashes each character n-gram into a fixed-size
        vector via SHA-256, then L2-normalizes. Same input always produces
        the same output, satisfying the reproducibility requirement even
        though it isn't semantic.
        """
        vec = np.zeros(self.dim, dtype=np.float32)
        s = text.lower()
        grams = [s[i:i + n] for i in range(max(1, len(s) - n + 1))] or [s]
        for g in grams:
            h = int(hashlib.sha256(g.encode()).hexdigest(), 16)
            idx = h % self.dim
            sign = 1.0 if (h // self.dim) % 2 == 0 else -1.0
            vec[idx] += sign
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        return vec


class EmbeddingCache:
    """Deterministic on-disk cache keyed by (model_name, normalized_text).
    Avoids recomputing embeddings for repeated vendor names / descriptions,
    which matters once this scales past 600 transactions.
    """

    def __init__(self, backend_name: str, cache_dir: Path = CACHE_DIR, persistent: bool = True):
        self.backend_name = backend_name
        self.cache_dir = cache_dir
        self.persistent = persistent
        if persistent:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._mem: dict[str, np.ndarray] = {}
        self._path = self.cache_dir / f"{self._safe_name(backend_name)}.npz"
        if persistent:
            self._load_disk()

    @staticmethod
    def _safe_name(name: str) -> str:
        return name.replace("/", "__")

    def _key(self, text: str) -> str:
        raw = f"{self.backend_name}::{text}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def _load_disk(self):
        if not self._path.exists():
            return

        try:
            with np.load(self._path, allow_pickle=False) as data:
                for k in data.files:
                    self._mem[k] = data[k]
        except (OSError, ValueError, zipfile.BadZipFile):
            # Recover from an interrupted/corrupted cache write.
            try:
                self._path.unlink()
            except OSError:
                pass

    def get(self, text: str) -> Optional[np.ndarray]:
        return self._mem.get(self._key(text))

    def put(self, text: str, vec: np.ndarray):
        self._mem[self._key(text)] = vec

    def flush(self):
        import os
        import tempfile

        if not self.persistent:
            return

        fd, tmp_name = tempfile.mkstemp(
            dir=self.cache_dir,
            prefix=f"{self._path.stem}.",
            suffix=".tmp",
        )

        try:
            with os.fdopen(fd, "wb") as f:
                np.savez_compressed(f, **self._mem)
                f.flush()
                os.fsync(f.fileno())

            os.replace(tmp_name, self._path)
        finally:
            try:
                os.unlink(tmp_name)
            except FileNotFoundError:
                pass


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    sim = float(np.dot(a, b) / (na * nb))
    # guard against float noise pushing marginally outside [-1, 1]
    return round(max(-1.0, min(1.0, sim)), 6)


_shared_backend: "EmbeddingBackend | None" = None


def get_shared_backend() -> "EmbeddingBackend":
    """Process-level singleton. Each EmbeddingBackend() construction attempts
    (and, when unreachable, times out on) a HuggingFace connection before
    falling back — cheap once per process, but a real, measured 68-second
    latency bug when done on every single API request (Phase 6.4's
    decision-detail endpoint recomputes features per request; see
    ARCHITECTURE.md "Important Failures"). Batch processing in
    pipeline.py was never affected since it only calls extract_group_features
    once per batch — this cache benefits the new per-request usage without
    changing any existing behavior for the batch path.
    """
    global _shared_backend
    if _shared_backend is None:
        _shared_backend = EmbeddingBackend()
    return _shared_backend
