"""PostgreSQL-implementation af MonitoringStore (tabellerne står i infra/db/init.sql)."""
from datetime import datetime

from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from voltedge.monitoring.domain.charger import (
    Alarm,
    AlarmAlreadyOpenError,
    Charger,
    TelemetryReading,
)
from voltedge.monitoring.domain.predictor import FailureRisk


class PostgresMonitoringStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def load_charger(self, charger_id: str) -> Charger:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT id, reason, opened_at, closed_at
                    FROM alarms
                    WHERE charger_id = :charger_id
                    ORDER BY opened_at
                """),
                {"charger_id": charger_id},
            ).mappings().all()
        alarms = [
            Alarm(charger_id=charger_id, reason=row["reason"], opened_at=row["opened_at"],
                  closed_at=row["closed_at"], alarm_id=row["id"])
            for row in rows
        ]
        return Charger.restore(charger_id, alarms)

    def add_reading(self, charger_id: str, reading: TelemetryReading) -> bool:
        with self._engine.begin() as conn:
            result = conn.execute(
                text("""
                    INSERT INTO telemetry_readings (
                        charger_id, at, power_kw, voltage_v, current_a,
                        error_code, warning_code, heartbeat_ok
                    )
                    VALUES (
                        :charger_id, :at, :power_kw, :voltage_v, :current_a,
                        :error_code, :warning_code, :heartbeat_ok
                    )
                    ON CONFLICT (charger_id, at) DO NOTHING
                """),
                {
                    "charger_id": charger_id,
                    "at": reading.timestamp,
                    "power_kw": reading.power_kw,
                    "voltage_v": reading.voltage_v,
                    "current_a": reading.current_a,
                    "error_code": reading.error_code,
                    "warning_code": reading.warning_code,
                    "heartbeat_ok": reading.heartbeat_ok,
                },
            )
        return result.rowcount == 1

    def recent_readings(self, charger_id: str, since: datetime) -> list[TelemetryReading]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT at, power_kw, voltage_v, current_a,
                           error_code, warning_code, heartbeat_ok
                    FROM telemetry_readings
                    WHERE charger_id = :charger_id AND at >= :since
                    ORDER BY at
                """),
                {"charger_id": charger_id, "since": since},
            ).mappings().all()
        return [
            TelemetryReading(
                timestamp=row["at"],
                power_kw=float(row["power_kw"]),
                voltage_v=float(row["voltage_v"]),
                current_a=None if row["current_a"] is None else float(row["current_a"]),
                error_code=row["error_code"],
                warning_code=row["warning_code"],
                heartbeat_ok=row["heartbeat_ok"],
            )
            for row in rows
        ]

    def save_alarm(self, alarm: Alarm) -> None:
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    text("""
                        INSERT INTO alarms (id, charger_id, reason, opened_at, closed_at)
                        VALUES (:id, :charger_id, :reason, :opened_at, :closed_at)
                        ON CONFLICT (id) DO UPDATE SET closed_at = EXCLUDED.closed_at
                    """),
                    {
                        "id": alarm.alarm_id,
                        "charger_id": alarm.charger_id,
                        "reason": alarm.reason,
                        "opened_at": alarm.opened_at,
                        "closed_at": alarm.closed_at,
                    },
                )
        except IntegrityError as exc:
            diag = getattr(exc.orig, "diag", None)
            if getattr(diag, "constraint_name", None) == "ux_open_alarm_per_charger":
                raise AlarmAlreadyOpenError(
                    f"{alarm.charger_id} har allerede en åben alarm"
                ) from exc
            raise

    def save_risk(self, charger_id: str, at: datetime, risk: FailureRisk) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text("""
                    INSERT INTO failure_risk_assessments
                        (charger_id, assessed_at, risk_score, threshold)
                    VALUES (:charger_id, :assessed_at, :risk_score, :threshold)
                """),
                {"charger_id": charger_id, "assessed_at": at,
                 "risk_score": risk.score, "threshold": risk.threshold},
            )
