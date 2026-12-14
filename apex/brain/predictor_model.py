"""XGBoost failure predictor.

The model predicts ``P(test will fail | feature vector)`` from ten features
(see ``FEATURES`` below). It is trained on:

  1. Synthetic data generated locally on first run — gives APEX a sane base
     model out of the box (no cold-start gap before the first real result).
  2. Real run outcomes appended over time — the predictor agent calls
     ``record_observation()`` after every run; ``retrain_if_due()`` picks up
     the new rows and retrains when the buffer crosses a threshold.

xgboost / scikit-learn / numpy / pandas are imported lazily so importing this
module without the deps installed does not error — ``available`` returns False
in that case.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from apex.config import get_config
from apex.utils.logger import get_logger


# Feature order is load-bearing — saved models depend on it.
FEATURES: Tuple[str, ...] = (
    "days_since_last_run",
    "historical_failure_rate",
    "related_files_changed_count",
    "related_prs_merged_this_sprint",
    "module_bug_density",
    "sprint_day_number",
    "test_complexity_score",
    "last_run_outcome",
    "developer_change_risk_score",
    "time_of_day_signal",
)


@dataclass
class PredictionExplanation:
    probability: float
    top_features: List[Tuple[str, float]]


class PredictorModel:
    """Wraps an XGBoost classifier + a CSV-backed observation log."""

    SYNTHETIC_ROWS = 1500
    RETRAIN_AFTER_NEW_ROWS = 25

    def __init__(self) -> None:
        self.cfg = get_config()
        self.log = get_logger("BRAIN-PRED")
        self.model_path = Path(self.cfg.reports_dir).parent / "models" / "predictor.joblib"
        self.observations_path = Path(self.cfg.reports_dir).parent / "models" / "observations.csv"
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        self._model = None  # lazy
        self._available: Optional[bool] = None
        self._new_rows_since_retrain = 0

    # ─────────────────────────────────────────────────────────────────────
    @property
    def available(self) -> bool:
        if self._available is None:
            try:
                import xgboost  # type: ignore  # noqa: F401
                import joblib  # type: ignore  # noqa: F401
                import numpy  # type: ignore  # noqa: F401
                self._available = True
            except Exception as exc:
                self.log.info("Predictor disabled (missing deps): %s", exc)
                self._available = False
        return bool(self._available)

    # ─────────────────────────────────────────────────────────────────────
    # Inference
    # ─────────────────────────────────────────────────────────────────────
    def predict(self, features: Dict[str, float]) -> PredictionExplanation:
        if not self.available:
            return PredictionExplanation(probability=0.0, top_features=[])
        model = self._ensure_model()
        import numpy as np

        vector = np.array([[features.get(name, 0.0) for name in FEATURES]], dtype=float)
        probability = float(model.predict_proba(vector)[0, 1])

        # Top contributing features by gain-weighted absolute deviation from
        # the dataset mean. Rough but interpretable; SHAP would be better but
        # adds a heavy dep. We can swap in SHAP later in the same shape.
        importances = getattr(model, "feature_importances_", None)
        if importances is not None:
            ranked = sorted(
                zip(FEATURES, vector[0], importances),
                key=lambda r: float(r[1]) * float(r[2]),
                reverse=True,
            )
            top = [(name, float(value)) for name, value, _imp in ranked[:3]]
        else:
            top = [(FEATURES[i], float(vector[0, i])) for i in range(min(3, len(FEATURES)))]

        return PredictionExplanation(probability=probability, top_features=top)

    # ─────────────────────────────────────────────────────────────────────
    # Training
    # ─────────────────────────────────────────────────────────────────────
    def _ensure_model(self):
        if self._model is not None:
            return self._model
        if self.model_path.exists():
            import joblib  # type: ignore
            self.log.info("Loading saved predictor model from %s", self.model_path)
            self._model = joblib.load(self.model_path)
            return self._model
        self.log.info("No saved model found — training from synthetic data")
        self._train_from_scratch()
        return self._model

    def _train_from_scratch(self) -> None:
        x, y = self._generate_synthetic_dataset(n=self.SYNTHETIC_ROWS, seed=42)
        self._fit_and_save(x, y)

    def _fit_and_save(self, x, y) -> None:
        import joblib  # type: ignore
        from xgboost import XGBClassifier  # type: ignore

        model = XGBClassifier(
            n_estimators=160,
            max_depth=4,
            learning_rate=0.08,
            subsample=0.85,
            colsample_bytree=0.85,
            objective="binary:logistic",
            eval_metric="logloss",
            random_state=42,
            tree_method="hist",
        )
        model.fit(x, y)
        joblib.dump(model, self.model_path)
        self._model = model
        self.log.info("Predictor model trained and saved (%d rows, model file: %s)", len(y), self.model_path)

    def retrain_if_due(self) -> None:
        if self._new_rows_since_retrain < self.RETRAIN_AFTER_NEW_ROWS:
            return
        self.log.info(
            "Retraining predictor — %d new observations since last fit",
            self._new_rows_since_retrain,
        )
        self._new_rows_since_retrain = 0
        # Combine synthetic seed data with the real observation log so the
        # model doesn't catastrophically overfit to early real rows.
        try:
            x_syn, y_syn = self._generate_synthetic_dataset(n=self.SYNTHETIC_ROWS, seed=42)
            x_real, y_real = self._load_observations()
            if x_real is not None and y_real is not None and len(y_real) > 0:
                import numpy as np
                x = np.vstack([x_syn, x_real])
                y = np.concatenate([y_syn, y_real])
            else:
                x, y = x_syn, y_syn
            self._fit_and_save(x, y)
        except Exception as exc:
            self.log.error("Retraining failed: %s", exc)

    # ─────────────────────────────────────────────────────────────────────
    # Observation log
    # ─────────────────────────────────────────────────────────────────────
    def record_observation(self, features: Dict[str, float], failed: bool) -> None:
        row = [str(features.get(name, 0.0)) for name in FEATURES] + [str(int(bool(failed)))]
        new_file = not self.observations_path.exists()
        with self.observations_path.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            if new_file:
                writer.writerow(list(FEATURES) + ["failed"])
            writer.writerow(row)
        self._new_rows_since_retrain += 1

    def _load_observations(self):
        if not self.observations_path.exists():
            return None, None
        try:
            import numpy as np
            xs: List[List[float]] = []
            ys: List[int] = []
            with self.observations_path.open("r", encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                for row in reader:
                    xs.append([float(row.get(name, 0.0) or 0.0) for name in FEATURES])
                    ys.append(int(row.get("failed", 0) or 0))
            if not xs:
                return None, None
            return np.array(xs, dtype=float), np.array(ys, dtype=int)
        except Exception as exc:
            self.log.warning("Could not load observations: %s", exc)
            return None, None

    # ─────────────────────────────────────────────────────────────────────
    # Synthetic data
    # ─────────────────────────────────────────────────────────────────────
    @staticmethod
    def _generate_synthetic_dataset(*, n: int, seed: int = 42):
        """Produce realistic synthetic training rows.

        The synthetic rows encode plausible relationships between signals and
        failures: more recent code change activity, higher historical failure
        rate, late-in-sprint timing, and Friday-afternoon all push probability
        up. Random noise is added so XGBoost doesn't learn the rules verbatim.
        """
        import numpy as np
        rng = np.random.default_rng(seed)

        days_since_last_run = rng.exponential(scale=3.0, size=n).clip(0, 60)
        historical_failure_rate = rng.beta(1.5, 6, size=n)         # mostly low, fat tail
        related_files_changed_count = rng.poisson(lam=4, size=n).clip(0, 60)
        related_prs_merged = rng.poisson(lam=2, size=n).clip(0, 30)
        module_bug_density = rng.beta(2, 6, size=n)
        sprint_day_number = rng.integers(1, 11, size=n)            # 10-day sprint
        test_complexity_score = rng.gamma(shape=2.0, scale=2.0, size=n).clip(1, 30)
        last_run_outcome = (rng.random(size=n) < historical_failure_rate).astype(int)
        developer_change_risk_score = rng.beta(2, 4, size=n)
        time_of_day_signal = rng.beta(2, 5, size=n)                # 0=morning, 1=Friday afternoon

        # Linear combination + noise drives failure probability.
        logit = (
            -2.6
            + 1.4 * historical_failure_rate
            + 0.06 * related_files_changed_count
            + 0.10 * related_prs_merged
            + 1.0 * module_bug_density
            + 0.13 * sprint_day_number
            + 0.04 * test_complexity_score
            + 0.7 * last_run_outcome
            + 1.0 * developer_change_risk_score
            + 1.4 * time_of_day_signal
            - 0.04 * days_since_last_run
        )
        prob = 1.0 / (1.0 + np.exp(-logit + rng.normal(0, 0.5, size=n)))
        y = (rng.random(size=n) < prob).astype(int)

        x = np.column_stack([
            days_since_last_run,
            historical_failure_rate,
            related_files_changed_count,
            related_prs_merged,
            module_bug_density,
            sprint_day_number,
            test_complexity_score,
            last_run_outcome,
            developer_change_risk_score,
            time_of_day_signal,
        ])
        return x, y
