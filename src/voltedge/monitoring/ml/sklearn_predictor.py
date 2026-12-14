"""Infrastruktur: FailurePredictor, der bruger den trænede scikit-learn-model."""
from collections.abc import Sequence
from pathlib import Path

import joblib
import pandas as pd

from voltedge.monitoring.domain.charger import TelemetryReading
from voltedge.monitoring.domain.predictor import FailureRisk

from .features import compute_features, readings_to_frame


class SklearnFailurePredictor:
    """Læser en modelfil lavet af scripts/train_failure_model.py.

    Filen indeholder modellen, den valgte alarmtærskel og rækkefølgen af features.
    Indlæs kun modelfiler fra vores eget repo (joblib bruger pickle).
    """

    def __init__(self, model_path: Path) -> None:
        bundle = joblib.load(model_path)
        self._model = bundle["model"]
        self._threshold = float(bundle["threshold"])
        self._columns: list[str] = list(bundle["features"])

    def assess(self, readings: Sequence[TelemetryReading]) -> FailureRisk:
        features = compute_features(readings_to_frame(readings))
        x = pd.DataFrame([[features[c] for c in self._columns]], columns=self._columns)
        score = float(self._model.predict_proba(x)[0, 1])
        return FailureRisk(score=score, threshold=self._threshold)
