"""Tests for TelemetryService med en falsk predictor (ingen ML, ingen HTTP)."""
from datetime import UTC, datetime, timedelta

from voltedge.monitoring.application.service import HISTORY, MIN_READINGS, TelemetryService
from voltedge.monitoring.domain.charger import TelemetryReading
from voltedge.monitoring.domain.predictor import PREDICTED_FAILURE, FailureMonitor, FailureRisk

START = datetime(2026, 2, 1, 0, 0, tzinfo=UTC)


class FakePredictor:
    def __init__(self, score: float) -> None:
        self.score = score
        self.calls = 0

    def assess(self, readings):
        self.calls += 1
        return FailureRisk(score=self.score, threshold=0.5)


def reading(i: int, **kw) -> TelemetryReading:
    return TelemetryReading(START + timedelta(minutes=15 * i), power_kw=7.0,
                            voltage_v=400.0, **kw)


def test_fejlkode_aabner_alarm_uden_model():
    service = TelemetryService()
    result = service.ingest("CP-1", reading(0, error_code="401"))
    assert result.alarm is not None and result.risk is None


def test_forudsiger_ikke_foer_der_er_et_doegn_med_maalinger():
    predictor = FakePredictor(0.9)
    service = TelemetryService(FailureMonitor(predictor))
    for i in range(MIN_READINGS - 1):
        assert service.ingest("CP-1", reading(i)).risk is None
    assert predictor.calls == 0


def test_hoej_risiko_aabner_alarm_efter_et_doegn():
    service = TelemetryService(FailureMonitor(FakePredictor(0.9)))
    result = None
    for i in range(MIN_READINGS):
        result = service.ingest("CP-1", reading(i))
    assert result.risk is not None and result.alarm is not None
    assert result.alarm.reason == PREDICTED_FAILURE


def test_ingen_dublet_alarm_ved_fortsat_hoej_risiko():
    service = TelemetryService(FailureMonitor(FakePredictor(0.9)))
    for i in range(MIN_READINGS + 5):
        service.ingest("CP-1", reading(i))
    assert len(service.charger("CP-1").alarms) == 1


def test_lav_risiko_giver_ingen_alarm():
    service = TelemetryService(FailureMonitor(FakePredictor(0.1)))
    for i in range(MIN_READINGS + 2):
        service.ingest("CP-1", reading(i))
    assert service.charger("CP-1").open_alarm is None


def test_standere_er_uafhaengige():
    service = TelemetryService()
    service.ingest("CP-1", reading(0, error_code="401"))
    service.ingest("CP-2", reading(0))
    assert service.charger("CP-1").open_alarm is not None
    assert service.charger("CP-2").open_alarm is None


def test_gamle_maalinger_fjernes():
    predictor = FakePredictor(0.1)
    service = TelemetryService(FailureMonitor(predictor))
    antal = int(HISTORY / timedelta(minutes=15)) + 50
    for i in range(antal):
        service.ingest("CP-1", reading(i))
    assert len(service._history["CP-1"]) <= int(HISTORY / timedelta(minutes=15)) + 1
