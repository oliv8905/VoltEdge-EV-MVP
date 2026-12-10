"""Regler, der ikke hører til ét aggregat, ligger i en domain service."""
from __future__ import annotations

from datetime import datetime
from typing import Protocol
from uuid import UUID

from .session import ChargingSession, DomainError


class SessionRepository(Protocol):
    """Port. Implementeres i infrastrukturlaget (PostgreSQL)."""

    def find_active_by_connector(self, connector_id: UUID) -> ChargingSession | None: ...
    def save(self, session: ChargingSession) -> None: ...


class SessionStarter:
    """Invariant: en connector har højst én aktiv session.

    Håndhæves her OG som partielt unikt indeks i databasen (sidste forsvarslinje).
    """

    def __init__(self, repo: SessionRepository) -> None:
        self._repo = repo

    def start(self, connector_id: UUID, at: datetime) -> ChargingSession:
        if self._repo.find_active_by_connector(connector_id) is not None:
            raise DomainError("Connectoren har allerede en aktiv session")
        session = ChargingSession(connector_id=connector_id, started_at=at)
        self._repo.save(session)
        return session
