"""Applikationslag: binder domænet sammen. Her ligger INGEN forretningsregler.

Reglerne ligger i Charger (alarmer), TelemetryReading (gyldige målinger) og
FailureMonitor (forudsigelse). Denne klasse styrer bare rækkefølgen af kaldene.

MVP-begrænsning: standere og målinger holdes i hukommelsen og går tabt ved genstart.
Persistering af Charger/telemetri er designet (rapportens figur 10), men ikke implementeret.
"""
import logging
import threading
from dataclasses import dataclass
from datetime import timedelta

from voltedge.monitoring.domain.charger import Alarm, Charger, TelemetryReading
from voltedge.monitoring.domain.predictor import FailureMonitor, FailureRisk

logger = logging.getLogger("voltedge.monitoring")

HISTORY = timedelta(hours=48)  # så længe gemmer vi målinger pr. stander
MIN_READINGS = 96  # vi forudsiger først, når der er et døgn med målinger (96 x 15 min)


@dataclass(frozen=True)
class IngestResult:
    alarm: Alarm | None  # alarm, der blev åbnet af denne måling
    risk: FailureRisk | None  # None hvis der endnu ikke er nok målinger


class TelemetryService:
    def __init__(self, monitor: FailureMonitor | None = None) -> None:
        self._monitor = monitor
        self._chargers: dict[str, Charger] = {}
        self._history: dict[str, list[TelemetryReading]] = {}
        self._lock = threading.Lock()  # API'et kører i flere tråde

    def charger(self, charger_id: str) -> Charger:
        with self._lock:
            return self._chargers.setdefault(charger_id, Charger(charger_id))

    def ingest(self, charger_id: str, reading: TelemetryReading) -> IngestResult:
        with self._lock:
            charger = self._chargers.setdefault(charger_id, Charger(charger_id))
            history = self._history.setdefault(charger_id, [])

            alarm = charger.register_reading(reading)  # en fejlkode kan åbne en alarm
            history.append(reading)
            cutoff = reading.timestamp - HISTORY
            history[:] = [r for r in history if r.timestamp >= cutoff]

            risk = None
            if self._monitor is not None and len(history) >= MIN_READINGS:
                risk, predicted = self._monitor.check_with_risk(charger, history,
                                                                reading.timestamp)
                alarm = alarm or predicted

            if alarm is not None:
                logger.warning("alarm_opened charger=%s reason=%s", charger_id, alarm.reason)
            return IngestResult(alarm, risk)
