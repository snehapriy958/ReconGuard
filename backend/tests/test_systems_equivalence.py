import pytest

from benchmarks.systems import assert_equivalence


def _snapshot(feature_hash="feature", decision_hash="decision"):
    return {
        "feature_sha256": feature_hash,
        "decision_sha256": decision_hash,
        "supporting_content": {
            "evidence_rows": 5, "evidence_sha256": "evidence",
            "review_rows": 1, "review_sha256": "review",
            "exception_rows": 1, "exception_sha256": "exception",
            "decision_audit_event_types": {"MODEL_EVALUATED": 1},
        },
    }


def test_equivalence_snapshot_accepts_identical_outputs():
    assert all(assert_equivalence(_snapshot(), _snapshot()).values())


@pytest.mark.parametrize("changed", [
    _snapshot(feature_hash="changed"),
    _snapshot(decision_hash="changed"),
    {**_snapshot(), "supporting_content": {"evidence_rows": 0}},
])
def test_equivalence_snapshot_rejects_output_changes(changed):
    with pytest.raises(AssertionError):
        assert_equivalence(_snapshot(), changed)
