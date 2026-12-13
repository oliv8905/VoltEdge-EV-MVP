"""Unit tests for Charger Monitoring (issue #6). Mønster: Arrange – Act – Assert."""

from datetime import UTC, datetime, timedelta

import pytest

from voltedge.monitoring.domain.charger import (
    AlarmAlreadyOpenError,
    Charger,
    ChargerStatus,
    InvalidTelemetryReadingError,
    NoOpenAlarmError,
    TelemetryReading,
)

NU = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
SENERE = NU + timedelta(minutes=5)


def måling(**kw) -> TelemetryReading:
    return TelemetryReading(**{"timestamp": NU, "power_kw": 7.4, "voltage_v": 400.0,
                               "current_a": 32.0, **kw})


# --- Regel 2: ugyldige målinger afvises ---
@pytest.mark.parametrize("felt", ["power_kw", "voltage_v", "current_a"])
@pytest.mark.parametrize("ugyldig", [-0.1, float("nan"), float("inf")])
def test_ugyldig_vaerdi_afvises(felt, ugyldig):
    with pytest.raises(InvalidTelemetryReadingError):
        måling(**{felt: ugyldig})


def test_tom_fejlkode_afvises():
    with pytest.raises(InvalidTelemetryReadingError):
        måling(error_code=" ")


def test_gyldig_maaling_inkl_nul_effekt():
    assert måling(power_kw=0).power_kw == 0


def test_strom_er_valgfri_og_heartbeat_har_default():
    r = TelemetryReading(timestamp=NU, power_kw=7.4, voltage_v=400.0)
    assert r.current_a is None and r.heartbeat_ok is True


@pytest.mark.parametrize("felt, urealistisk", [
    ("voltage_v", 9999.0), ("voltage_v", 0.0), ("voltage_v", 299.9), ("voltage_v", 500.1),
    ("power_kw", 400.1), ("power_kw", 1448.0),
])
def test_fysisk_umulige_vaerdier_afvises(felt, urealistisk):
    with pytest.raises(InvalidTelemetryReadingError):
        måling(**{felt: urealistisk})


def test_graensevaerdier_accepteres():
    assert måling(voltage_v=300.0, power_kw=400.0).voltage_v == 300.0
    assert måling(voltage_v=500.0).voltage_v == 500.0


# --- Regel 1: højst én åben alarm ---
def test_hoejst_en_aaben_alarm():
    c = Charger("CP-1")
    c.raise_alarm("OverCurrent", NU)
    with pytest.raises(AlarmAlreadyOpenError):
        c.raise_alarm("GroundFailure", NU)
    assert len(c.alarms) == 1 and c.status is ChargerStatus.FAULTED


def test_ny_alarm_efter_lukning():
    c = Charger("CP-1")
    c.raise_alarm("OverCurrent", NU)
    c.close_alarm(SENERE)
    assert c.status is ChargerStatus.AVAILABLE and c.open_alarm is None
    c.raise_alarm("GroundFailure", SENERE)
    assert len(c.alarms) == 2


def test_luk_uden_aaben_alarm_fejler():
    with pytest.raises(NoOpenAlarmError):
        Charger("CP-1").close_alarm(NU)


# --- register_reading ---
def test_fejlkode_aabner_alarm_men_ikke_dublet():
    c = Charger("CP-1")
    assert c.register_reading(måling()) is None  # ingen fejl, ingen alarm
    assert c.register_reading(måling(error_code="OverCurrent")) is not None
    assert c.register_reading(måling(error_code="OverCurrent")) is None  # ingen dublet
    assert len(c.alarms) == 1
