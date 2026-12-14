"""Tests for FailureMonitor (domain service) med en falsk predictor, uden ML."""
from datetime import UTC, datetime

import pytest

from voltedge.monitoring.domain.charger import Charger
from voltedge.monitoring.domain.predictor import FailureMonitor, FailureRisk

NU = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


class FakePredictor:
    def __init__(self, score: float) -> None:
        self.score = score

    def assess(self, readings):
        return FailureRisk(score=self.score, threshold=0.5)


def test_hoej_risiko_aabner_alarm():
    c = Charger("CP-1")
    alarm = FailureMonitor(FakePredictor(0.9)).check(c, [], NU)
    assert alarm is not None and c.open_alarm is alarm


def test_lav_risiko_aabner_ingen_alarm():
    c = Charger("CP-1")
    assert FailureMonitor(FakePredictor(0.1)).check(c, [], NU) is None
    assert c.open_alarm is None


def test_hoej_risiko_giver_ikke_dublet_naar_alarm_er_aaben():
    c = Charger("CP-1")
    monitor = FailureMonitor(FakePredictor(0.9))
    monitor.check(c, [], NU)
    assert monitor.check(c, [], NU) is None
    assert len(c.alarms) == 1


def test_risiko_validerer_sig_selv():
    with pytest.raises(ValueError):
        FailureRisk(score=1.5, threshold=0.5)
