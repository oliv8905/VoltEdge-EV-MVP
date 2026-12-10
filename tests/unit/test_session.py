from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from voltedge.session.domain.services import SessionStarter
from voltedge.session.domain.session import (
    ChargingSession,
    DomainError,
    MeterValue,
    SessionCompleted,
    SessionStatus,
)

T0 = datetime(2026, 12, 1, 8, 0)


class FakeRepo:
    def __init__(self):
        self.items = []

    def find_active_by_connector(self, connector_id):
        return next(
            (
                s
                for s in self.items
                if s.connector_id == connector_id and s.status is SessionStatus.ACTIVE
            ),
            None,
        )

    def save(self, session):
        self.items.append(session)


def test_negativ_energi_afvises():
    with pytest.raises(DomainError):
        MeterValue(T0, -1)


def test_session_kan_kun_afsluttes_een_gang_og_er_idempotent():
    s = ChargingSession(connector_id=uuid4(), started_at=T0)
    s.add_meter_value(MeterValue(T0 + timedelta(minutes=10), 5.0))
    s.complete(T0 + timedelta(minutes=30))
    s.complete(T0 + timedelta(minutes=40))  # samme request igen
    assert s.ended_at == T0 + timedelta(minutes=30)
    assert len([e for e in s.events if isinstance(e, SessionCompleted)]) == 1


def test_kumulativ_energi_maa_ikke_falde():
    s = ChargingSession(connector_id=uuid4(), started_at=T0)
    s.add_meter_value(MeterValue(T0 + timedelta(minutes=1), 5.0))
    with pytest.raises(DomainError):
        s.add_meter_value(MeterValue(T0 + timedelta(minutes=2), 4.0))


def test_maaling_efter_afslutning_afvises():
    s = ChargingSession(connector_id=uuid4(), started_at=T0)
    s.complete(T0 + timedelta(minutes=5))
    with pytest.raises(DomainError):
        s.add_meter_value(MeterValue(T0 + timedelta(minutes=6), 1.0))


def test_en_aktiv_session_pr_connector():
    starter = SessionStarter(FakeRepo())
    connector = uuid4()
    starter.start(connector, T0)
    with pytest.raises(DomainError):
        starter.start(connector, T0 + timedelta(minutes=1))
