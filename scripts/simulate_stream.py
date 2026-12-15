"""Simulerer en ladestander, der sender målinger til API'et (POST /telemetry).

Bruger det genererede datasæt (data/ladestander_data.csv) og facitfilen (data/ladestander_fejl.csv).
Som standard vælges den første fejl med varselsperiode, og vi sender standerens målinger fra
nogle dage før fejlen og frem til lidt efter. Scriptet viser, om modellen varslede fejlen,
og hvor mange timer før den startede.

Kør (Docker skal køre, og API_KEY skal være den samme som i .env):
    python scripts/simulate_stream.py --api-key <din nøgle>
    python scripts/simulate_stream.py --charger CP128 --days-before 6 --limit 800
"""
import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from voltedge.monitoring.acl import split_code


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text)


def pick_fault(faults_path: Path, charger: str | None) -> dict:
    with open(faults_path, encoding="utf-8") as f:
        faults = list(csv.DictReader(f))
    candidates = [x for x in faults if x["med_varsel"] == "1"]
    if charger:
        candidates = [x for x in faults if x["stander_id"] == charger]
    if not candidates:
        sys.exit("Fandt ingen fejl at simulere. Tjek --charger og facitfilen.")
    return min(candidates, key=lambda x: x["fejl_start"])


def rows_for(data_path: Path, charger: str, start: datetime, end: datetime) -> list[dict]:
    rows = []
    with open(data_path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["stander_id"] == charger and start <= parse_time(row["tidspunkt"]) <= end:
                rows.append(row)
    rows.sort(key=lambda r: r["tidspunkt"])  # API'et forventer stigende tid
    return rows


def to_body(row: dict) -> dict | None:
    """CSV-række til API-krop. None hvis effekt eller spænding mangler (kan ikke sendes)."""
    if not row["effekt_kw"].strip() or not row["spaending_v"].strip():
        return None
    error_code, warning_code = split_code(int(row["fejlkode"] or 0))
    return {
        "charger_id": row["stander_id"],
        "timestamp": row["tidspunkt"],
        "power_kw": float(row["effekt_kw"]),
        "voltage_v": float(row["spaending_v"]),
        "error_code": error_code,
        "warning_code": warning_code,
        "heartbeat_ok": row["heartbeat"].strip() == "1",
    }


def post(url: str, api_key: str, body: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "X-API-Key": api_key},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as err:
        return err.code, {}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--api-key", default=os.getenv("API_KEY", ""))
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "ladestander_data.csv")
    parser.add_argument("--faults", type=Path, default=ROOT / "data" / "ladestander_fejl.csv")
    parser.add_argument("--charger", help="stander-id, fx CP128 (standard: første fejl med varsel)")
    parser.add_argument("--days-before", type=float, default=5.0)
    parser.add_argument("--hours-after", type=float, default=2.0)
    parser.add_argument("--limit", type=int, default=0, help="højst så mange målinger (0 = alle)")
    args = parser.parse_args()
    if not args.api_key:
        sys.exit("Angiv API-nøglen med --api-key eller miljøvariablen API_KEY")

    fault = pick_fault(args.faults, args.charger)
    charger = fault["stander_id"]
    fault_start = parse_time(fault["fejl_start"])
    start = fault_start - timedelta(days=args.days_before)
    end = fault_start + timedelta(hours=args.hours_after)
    rows = rows_for(args.data, charger, start, end)
    if args.limit:
        rows = rows[: args.limit]
    print(f"Stander {charger}: {fault['fejltype']} starter {fault['fejl_start']} "
          f"(varsel: {'ja' if fault['med_varsel'] == '1' else 'nej'})")
    print(f"Sender {len(rows)} målinger fra {rows[0]['tidspunkt']} til {rows[-1]['tidspunkt']}\n")

    sent = duplicates = rejected = skipped = 0
    first_prediction = first_fault_alarm = None
    last_risk = None
    for row in rows:
        body = to_body(row)
        if body is None:
            skipped += 1
            continue
        status, answer = post(f"{args.url}/telemetry", args.api_key, body)
        if status == 401:
            sys.exit("API-nøglen blev afvist (401). Tjek --api-key og .env.")
        if status == 422:
            rejected += 1
            continue
        if status != 200:
            sys.exit(f"Uventet svar fra API'et: {status}")
        sent += 1
        duplicates += answer.get("duplicate", False)
        if answer.get("failure_risk") is not None:
            last_risk = answer["failure_risk"]
        if answer.get("alarm_opened"):
            print(f"  {row['tidspunkt']}  ALARM: {answer['alarm_reason']}"
                  f"  (risiko: {answer.get('failure_risk')})")
            if answer["alarm_reason"] == "PredictedFailure" and first_prediction is None:
                first_prediction = parse_time(row["tidspunkt"])
            elif answer["alarm_reason"] != "PredictedFailure" and first_fault_alarm is None:
                first_fault_alarm = parse_time(row["tidspunkt"])

    print(f"\nSendt: {sent}  dubletter ignoreret: {duplicates}  "
          f"afvist (422): {rejected}  sprunget over (manglende værdier): {skipped}")
    if last_risk is not None:
        print(f"Seneste risikoscore: {last_risk:.2f}")
    if first_prediction:
        hours = (fault_start - first_prediction) / timedelta(hours=1)
        print(f"Modellen varslede fejlen {hours:.1f} timer før den startede "
              f"({first_prediction.isoformat()}).")
    else:
        print("Modellen åbnede ikke en forudsigelsesalarm for denne stander.")
    if first_fault_alarm:
        print(f"Alarm på fejlkode: {first_fault_alarm.isoformat()}")


if __name__ == "__main__":
    main()
