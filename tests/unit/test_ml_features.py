"""Tests for fejlforudsigelsens features og SklearnFailurePredictor (med en lille model)."""
from datetime import UTC, datetime, timedelta

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from voltedge.monitoring.domain.charger import TelemetryReading
from voltedge.monitoring.domain.predictor import FailureRisk
from voltedge.monitoring.ml.features import compute_features, readings_to_frame
from voltedge.monitoring.ml.sklearn_predictor import SklearnFailurePredictor

SLUT = datetime(2026, 2, 20, 12, 0, tzinfo=UTC)


def malinger(antal: int, **kw) -> list[TelemetryReading]:
    """'antal' målinger hvert 15. minut, den seneste til sidst."""
    return [
        TelemetryReading(SLUT - timedelta(minutes=15 * (antal - 1 - i)),
                         power_kw=7.0, voltage_v=400.0, **kw)
        for i in range(antal)
    ]


def test_manglende_maalinger_taeller_som_udeblevet_heartbeat():
    # Kun 4 af de 96 målinger i døgnet findes, så 92 mangler
    features = compute_features(readings_to_frame(malinger(4)))
    assert features["heartbeat_missing_24h"] == 92


def test_alle_maalinger_til_stede_giver_ingen_manglende_heartbeat():
    features = compute_features(readings_to_frame(malinger(200)))
    assert features["heartbeat_missing_24h"] == 0


def test_fejlkoder_taelles():
    readings = malinger(10) + [TelemetryReading(SLUT + timedelta(minutes=15), 7.0, 400.0,
                                                error_code="401")]
    assert compute_features(readings_to_frame(readings))["fault_code_count_24h"] == 1


def test_ingen_maalinger_giver_fejl():
    with pytest.raises(ValueError):
        readings_to_frame([])


def test_predictor_giver_gyldig_risiko(tmp_path):
    kolonner = list(compute_features(readings_to_frame(malinger(200))))
    x = pd.DataFrame(np.random.default_rng(0).normal(size=(60, len(kolonner))), columns=kolonner)
    y = np.array([0, 1] * 30)
    model = make_pipeline(StandardScaler(), LogisticRegression()).fit(x.fillna(0), y)
    path = tmp_path / "model.joblib"
    joblib.dump({"model": model, "threshold": 0.5, "features": kolonner}, path)

    risk = SklearnFailurePredictor(path).assess(malinger(200))
    assert isinstance(risk, FailureRisk) and 0.0 <= risk.score <= 1.0
