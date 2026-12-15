"""Features til fejlforudsigelse. SKAL give de samme tal som make_features i
scripts/train_failure_model.py, ellers forudsiger modellen på andre data, end den er trænet på.
"""
from collections.abc import Sequence

import pandas as pd

from voltedge.monitoring.domain.charger import TelemetryReading

STEP = pd.Timedelta("15min")
WINDOW = "24h"
STEPS_24H = 96


def readings_to_frame(readings: Sequence[TelemetryReading]) -> pd.DataFrame:
    """Gør målinger til et fast 15-minutters raster, der slutter ved den seneste måling.

    Manglende målinger bliver til NaN og tæller som udeblevet heartbeat (som i træningen).
    """
    if not readings:
        raise ValueError("Der er ingen målinger at forudsige ud fra")
    rows = pd.DataFrame({
        "tidspunkt": [pd.Timestamp(r.timestamp).tz_convert("UTC") for r in readings],
        "effekt_kw": [r.power_kw for r in readings],
        "spaending_v": [r.voltage_v for r in readings],
        "heartbeat": [int(r.heartbeat_ok) for r in readings],
        "fejlkode": [1 if (r.error_code or r.warning_code) else 0 for r in readings],
    }).drop_duplicates("tidspunkt").set_index("tidspunkt")
    end = rows.index.max().floor(STEP)
    grid = pd.date_range(end=end, periods=2 * STEPS_24H + 1, freq=STEP)
    return rows.reindex(grid)


def compute_features(g: pd.DataFrame) -> dict[str, float]:
    """Samme beregning som i træningsscriptet, men kun for det seneste tidspunkt."""
    f = pd.DataFrame(index=g.index)
    for col in ["effekt_kw", "spaending_v", "heartbeat"]:
        roll = g[col].rolling(WINDOW)
        for stat in ["mean", "std", "min", "max"]:
            f[f"{col}_{stat}_24h"] = getattr(roll, stat)()
        f[f"{col}_last"] = g[col]
    f["effekt_kw_change_24h"] = g["effekt_kw"] - g["effekt_kw"].shift(STEPS_24H)
    silent = (g["heartbeat"].fillna(0) == 0).astype(int)
    f["heartbeat_missing_24h"] = silent.rolling(WINDOW).sum()
    code = (g["fejlkode"].fillna(0) != 0).astype(int)
    f["fault_code_count_24h"] = code.rolling(WINDOW).sum()
    return f.iloc[-1].to_dict()
