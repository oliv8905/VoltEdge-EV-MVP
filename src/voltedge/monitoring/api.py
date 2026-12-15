"""HTTP-laget: tynde endpoints, der oversætter HTTP til kald i applikationslaget.

Sikkerhed (MVP): API-nøgle i headeren X-API-Key (maskine-til-maskine fra ladestandere).
Nøglen kommer fra miljøvariablen API_KEY og står ikke i koden eller i git.
Ikke implementeret: rate limiting og HTTPS (beskrives som designet i rapporten).
"""
import logging
import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import AwareDatetime, BaseModel, Field

from voltedge.monitoring.application.service import TelemetryService
from voltedge.monitoring.domain.charger import InvalidTelemetryReadingError, TelemetryReading
from voltedge.monitoring.domain.predictor import FailureMonitor

logger = logging.getLogger("voltedge.api")
router = APIRouter()


class TelemetryIn(BaseModel):
    charger_id: str = Field(min_length=1)
    timestamp: AwareDatetime
    power_kw: float
    voltage_v: float
    current_a: float | None = None
    error_code: str | None = None
    heartbeat_ok: bool = True


class TelemetryOut(BaseModel):
    charger_status: str
    alarm_opened: bool
    alarm_reason: str | None = None
    failure_risk: float | None = None  # None = endnu ikke nok målinger
    alarm_threshold: float | None = None


def require_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    expected = os.getenv("API_KEY")
    if not expected:
        # Fejler lukket: uden konfigureret nøgle accepterer vi ingen kald
        raise HTTPException(status_code=503, detail="API_KEY er ikke konfigureret")
    if x_api_key is None or not secrets.compare_digest(x_api_key.encode(), expected.encode()):
        logger.warning("afvist kald: ugyldig API-nøgle")
        raise HTTPException(status_code=401, detail="Ugyldig API-nøgle")


@lru_cache
def get_service() -> TelemetryService:
    """Bygger servicen én gang. Uden modelfil kører API'et uden fejlforudsigelse."""
    monitor = None
    path = Path(os.getenv("MODEL_PATH", "models/failure_model.joblib"))
    if path.exists():
        from voltedge.monitoring.ml.sklearn_predictor import SklearnFailurePredictor

        monitor = FailureMonitor(SklearnFailurePredictor(path))
    else:
        logger.warning("modelfil %s findes ikke - kører uden fejlforudsigelse", path)
    return TelemetryService(monitor)


ServiceDep = Annotated[TelemetryService, Depends(get_service)]


@router.post("/telemetry", response_model=TelemetryOut,
             dependencies=[Depends(require_api_key)])
def ingest_telemetry(body: TelemetryIn, service: ServiceDep) -> TelemetryOut:
    try:
        reading = TelemetryReading(
            timestamp=body.timestamp, power_kw=body.power_kw, voltage_v=body.voltage_v,
            current_a=body.current_a, error_code=body.error_code,
            heartbeat_ok=body.heartbeat_ok,
        )
    except InvalidTelemetryReadingError as err:  # regel 2 i domænet
        logger.info("afvist måling fra %s: %s", body.charger_id, err)
        raise HTTPException(status_code=422, detail=str(err)) from err

    result = service.ingest(body.charger_id, reading)
    return TelemetryOut(
        charger_status=service.charger(body.charger_id).status.value,
        alarm_opened=result.alarm is not None,
        alarm_reason=result.alarm.reason if result.alarm else None,
        failure_risk=result.risk.score if result.risk else None,
        alarm_threshold=result.risk.threshold if result.risk else None,
    )
