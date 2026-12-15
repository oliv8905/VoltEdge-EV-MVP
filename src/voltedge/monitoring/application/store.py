"""Port til lagring af målinger, alarmer og risikovurderinger (Charger Monitoring).

Applikationslaget kender kun denne grænseflade. PostgreSQL-versionen ligger i
voltedge/monitoring/infrastructure/postgres_store.py. Versionen i hukommelsen bruges til tests
og som reserve, hvis der ikke er en database (data går så tabt ved genstart).
"""
from datetime import datetime
from typing import Protocol

from voltedge.monitoring.domain.charger import Alarm, Charger, TelemetryReading
from voltedge.monitoring.domain.predictor import FailureRisk


class MonitoringStore(Protocol):
    def load_charger(self, charger_id: str) -> Charger:
        """Hent standeren med sine alarmer (en ny, tom stander, hvis den ikke kendes)."""
        ...

    def add_reading(self, charger_id: str, reading: TelemetryReading) -> bool:
        """Gem målingen. Returnerer False, hvis samme stander og tidspunkt allerede findes."""
        ...

    def recent_readings(self, charger_id: str, since: datetime) -> list[TelemetryReading]:
        """Målinger fra 'since' og frem, ældste først."""
        ...

    def save_alarm(self, alarm: Alarm) -> None: ...

    def save_risk(self, charger_id: str, at: datetime, risk: FailureRisk) -> None: ...


class InMemoryMonitoringStore:
    def __init__(self) -> None:
        self._chargers: dict[str, Charger] = {}
        self._readings: dict[str, dict[datetime, TelemetryReading]] = {}
        self.risks: list[tuple[str, datetime, FailureRisk]] = []

    def load_charger(self, charger_id: str) -> Charger:
        return self._chargers.setdefault(charger_id, Charger(charger_id))

    def add_reading(self, charger_id: str, reading: TelemetryReading) -> bool:
        readings = self._readings.setdefault(charger_id, {})
        if reading.timestamp in readings:
            return False
        readings[reading.timestamp] = reading
        return True

    def recent_readings(self, charger_id: str, since: datetime) -> list[TelemetryReading]:
        readings = self._readings.get(charger_id, {})
        return sorted((r for r in readings.values() if r.timestamp >= since),
                      key=lambda r: r.timestamp)

    def save_alarm(self, alarm: Alarm) -> None:
        pass  # alarmen ligger allerede i Charger-objektet, som vi holder i hukommelsen

    def save_risk(self, charger_id: str, at: datetime, risk: FailureRisk) -> None:
        self.risks.append((charger_id, at, risk))
