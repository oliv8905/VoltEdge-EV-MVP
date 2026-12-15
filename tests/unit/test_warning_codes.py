"""Tests for varselskoder, split_code og genopbygning af Charger fra gemte alarmer."""
from datetime import UTC, datetime, timedelta

import pytest

from voltedge.monitoring.acl import split_code
from voltedge.monitoring.domain.charger import (
    Alarm,
    Charger,
    ChargerStatus,
    InvalidTelemetryReadingError,
    TelemetryReading,
)
from voltedge.monitoring.ml.features import compute_features, readings_to_frame

NU = datetime(2026, 2, 20, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize("kode, forventet", [
    (0, (None, None)), (301, (None, "301")), (401, (None, "401")),
    (302, ("302", None)), (502, ("502", None)),
])
def test_split_code(kode, forventet):
    assert split_code(kode) == forventet


def test_varselskode_aabner_ikke_alarm():
    c = Charger("CP-1")
    r = TelemetryReading(NU, power_kw=7.0, voltage_v=400.0, warning_code="301")
    assert c.register_reading(r) is None and c.open_alarm is None


def test_tom_varselskode_afvises():
    with pytest.raises(InvalidTelemetryReadingError):
        TelemetryReading(NU, power_kw=7.0, voltage_v=400.0, warning_code=" ")


def test_varselskoder_taeller_som_koder_i_features():
    readings = [TelemetryReading(NU + timedelta(minutes=15 * i), 7.0, 400.0,
                                 warning_code="301" if i < 3 else None) for i in range(10)]
    assert compute_features(readings_to_frame(readings))["fault_code_count_24h"] == 3


def test_restore_genopbygger_stander_med_aaben_alarm():
    alarm = Alarm(charger_id="CP-1", reason="302", opened_at=NU)
    c = Charger.restore("CP-1", [alarm])
    assert c.open_alarm is alarm and c.status is ChargerStatus.FAULTED


def test_restore_uden_alarmer_er_ledig():
    assert Charger.restore("CP-1", []).status is ChargerStatus.AVAILABLE
