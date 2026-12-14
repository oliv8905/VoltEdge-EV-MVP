"""PostgreSQL repository til ChargingSession."""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from ..domain.services import SessionRepository
from ..domain.session import (
    ChargingSession,
    DomainError,
    MeterValue,
    SessionStatus,
)


class PostgresSessionRepository(SessionRepository):

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, session: ChargingSession) -> None:
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    text("""
                        INSERT INTO sessions (
                            id, connector_id, started_at,
                            ended_at, status, energy_kwh
                        )
                        VALUES (
                            :id, :connector_id, :started_at,
                            :ended_at, :status, :energy_kwh
                        )
                        ON CONFLICT (id) DO UPDATE SET
                            ended_at = EXCLUDED.ended_at,
                            status = EXCLUDED.status,
                            energy_kwh = EXCLUDED.energy_kwh
                    """),
                    {
                        "id": session.id,
                        "connector_id": session.connector_id,
                        "started_at": session.started_at,
                        "ended_at": session.ended_at,
                        "status": session.status.value,
                        "energy_kwh": session.energy_kwh,
                    },
                )

                conn.execute(
                    text("""
                        DELETE FROM meter_values
                        WHERE session_id = :session_id
                    """),
                    {"session_id": session.id},
                )

                for index, value in enumerate(session.meter_values):
                    conn.execute(
                        text("""
                            INSERT INTO meter_values (
                                session_id, at, kwh, sequence_no
                            )
                            VALUES (
                                :session_id, :at, :kwh, :sequence_no
                            )
                        """),
                        {
                            "session_id": session.id,
                            "at": value.at,
                            "kwh": value.kwh,
                            "sequence_no": index,
                        },
                    )

        except IntegrityError as exc:
            diag = getattr(exc.orig, "diag", None)
            if getattr(diag, "constraint_name", None) == (
                "ux_active_session_connector"
            ):
                raise DomainError(
                    "Connectoren har allerede en aktiv session"
                ) from exc
            raise

    def get(self, session_id: UUID) -> ChargingSession | None:
        return self._load("s.id = :value", session_id)

    def find_active_by_connector(
        self, connector_id: UUID
    ) -> ChargingSession | None:
        return self._load(
            "s.connector_id = :value AND s.status = 'ACTIVE'",
            connector_id,
        )

    def _load(
        self, condition: str, value: UUID
    ) -> ChargingSession | None:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(f"""
                    SELECT s.*, m.at AS meter_at,
                           m.kwh AS meter_kwh
                    FROM sessions s
                    LEFT JOIN meter_values m
                        ON m.session_id = s.id
                    WHERE {condition}
                    ORDER BY m.sequence_no
                """),
                {"value": value},
            ).mappings().all()

        if not rows:
            return None

        row = rows[0]

        return ChargingSession(
            id=row["id"],
            connector_id=row["connector_id"],
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            status=SessionStatus(row["status"]),
            meter_values=[
                MeterValue(
                    at=item["meter_at"],
                    kwh=float(item["meter_kwh"]),
                )
                for item in rows
                if item["meter_at"] is not None
            ],
        )
