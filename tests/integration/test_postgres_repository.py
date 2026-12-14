import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from voltedge.session.domain.session import (
    ChargingSession,
    DomainError,
    MeterValue,
    SessionStatus,
)
from voltedge.session.infrastructure.repository import (
    PostgresSessionRepository,
)


@pytest.fixture
def repository():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL er ikke sat")

    engine = create_engine(url)
    charger_id = uuid4()
    connector_id = uuid4()

    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO chargers
                    (id, vendor, firmware_version, status)
                VALUES (:id, 'Test', '1.0', 'Available')
            """),
            {"id": charger_id},
        )
        conn.execute(
            text("""
                INSERT INTO connectors (id, charger_id)
                VALUES (:id, :charger_id)
            """),
            {"id": connector_id, "charger_id": charger_id},
        )

    try:
        yield PostgresSessionRepository(engine), connector_id
    finally:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM sessions WHERE connector_id = :id"),
                {"id": connector_id},
            )
            conn.execute(
                text("DELETE FROM connectors WHERE id = :id"),
                {"id": connector_id},
            )
            conn.execute(
                text("DELETE FROM chargers WHERE id = :id"),
                {"id": charger_id},
            )
        engine.dispose()


def test_save_and_get_session(repository):
    repo, connector_id = repository
    started_at = datetime.now(UTC)

    session = ChargingSession(
        connector_id=connector_id,
        started_at=started_at,
    )

    session.add_meter_value(MeterValue(started_at, 2.5))
    session.add_meter_value(
        MeterValue(started_at + timedelta(minutes=5), 5.0)
    )

    repo.save(session)

    loaded = repo.get(session.id)

    assert loaded is not None
    assert loaded.id == session.id
    assert loaded.connector_id == connector_id
    assert loaded.started_at == started_at
    assert loaded.status == SessionStatus.ACTIVE
    assert loaded.energy_kwh == 5.0
    assert loaded.meter_values == session.meter_values

    active = repo.find_active_by_connector(connector_id)
    assert active is not None
    assert active.id == session.id

    session.complete(started_at + timedelta(minutes=10))
    repo.save(session)

    loaded = repo.get(session.id)
    assert loaded is not None
    assert loaded.status == SessionStatus.COMPLETED
    assert loaded.ended_at == session.ended_at
    assert loaded.meter_values == session.meter_values
    assert repo.find_active_by_connector(connector_id) is None


def test_only_one_active_session(repository):
    repo, connector_id = repository
    started_at = datetime.now(UTC)

    repo.save(ChargingSession(connector_id, started_at))

    with pytest.raises(DomainError):
        repo.save(ChargingSession(connector_id, started_at))
