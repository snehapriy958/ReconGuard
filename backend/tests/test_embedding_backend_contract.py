import pytest
import sys
import types
import socket
from pathlib import Path

from backend.app.pipeline import (_validate_bundle_embedding_backend, _validate_bundle_embedding_version,
                                  _validate_bundle_embedding_fingerprint)
from backend.app import pipeline
from ml.features import embeddings


def test_backend_rejects_embedding_artifact_mismatch():
    with pytest.raises(RuntimeError, match="expects embedding backend"):
        _validate_bundle_embedding_backend("sentence-transformers/all-MiniLM-L6-v2",
                                           "fallback_ngram_hash")


def test_backend_rejects_embedding_version_mismatch():
    with pytest.raises(RuntimeError, match="backend version"):
        _validate_bundle_embedding_version("transformers=5.0;revision=abc", "transformers=5.1;revision=abc")


def test_embedding_fingerprint_match_and_mismatch():
    expected = {"backend_name": "minilm", "package_version": "5.0", "files_sha256": "abc"}
    _validate_bundle_embedding_fingerprint(expected, expected.copy())
    with pytest.raises(RuntimeError, match="fingerprint mismatch"):
        _validate_bundle_embedding_fingerprint(expected, {**expected, "files_sha256": "def"})
    with pytest.raises(RuntimeError, match="weights are missing"):
        _validate_bundle_embedding_fingerprint(expected, None)


def test_missing_cached_minilm_weights_fail_without_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("RECONGUARD_MINILM_SNAPSHOT", str(tmp_path / "missing"))
    monkeypatch.setenv("RECONGUARD_EMBEDDING_BACKEND", embeddings.EMBEDDING_MODEL_NAME)
    with pytest.raises(RuntimeError, match="snapshot is missing"):
        embeddings.EmbeddingBackend()


def test_minilm_startup_is_strictly_local_and_makes_no_network_call(monkeypatch, tmp_path):
    for name in ("model.safetensors", "config.json", "modules.json"):
        (tmp_path / name).write_bytes(name.encode())
    monkeypatch.setenv("RECONGUARD_MINILM_SNAPSHOT", str(tmp_path))
    monkeypatch.setenv("RECONGUARD_EMBEDDING_BACKEND", embeddings.EMBEDDING_MODEL_NAME)
    monkeypatch.setattr(embeddings.importlib.metadata, "version", lambda _: "test-version")
    calls = []
    def deny_network(*_args, **_kwargs):
        calls.append(True)
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket, "create_connection", deny_network)
    monkeypatch.setattr(socket.socket, "connect", deny_network)
    class FakeSentenceTransformer:
        def __init__(self, path, *, local_files_only):
            assert Path(path) == tmp_path
            assert local_files_only is True
        def get_sentence_embedding_dimension(self):
            return 384
    fake_module = types.ModuleType("sentence_transformers")
    fake_module.SentenceTransformer = FakeSentenceTransformer
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)
    backend = embeddings.EmbeddingBackend()
    assert backend.backend_name == embeddings.EMBEDDING_MODEL_NAME
    assert backend.fingerprint["package_version"] == "test-version"
    assert backend.fingerprint["files_sha256"]
    assert calls == []


def test_legacy_artifact_without_backend_metadata_remains_loadable():
    _validate_bundle_embedding_backend(None, "fallback_ngram_hash")


def test_pipeline_loader_refuses_mismatching_artifact(monkeypatch):
    monkeypatch.setattr(pipeline, "_bundle_cache", None)
    monkeypatch.setattr(pipeline.joblib, "load", lambda _path: {
        "embedding_backend": "sentence-transformers/all-MiniLM-L6-v2"})
    monkeypatch.setattr(pipeline, "get_shared_backend",
                        lambda: type("Backend", (), {"backend_name": "fallback_ngram_hash", "backend_version": "1"})())
    with pytest.raises(RuntimeError, match="runtime loaded"):
        pipeline._load_model_bundle()
    assert pipeline._bundle_cache is None


def test_pipeline_loader_refuses_mismatching_embedding_version(monkeypatch):
    monkeypatch.setattr(pipeline, "_bundle_cache", None)
    monkeypatch.setattr(pipeline.joblib, "load", lambda _path: {
        "embedding_backend": "fallback_ngram_hash", "embedding_backend_version": "old"})
    monkeypatch.setattr(pipeline, "get_shared_backend",
                        lambda: type("Backend", (), {"backend_name": "fallback_ngram_hash", "backend_version": "new"})())
    with pytest.raises(RuntimeError, match="backend version"):
        pipeline._load_model_bundle()
    assert pipeline._bundle_cache is None


def test_versioned_a2_artifact_metadata_and_production_policy():
    import json
    bundle = pipeline.joblib.load(pipeline.ROOT / "models" / "reconguard_a2_realistic_seed42_ngram_v1.joblib")
    policy_config = json.loads((pipeline.ROOT / "configs" / "threshold_policy.json").read_text())
    assert bundle["artifact_version"] == "a2-realistic-ngram-1"
    assert bundle["dataset"] == "realistic"
    assert bundle["training_data_seed"] == 42
    assert bundle["calibration_method"] == "none"
    assert bundle["calibrator"].method == "none"
    assert len(bundle["feature_cols"]) == 22
    assert bundle["embedding_backend"] == "fallback_ngram_hash"
    assert bundle["threshold_policy"]["low_threshold"] == 1 / 3
    assert bundle["threshold_policy"]["high_threshold"] == 0.90
    assert policy_config["low_threshold"] == bundle["threshold_policy"]["low_threshold"]
    assert policy_config["high_threshold"] == bundle["threshold_policy"]["high_threshold"]


def test_production_a2_artifact_loads_with_configured_backend(monkeypatch):
    monkeypatch.setattr(pipeline, "_bundle_cache", None)
    monkeypatch.setenv("RECONGUARD_EMBEDDING_BACKEND", "fallback_ngram_hash")
    backend = type("Backend", (), {
        "backend_name": "fallback_ngram_hash", "backend_version": "1",
        "fingerprint": {"backend_name": "fallback_ngram_hash", "package_version": "1", "files_sha256": ""},
    })()
    monkeypatch.setattr(pipeline, "get_shared_backend", lambda: backend)
    bundle = pipeline._load_model_bundle()
    assert bundle["artifact_version"] == "a2-realistic-ngram-1"
    assert pipeline.MODEL_BUNDLE_PATH.name == "reconguard_a2_realistic_seed42_ngram_v1.joblib"

