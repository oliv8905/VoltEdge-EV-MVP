"""Fejlforudsigelse som domain service (rapportens afsnit 4 og 6).

Domænet kender KUN begreberne her (FailureRisk, FailurePredictor). Selve ML-modellen
(scikit-learn) ligger uden for domænet, i voltedge/monitoring/ml/, og kan udskiftes uden
at røre ved reglerne i Charger.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from .charger import Alarm, Charger, TelemetryReading

PREDICTED_FAILURE = "PredictedFailure"


@dataclass(frozen=True)
class FailureRisk:
    """Value object: sandsynlighed for fejl inden for 24 timer og den tærskel, der udløser alarm."""

    score: float
    threshold: float

    def __post_init__(self) -> None:
        if not 0.0 <= self.score <= 1.0:
            raise ValueError("score skal ligge mellem 0 og 1")
        if not 0.0 <= self.threshold <= 1.0:
            raise ValueError("threshold skal ligge mellem 0 og 1")

    @property
    def is_high(self) -> bool:
        return self.score >= self.threshold


class FailurePredictor(Protocol):
    """Port: 'giv mig en risiko ud fra de seneste målinger for én stander'."""

    def assess(self, readings: Sequence[TelemetryReading]) -> FailureRisk: ...


class FailureMonitor:
    """Domain service: bruger forudsigelsen til at åbne en alarm på standeren.

    Reglen 'højst én åben alarm' ligger stadig i Charger. Her undgår vi bare at kalde
    raise_alarm, når der allerede er en alarm, så en høj risiko ikke giver en fejl.
    """

    def __init__(self, predictor: FailurePredictor) -> None:
        self._predictor = predictor

    def check_with_risk(self, charger: Charger, readings: Sequence[TelemetryReading],
                        at: datetime) -> tuple[FailureRisk, Alarm | None]:
        """Som check, men giver også risikoen tilbage (til API-svar og logning)."""
        risk = self._predictor.assess(readings)
        alarm = None
        if risk.is_high and charger.open_alarm is None:
            alarm = charger.raise_alarm(PREDICTED_FAILURE, at)
        return risk, alarm

    def check(self, charger: Charger, readings: Sequence[TelemetryReading],
              at: datetime) -> Alarm | None:
        return self.check_with_risk(charger, readings, at)[1]
