"""Probability calibrator wrappers compatible with the batch pipeline artifact contract."""
from __future__ import annotations

import numpy as np
from scipy.special import logit


class FeatureProbabilityCalibrator:
    """Apply a calibration estimator to probabilities from a frozen feature model."""

    def __init__(self, model, method: str = "none", estimator=None):
        if method not in {"none", "sigmoid", "isotonic"}:
            raise ValueError(f"Unsupported calibration method: {method}")
        self.model = model
        self.method = method
        self.estimator = estimator

    def predict_proba(self, features) -> np.ndarray:
        raw = np.clip(self.model.predict_proba(features)[:, 1], 1e-8, 1 - 1e-8)
        if self.method == "sigmoid":
            positive = self.estimator.predict_proba(logit(raw).reshape(-1, 1))[:, 1]
        elif self.method == "isotonic":
            positive = self.estimator.predict(raw)
        else:
            positive = raw
        positive = np.clip(np.asarray(positive, dtype=float), 0.0, 1.0)
        return np.column_stack((1.0 - positive, positive))
