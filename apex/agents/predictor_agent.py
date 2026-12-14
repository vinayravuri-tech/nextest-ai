"""PredictorAgent — pre-flight failure-probability estimate per test case.

Wraps the XGBoost predictor with:
  - Feature extraction from a TestCase (best-effort heuristics; real signals
    like related_files_changed land via Azure Repos in Phase 5+).
  - A Sonnet "explain this in plain English" pass.
  - A consistent ``PredictionResult`` regardless of whether the model is
    available (returns probability=0.0 + UNKNOWN band when ML deps are missing).
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.predictor_model import FEATURES, PredictorModel
from apex.brain.prompt_library import PromptLibrary
from apex.models.apex_run_result import PredictionResult
from apex.models.test_case import TestCase
from apex.utils.logger import get_logger


class PredictorAgent:
    """Combines the XGBoost model with a Sonnet explanation pass."""

    BAND_HIGH = 0.65
    BAND_MEDIUM = 0.35

    def __init__(
        self,
        *,
        model: Optional[PredictorModel] = None,
        sonnet: Optional[ClaudeSonnetClient] = None,
    ) -> None:
        self.model = model or PredictorModel()
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.log = get_logger("PREDICTOR")

    # ─────────────────────────────────────────────────────────────────────
    def predict(self, test_case: TestCase) -> PredictionResult:
        if not self.model.available:
            return PredictionResult(
                failure_probability=0.0,
                risk_band="UNKNOWN",
                top_risk_factors=[],
                explanation="Predictor disabled (ML dependencies not installed).",
            )

        features = self._extract_features(test_case)
        try:
            prediction = self.model.predict(features)
        except Exception as exc:
            self.log.warning("Prediction failed: %s", exc)
            return PredictionResult(
                failure_probability=0.0,
                risk_band="UNKNOWN",
                top_risk_factors=[],
                explanation=f"Prediction errored: {exc}",
            )

        band = self._band_for(prediction.probability)
        explanation = self._explain(prediction.probability, prediction.top_features)
        result = PredictionResult(
            failure_probability=prediction.probability,
            risk_band=band,
            top_risk_factors=[name for name, _ in prediction.top_features],
            explanation=explanation,
        )
        self.log.info(
            "Failure probability: %.0f%% — %s. Top factors: %s",
            prediction.probability * 100,
            band,
            ", ".join(result.top_risk_factors) or "(none)",
        )
        return result

    def record_outcome(self, test_case: TestCase, *, failed: bool) -> None:
        """Append the actual outcome so the model can learn over time."""
        if not self.model.available:
            return
        features = self._extract_features(test_case)
        self.model.record_observation(features, failed=failed)
        self.model.retrain_if_due()

    # ─────────────────────────────────────────────────────────────────────
    # Feature extraction
    # ─────────────────────────────────────────────────────────────────────
    def _extract_features(self, tc: TestCase) -> Dict[str, float]:
        # Phase 4 feature extraction is intentionally simple — the heuristic
        # fingerprints are good enough to differentiate cases. Phase 5 wires
        # in Azure Repos signals (real files_changed_count, real PRs).
        now = datetime.now()
        # Friday=4 (Mon=0). Combined with hour, "Friday afternoon" lands near 1.0.
        day_signal = (now.weekday() / 6.0)
        afternoon_signal = max(0.0, (now.hour - 12) / 12.0)
        time_of_day_signal = min(1.0, 0.55 * day_signal + 0.45 * afternoon_signal)
        return {
            "days_since_last_run": 1.0,                         # Unknown without history; mild assumption
            "historical_failure_rate": 0.15,                    # Sample-mean prior
            "related_files_changed_count": 3.0,                 # Phase 5: Azure Repos
            "related_prs_merged_this_sprint": 2.0,              # Phase 5: Azure Repos
            "module_bug_density": 0.20 if tc.module else 0.10,
            "sprint_day_number": min(10, max(1, ((now.day - 1) % 10) + 1)),
            "test_complexity_score": float(min(30, max(1, len(tc.steps)))),
            "last_run_outcome": 0,                              # Phase 5: pulled from Memory
            "developer_change_risk_score": 0.30,
            "time_of_day_signal": time_of_day_signal,
        }

    # ─────────────────────────────────────────────────────────────────────
    def _band_for(self, p: float) -> str:
        if p >= self.BAND_HIGH:
            return "HIGH"
        if p >= self.BAND_MEDIUM:
            return "MEDIUM"
        return "LOW"

    def _explain(self, probability: float, top_features) -> str:
        try:
            return self.sonnet.reason(
                system=PromptLibrary.PREDICTOR_EXPLANATION_SYSTEM,
                user=PromptLibrary.user_predictor_explanation(
                    probability=probability,
                    top_features=[{"name": name, "value": value} for name, value in top_features],
                ),
                max_tokens=300,
                temperature=0.2,
            ).strip()
        except Exception as exc:
            return f"Probability {probability * 100:.0f}% (explanation unavailable: {exc})."

    @staticmethod
    def feature_names() -> tuple:
        return FEATURES
