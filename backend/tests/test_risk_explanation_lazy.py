from unittest.mock import patch

from backend.app.workflow import risk


def test_unrelated_risk_explanations_do_not_load_recall_report():
    with patch.object(risk, "_known_low_generalization_explanation") as explain:
        assert "competing candidates" in risk.risk_explanation(
            "HIGH_COMPETITION", "one_to_one", 95
        )
        explain.assert_not_called()


def test_known_low_generalization_still_uses_current_report():
    with patch.object(risk, "_known_low_generalization_explanation", return_value="measured recall") as explain:
        assert risk.risk_explanation("KNOWN_LOW_GENERALIZATION", "one_to_many", 95) == "measured recall"
        explain.assert_called_once_with("one_to_many")
