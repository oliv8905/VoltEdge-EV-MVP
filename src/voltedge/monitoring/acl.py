"""Anti-corruption layer: oversætter datageneratorens CSV-rækker til domænets sprog.

Datakilden (scripts/generer_ladestander_data.py) bruger danske kolonner og tal som
fejlkoder (0 = ingen fejl). Domænet bruger TelemetryReading. Oversættelsen sker KUN her,
så datakildens måde at gøre tingene på ikke trænger ind i domænemodellen (jf. rapportens
context map, afsnit 3).
"""
from datetime import datetime

from voltedge.monitoring.domain.charger import (
    InvalidTelemetryReadingError,
    TelemetryReading,
)


def split_code(code: int) -> tuple[str | None, str | None]:
    """Del datakildens kode i (fejlkode, varselskode).

    Konvention i vores syntetiske data: 0 = ingen kode, koder der ender på 1 (fx 301, 401)
    er tidlige varsler, og koder der ender på 2 (fx 302, 402) er fejl. En varselskode åbner
    ikke en alarm, men modellen bruger den. Reglen hører til her og ikke i domænet, fordi den
    er datakildens egen måde at kode på (anti-corruption layer).
    """
    if code == 0:
        return None, None
    if code % 10 == 1:
        return None, str(code)
    return str(code), None


def _number(row: dict[str, str], key: str) -> float:
    raw = (row.get(key) or "").strip()
    if not raw:
        raise InvalidTelemetryReadingError(f"{key} mangler")
    try:
        return float(raw)
    except ValueError as err:
        raise InvalidTelemetryReadingError(f"{key} er ikke et tal: {raw!r}") from err


def reading_from_row(row: dict[str, str]) -> TelemetryReading:
    """Oversæt én CSV-række. Kaster InvalidTelemetryReadingError, hvis rækken er ubrugelig."""
    try:
        timestamp = datetime.fromisoformat(row["tidspunkt"])
    except (KeyError, ValueError) as err:
        raise InvalidTelemetryReadingError("tidspunkt mangler eller er ugyldigt") from err
    code = int(_number(row, "fejlkode")) if (row.get("fejlkode") or "").strip() else 0
    error_code, warning_code = split_code(code)
    return TelemetryReading(
        timestamp=timestamp,
        power_kw=_number(row, "effekt_kw"),
        voltage_v=_number(row, "spaending_v"),
        error_code=error_code,
        warning_code=warning_code,
        heartbeat_ok=(row.get("heartbeat") or "").strip() == "1",
    )
