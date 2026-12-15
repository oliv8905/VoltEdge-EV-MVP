"""Applikationslag: binder domænet sammen. Her ligger INGEN forretningsregler.

Reglerne ligger i Charger (alarmer), TelemetryReading (gyldige målinger) og
FailureMonitor (forudsigelse). Denne klasse styrer bare rækkefølgen af kaldene og beder
et MonitoringStore om at gemme resultatet (PostgreSQL i drift, hukommelsen i tests).
"""
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from voltedge.monitoring.application.store import InMemoryMonitoringStore, MonitoringStore
from voltedge.monitoring.domain.charger import Alarm, Charger, TelemetryReading
from voltedge.monitoring.domain.predictor import FailureMonitor, FailureRisk

logger = logging.getLogger("voltedge.monitoring")

HISTORY = timedelta(hours=48)  # så langt tilbage henter vi målinger til forudsigelsen
MIN_READINGS = 96  # vi forudsiger først, når der er et døgn med målinger (96 x 15 min)


@dataclass(frozen=True)
class IngestResult:
    alarm: Alarm | None  # alarm, der blev åbnet af denne måling
    risk: FailureRisk | None  # None hvis der endnu ikke er nok målinger
    duplicate: bool = False  # True hvis samme stander og tidspunkt allerede var gemt


class TelemetryService:
    def __init__(self, monitor: FailureMonitor | None = None,
                 store: MonitoringStore | None = None) -> None:
        self._monitor = monitor
        self._store = store if store is not None else InMemoryMonitoringStore()
        self._lock = threading.Lock()  # API'et kører i flere tråde

    def charger(self, charger_id: str) -> Charger:
        return self._store.load_charger(charger_id)

    def ingest(self, charger_id: str, reading: TelemetryReading) -> IngestResult:
        with self._lock:
            # Samme måling to gange ændrer ikke noget (idempotent)
            if not self._store.add_reading(charger_id, reading):
                return IngestResult(alarm=None, risk=None, duplicate=True)

            charger = self._store.load_charger(charger_id)
            alarm = charger.register_reading(reading)  # en fejlkode kan åbne en alarm
            if alarm is not None:
                self._store.save_alarm(alarm)

            risk = None
            if self._monitor is not None:
                history = self._store.recent_readings(charger_id, reading.timestamp - HISTORY)
                if len(history) >= MIN_READINGS:
                    risk, predicted = self._monitor.check_with_risk(
                        charger, history, reading.timestamp)
                    self._store.save_risk(charger_id, reading.timestamp, risk)
                    if predicted is not None:
                        self._store.save_alarm(predicted)
                        alarm = alarm or predicted

            if alarm is not None:
                logger.warning("alarm_opened charger=%s reason=%s", charger_id, alarm.reason)
            return IngestResult(alarm, risk)

    def close_alarm(self, charger_id: str, at: datetime) -> Alarm:
        """En tekniker kvitterer: lukker standerens åbne alarm (NoOpenAlarmError hvis ingen)."""
        with self._lock:
            charger = self._store.load_charger(charger_id)
            alarm = charger.close_alarm(at)
            self._store.save_alarm(alarm)
            logger.info("alarm_closed charger=%s", charger_id)
            return alarm
