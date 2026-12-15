"""Charger Monitoring-domænet (issue #6).

Tre byggesten fra DDD:
  Charger          = aggregate root (ejer alarmerne og håndhæver reglerne)
  Alarm            = entitet (har identitet: alarm_id)
  TelemetryReading = value object (ingen identitet, uforanderlig, validerer sig selv)

Forretningsregler (håndhæves HER, ikke i API'et):
  1. En stander har højst én åben alarm.
  2. Ugyldige målinger afvises (negative, uendelige og fysisk umulige værdier).
"""

import math
from collections.abc import Iterable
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


# Fysisk mulige værdier. Uden for disse regnes en måling som sensorfejl (case A4.1).
# De samme grænser bruges i scripts/train_failure_model.py (VOLT_RANGE og MAX_KW).
VOLTAGE_RANGE_V = (300.0, 500.0)
MAX_POWER_KW = 400.0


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
    current_a: float | None = None  # findes ikke i alle datakilder
    error_code: str | None = None  # None = ingen fejl. En fejlkode åbner en alarm
    heartbeat_ok: bool = True  # False = standeren udeblev med sit heartbeat
    warning_code: str | None = None  # tidligt varsel: åbner IKKE en alarm, men bruges af modellen

    def __post_init__(self) -> None:
        # Regel 2a: tallene skal være endelige og ikke negative
        tal = {"power_kw": self.power_kw, "voltage_v": self.voltage_v}
        if self.current_a is not None:
            tal["current_a"] = self.current_a
        for navn, vaerdi in tal.items():
            if not math.isfinite(vaerdi) or vaerdi < 0:
                raise InvalidTelemetryReadingError(f"{navn} skal være ≥ 0 og endeligt")
        # Regel 2b: og fysisk mulige (ellers er det en sensorfejl)
        if self.power_kw > MAX_POWER_KW:
            raise InvalidTelemetryReadingError(f"power_kw over {MAX_POWER_KW}")
        low, high = VOLTAGE_RANGE_V
        if not low <= self.voltage_v <= high:
            raise InvalidTelemetryReadingError(f"voltage_v uden for {low}-{high}")
        # En fejlkode må ikke være tom tekst (None = ingen fejl)
        if self.error_code is not None and not self.error_code.strip():
            raise InvalidTelemetryReadingError("error_code må ikke være tom")
        if self.warning_code is not None and not self.warning_code.strip():
            raise InvalidTelemetryReadingError("warning_code må ikke være tom")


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

    @classmethod
    def restore(cls, charger_id: str, alarms: Iterable[Alarm]) -> "Charger":
        """Genopbyg en stander fra gemte alarmer (bruges af repositoryet, ikke af forretningslogik)."""
        charger = cls(charger_id)
        charger._alarms = list(alarms)
        if charger.open_alarm:
            charger.status = ChargerStatus.FAULTED
        return charger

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
