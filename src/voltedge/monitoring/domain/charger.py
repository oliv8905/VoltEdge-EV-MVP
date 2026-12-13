"""Charger Monitoring-domænet (issue #6).

Tre byggesten fra DDD:
  Charger          = aggregate root (ejer alarmerne og håndhæver reglerne)
  Alarm            = entitet (har identitet: alarm_id)
  TelemetryReading = value object (ingen identitet, uforanderlig, validerer sig selv)

Forretningsregler (håndhæves HER, ikke i API'et):
  1. En stander har højst én åben alarm.
  2. Ugyldige målinger afvises.
"""

import math
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4


class InvalidTelemetryReadingError(ValueError):
    """Målingen bryder reglen om gyldig telemetri."""


class AlarmAlreadyOpenError(Exception):
    """Standeren har allerede en åben alarm."""


class NoOpenAlarmError(Exception):
    """Der er ingen åben alarm at lukke."""


class ChargerStatus(str, Enum):  # jf. case A7.1
    AVAILABLE = "available"
    OCCUPIED = "occupied"
    FAULTED = "faulted"


@dataclass(frozen=True)  # frozen = uforanderlig; dataclass giver lighed på værdi
class TelemetryReading:
    """Value object: én måling. Ugyldige målinger kan aldrig oprettes."""

    timestamp: datetime
    power_kw: float
    voltage_v: float
    current_a: float
    error_code: str | None = None

    def __post_init__(self) -> None:
        # Regel 2: de tre tal skal være endelige og ikke negative
        for tal in ("power_kw", "voltage_v", "current_a"):
            værdi = getattr(self, tal)
            if not math.isfinite(værdi) or værdi < 0:
                raise InvalidTelemetryReadingError(f"{tal} skal være ≥ 0 og endeligt")
        # En fejlkode må ikke være tom tekst (None = ingen fejl)
        if self.error_code is not None and not self.error_code.strip():
            raise InvalidTelemetryReadingError("error_code må ikke være tom")


@dataclass
class Alarm:
    """Entitet: identificeres på alarm_id alene (compare=False på resten)."""

    charger_id: str = field(compare=False)
    reason: str = field(compare=False)
    opened_at: datetime = field(compare=False)
    closed_at: datetime | None = field(default=None, compare=False)
    alarm_id: UUID = field(default_factory=uuid4)

    @property
    def is_open(self) -> bool:
        return self.closed_at is None


class Charger:
    """Aggregate root: al ændring af alarmer går gennem Charger."""

    def __init__(self, charger_id: str) -> None:
        self.charger_id = charger_id
        self.status = ChargerStatus.AVAILABLE
        self.last_reading: TelemetryReading | None = None
        self._alarms: list[Alarm] = []  # privat, så udefra ikke kan omgå reglerne

    @property
    def alarms(self) -> tuple[Alarm, ...]:
        return tuple(self._alarms)  # skrivebeskyttet kopi

    @property
    def open_alarm(self) -> Alarm | None:
        return next((a for a in self._alarms if a.is_open), None)

    def raise_alarm(self, reason: str, at: datetime) -> Alarm:
        # Regel 1: højst én åben alarm
        if self.open_alarm:
            raise AlarmAlreadyOpenError(f"{self.charger_id} har allerede en åben alarm")
        alarm = Alarm(self.charger_id, reason, at)
        self._alarms.append(alarm)
        self.status = ChargerStatus.FAULTED
        return alarm

    def close_alarm(self, at: datetime) -> Alarm:
        alarm = self.open_alarm
        if not alarm:
            raise NoOpenAlarmError(f"{self.charger_id} har ingen åben alarm")
        alarm.closed_at = at
        self.status = ChargerStatus.AVAILABLE
        return alarm

    def register_reading(self, reading: TelemetryReading) -> Alarm | None:
        """Gem målingen; fejlkode åbner en alarm, men aldrig en dublet."""
        self.last_reading = reading
        if reading.error_code and not self.open_alarm:
            return self.raise_alarm(reading.error_code, reading.timestamp)
        return None
