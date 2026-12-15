"""Integrationstests mod en rigtig PostgreSQL (kører, når TEST_DATABASE_URL er sat, som i CI)."""
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from voltedge.monitoring.domain.charger import Alarm, AlarmAlreadyOpenError, TelemetryReading
from voltedge.monitoring.domain.predictor import FailureRisk
from voltedge.monitoring.infrastructure.postgres_store import PostgresMonitoringStore

T0 = datetime(2026, 2, 1, 12, 0, tzinfo=UTC)


def maaling(minutter: int, **kw) -> TelemetryReading:
    return TelemetryReading(T0 + timedelta(minutes=minutter), power_kw=7.0,
                            voltage_v=400.0, **kw)


@pytest.fixture
def store():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL er ikke sat")
    engine = create_engine(url)
    charger_id = f"TEST-{uuid4()}"
    try:
        yield PostgresMonitoringStore(engine), charger_id, engine
    finally:
        with engine.begin() as conn:
            for table in ("telemetry_readings", "alarms", "failure_risk_assessments"):
                conn.execute(text(f"DELETE FROM {table} WHERE charger_id = :c"),
                             {"c": charger_id})
        engine.dispose()


def test_samme_maaling_to_gange_gemmes_kun_en_gang(store):
    repo, charger_id, _ = store
    assert repo.add_reading(charger_id, maaling(0)) is True
    assert repo.add_reading(charger_id, maaling(0)) is False
    assert len(repo.recent_readings(charger_id, T0)) == 1


def test_maalinger_hentes_i_raekkefoelge_og_afgraenses_af_since(store):
    repo, charger_id, _ = store
    for minutter in (30, 0, 15, 45):
        repo.add_reading(charger_id, maaling(minutter, warning_code="301"))
    hentet = repo.recent_readings(charger_id, T0 + timedelta(minutes=15))
    assert [r.timestamp for r in hentet] == [T0 + timedelta(minutes=m) for m in (15, 30, 45)]
    assert hentet[0].warning_code == "301" and hentet[0].heartbeat_ok is True


def test_alarm_gemmes_genindlaeses_og_lukkes(store):
    repo, charger_id, _ = store
    charger = repo.load_charger(charger_id)
    alarm = charger.raise_alarm("302", T0)
    repo.save_alarm(alarm)

    genindlaest = repo.load_charger(charger_id)
    assert genindlaest.open_alarm is not None
    assert genindlaest.open_alarm.alarm_id == alarm.alarm_id
    assert genindlaest.status.value == "faulted"

    genindlaest.close_alarm(T0 + timedelta(hours=1))
    repo.save_alarm(genindlaest.alarms[0])
    assert repo.load_charger(charger_id).open_alarm is None


def test_databasen_afviser_to_aabne_alarmer_paa_samme_stander(store):
    repo, charger_id, _ = store
    repo.save_alarm(Alarm(charger_id=charger_id, reason="302", opened_at=T0))
    with pytest.raises(AlarmAlreadyOpenError):
        repo.save_alarm(Alarm(charger_id=charger_id, reason="402", opened_at=T0))


def test_risikovurdering_gemmes(store):
    repo, charger_id, engine = store
    repo.save_risk(charger_id, T0, FailureRisk(score=0.7, threshold=0.52))
    with engine.connect() as conn:
        antal = conn.execute(
            text("SELECT count(*) FROM failure_risk_assessments WHERE charger_id = :c"),
            {"c": charger_id},
        ).scalar_one()
    assert antal == 1
