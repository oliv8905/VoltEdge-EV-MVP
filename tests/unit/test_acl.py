"""Tests for oversættelsen fra CSV-række til domænets TelemetryReading."""
import pytest

from voltedge.monitoring.acl import reading_from_row
from voltedge.monitoring.domain.charger import InvalidTelemetryReadingError

RAEKKE = {
    "tidspunkt": "2026-01-01T00:00:00Z", "stander_id": "CP001", "effekt_kw": "7.40",
    "spaending_v": "403.8", "fejlkode": "0", "heartbeat": "1",
}


def test_fejlkode_nul_bliver_til_ingen_fejl():
    assert reading_from_row(RAEKKE).error_code is None


def test_fejlkode_tal_bliver_til_tekst():
    r = reading_from_row({**RAEKKE, "fejlkode": "402"})
    assert r.error_code == "402" and r.warning_code is None


def test_varselskode_bliver_ikke_en_fejlkode():
    r = reading_from_row({**RAEKKE, "fejlkode": "401"})
    assert r.error_code is None and r.warning_code == "401"


def test_heartbeat_oversaettes():
    assert reading_from_row(RAEKKE).heartbeat_ok is True
    assert reading_from_row({**RAEKKE, "heartbeat": "0"}).heartbeat_ok is False


@pytest.mark.parametrize("felt", ["effekt_kw", "spaending_v"])
def test_tomt_felt_afvises(felt):
    with pytest.raises(InvalidTelemetryReadingError):
        reading_from_row({**RAEKKE, felt: ""})


def test_urealistisk_spaending_afvises():
    with pytest.raises(InvalidTelemetryReadingError):
        reading_from_row({**RAEKKE, "spaending_v": "9999.9"})


def test_ugyldigt_tidspunkt_afvises():
    with pytest.raises(InvalidTelemetryReadingError):
        reading_from_row({**RAEKKE, "tidspunkt": "i går"})
