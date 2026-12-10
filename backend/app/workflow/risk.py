"""
ReconLens — relationship-aware risk layer.

CRITICAL DISTINCTION (spec section 10): this module NEVER touches or
modifies a model probability. It only reads already-computed feature values
and the already-decided relationship_type, and returns deterministic,
documented metadata. A HIGH_CONFIDENCE_MATCH with risk flags attached is
still a HIGH_CONFIDENCE_MATCH — the risk flags are a separate operational
signal for a human deciding whether to trust automation more or less on a
given case, not a hidden threshold override.

Every threshold here is a stated project assumption, not a tuned model
parameter — see docs/risk_policy.md for the reasoning behind each one.
"""

WEAK_REFERENCE_SIMILARITY_THRESHOLD = 0.3


def _active_competition_threshold(value: float | None) -> float:
    if value is not None:
        return float(value)
    # Lazy import avoids a module cycle: pipeline imports this risk module,
    # while direct callers still resolve the active artifact's metadata.
    from backend.app.pipeline import get_high_competition_threshold
    return get_high_competition_threshold()


def _current_structural_recall(relationship_type: str) -> tuple[float, list[float]] | None:
    """Load the current A2 per-type recall and wider CI from generated results."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "reports/benchmarks/baselines.json"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        row = report["datasets"]["realistic"]["systems"]["chosen_a2"]["by_relationship_type"][relationship_type]
        return float(row["recall"]), list(row["ci95"]["recall"]["headline_wider"])
    except (OSError, KeyError, TypeError, ValueError):
        return None


def compute_risk_flags(feature_row: dict, relationship_type: str,
                       high_competition_threshold: float | None = None) -> list[str]:
    high_competition_threshold = _active_competition_threshold(high_competition_threshold)
    flags = []

    if relationship_type != "one_to_one":
        flags.append("STRUCTURAL_MATCH")
    if relationship_type == "one_to_many":
        flags.append("ONE_TO_MANY_RELATIONSHIP")
        flags.append("KNOWN_LOW_GENERALIZATION")
    if relationship_type == "many_to_one":
        flags.append("MANY_TO_ONE_RELATIONSHIP")

    competing = feature_row.get("competing_candidate_count", 0)
    if competing >= high_competition_threshold:
        flags.append("HIGH_COMPETITION")

    ref_exact = feature_row.get("reference_exact_match", 0)
    ref_overlap = feature_row.get("reference_substring_overlap", 0)
    ref_sim = feature_row.get("reference_similarity", 0.0)
    ref_both_missing = feature_row.get("reference_both_missing", 0)

    if ref_both_missing:
        flags.append("MISSING_REFERENCE")
    elif not ref_exact and not ref_overlap and ref_sim < WEAK_REFERENCE_SIMILARITY_THRESHOLD:
        flags.append("WEAK_REFERENCE_EVIDENCE")

    if feature_row.get("is_potential_one_to_many") and feature_row.get("is_potential_many_to_one"):
        flags.append("HIGH_STRUCTURAL_AMBIGUITY")

    return flags


def risk_explanation(flag: str, relationship_type: str,
                     high_competition_threshold: float | None = None) -> str:
    high_competition_threshold = _active_competition_threshold(high_competition_threshold)
    """Human-readable operational note for a given flag — used in the
    confidence-card payload and exception reasoning, never fabricated per
    candidate (same fixed explanation for a given flag, by design: these are
    known, measured, structural facts, not per-case guesses).
    """
    # This explanation reads the generated benchmark JSON. Resolve it only
    # when requested; eagerly building the full mapping made every candidate
    # pay for a disk read even when its flag was unrelated.
    if flag == "KNOWN_LOW_GENERALIZATION":
        return _known_low_generalization_explanation(relationship_type)

    explanations = {
        "STRUCTURAL_MATCH": "This is a structural (multi-record) reconciliation, not a simple one-to-one match.",
        "ONE_TO_MANY_RELATIONSHIP": "One ledger record reconciles against multiple settlement records.",
        "MANY_TO_ONE_RELATIONSHIP": "Multiple ledger records reconcile against one settlement record.",
        "HIGH_COMPETITION": (f"This record has at least {high_competition_threshold:g} competing candidates "
                             "(the threshold is fitted at the 95th percentile of the TRAIN batch)."),
        "WEAK_REFERENCE_EVIDENCE": "No exact or partial reference-ID match was found; the decision relies on amount, date, and vendor evidence alone.",
        "MISSING_REFERENCE": "Reference ID is absent on at least one side, removing a normally strong source of evidence.",
        "HIGH_STRUCTURAL_AMBIGUITY": "This candidate has competing structural interpretations (could plausibly be part of a split or batch), adding ambiguity beyond a simple one-to-one comparison.",
    }
    return explanations.get(flag, flag)


def _known_low_generalization_explanation(relationship_type: str) -> str:
    result = _current_structural_recall(relationship_type)
    if result is None:
        return "Current generated per-type recall evidence is unavailable; inspect reports/benchmarks/baselines.json."
    recall, ci = result
    return (f"Current realistic A2 evaluation recall for {relationship_type} is {recall:.1%} "
            f"(wider 95% CI {ci[0]:.1%}–{ci[1]:.1%}; reports/benchmarks/baselines.json). "
            "Human verification may be preferred for risk-sensitive workflows.")


EXCEPTION_CATEGORIES = {
    "NO_CANDIDATE_FOUND": lambda f: f.get("candidate_count_for_ledger", 0) == 0 and f.get("candidate_count_for_settlement", 0) == 0,
    "STRUCTURAL_AMBIGUITY": lambda f: f.get("is_potential_one_to_many") and f.get("is_potential_many_to_one"),
    "INSUFFICIENT_EVIDENCE": lambda f: (not f.get("reference_exact_match") and not f.get("reference_substring_overlap")
                                          and f.get("reference_similarity", 0) < WEAK_REFERENCE_SIMILARITY_THRESHOLD
                                          and f.get("vendor_jaro_winkler_similarity", 1.0) < 0.5),
    # LOW_MATCH_CONFIDENCE is the fallback when no more specific measurable condition applies.
}


def classify_exception(feature_row: dict,
                       high_competition_threshold: float | None = None) -> str:
    high_competition_threshold = _active_competition_threshold(high_competition_threshold)
    """Evaluated in a fixed, documented priority order — first matching
    category wins, not whichever happens to be checked last. Falls back to
    LOW_MATCH_CONFIDENCE, which is itself a real, measurable statement (the
    calibrated probability was below the low threshold), not a vague catch-all.
    """
    for category in ["NO_CANDIDATE_FOUND", "STRUCTURAL_AMBIGUITY", "HIGH_COMPETITION", "INSUFFICIENT_EVIDENCE"]:
        if (feature_row.get("competing_candidate_count", 0) >= high_competition_threshold
                if category == "HIGH_COMPETITION" else EXCEPTION_CATEGORIES[category](feature_row)):
            return category
    return "LOW_MATCH_CONFIDENCE"
