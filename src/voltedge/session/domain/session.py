"""Charging Session-contextet: aggregatet ChargingSession.

Forretningsreglerne (invarianterne) ligger HER i domænet og ikke i API-endpoints.
Se rapportens afsnit 3-4 (ubiquitous language og domænemodel).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4


class SessionStatus(str, Enum):
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"


class DomainError(Exception):
    """Brud på en forretningsregel."""


@dataclass(frozen=True)
class MeterValue:
    """Value object: en måling af leveret energi (kWh) på et tidspunkt."""

    at: datetime
    kwh: float

    def __post_init__(self) -> None:
        if self.kwh < 0:
            raise DomainError("Energi (kWh) kan ikke være negativ")


@dataclass(frozen=True)
class SessionCompleted:
    """Domænehændelse (fortid, uforanderlig)."""

    session_id: UUID
    energy_kwh: float


@dataclass
class ChargingSession:
    """Aggregate root. Ejer sine MeterValues og sin livscyklus."""

    connector_id: UUID
    started_at: datetime
    id: UUID = field(default_factory=uuid4)
    status: SessionStatus = SessionStatus.ACTIVE
    ended_at: datetime | None = None
    meter_values: list[MeterValue] = field(default_factory=list)
    events: list[object] = field(default_factory=list)  # publiceres senere via outbox

    def add_meter_value(self, value: MeterValue) -> None:
        if self.status is not SessionStatus.ACTIVE:
            raise DomainError("Kan ikke tilføje måling til en afsluttet session")
        if value.at < self.started_at:
            raise DomainError("Måling kan ikke ligge før sessionens start")
        if self.meter_values and value.kwh < self.meter_values[-1].kwh:
            raise DomainError("Kumulativ energi må ikke falde")
        self.meter_values.append(value)

    def complete(self, ended_at: datetime) -> None:
        """Idempotent: en gentagen anmodning ændrer ikke noget (samme request to gange)."""
        if self.status is SessionStatus.COMPLETED:
            return
        if ended_at < self.started_at:
            raise DomainError("Sluttidspunkt kan ikke ligge før start")
        self.status = SessionStatus.COMPLETED
        self.ended_at = ended_at
        self.events.append(SessionCompleted(self.id, self.energy_kwh))

    @property
    def energy_kwh(self) -> float:
        """Afregningsgrundlag: sidste kumulative måling."""
        return self.meter_values[-1].kwh if self.meter_values else 0.0
