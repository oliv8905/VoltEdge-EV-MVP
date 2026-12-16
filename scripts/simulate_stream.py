"""Simulerer ladestandere, der sender målinger til API'et (POST /telemetry).

Bruger det genererede datasæt (data/ladestander_data.csv) og facitfilen (data/ladestander_fejl.csv).
For hver valgt stander sendes målingerne fra nogle dage før en fejl og lidt efter. Scriptet
viser, om modellen varslede fejlen, og hvor mange timer før den startede.

Kør (Docker skal køre, og API_KEY skal være den samme som i .env):
    python scripts/simulate_stream.py --api-key <din nøgle>                  (én stander)
    python scripts/simulate_stream.py --api-key <nøgle> --count 8 --no-warning-count 2 --healthy 4
    python scripts/simulate_stream.py --api-key <nøgle> --charger CP128      (en bestemt stander)
"""
import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from voltedge.monitoring.acl import split_code  # noqa: E402


@dataclass
class Job:
    charger: str
    start: datetime
    end: datetime
    fault: dict | None  # None = stander uden fejl i perioden


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def read_faults(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return sorted(csv.DictReader(f), key=lambda x: x["fejl_start"])


def fault_job(fault: dict, args: argparse.Namespace) -> Job:
    fault_start = parse_time(fault["fejl_start"])
    return Job(fault["stander_id"], fault_start - timedelta(days=args.days_before),
               fault_start + timedelta(hours=args.hours_after), fault)


def plan_jobs(faults: list[dict], args: argparse.Namespace) -> list[Job]:
    if args.charger:
        own = [x for x in faults if x["stander_id"] == args.charger]
        if not own:
            sys.exit(f"Fandt ingen fejl for {args.charger} i facitfilen.")
        return [fault_job(own[0], args)]

    jobs: list[Job] = []
    used: set[str] = set()

    def take(candidates: list[dict], n: int) -> None:
        for fault in candidates:
            if n <= 0:
                break
            if fault["stander_id"] not in used:
                used.add(fault["stander_id"])
                jobs.append(fault_job(fault, args))
                n -= 1

    take([x for x in faults if x["med_varsel"] == "1"], max(args.count, 1))
    take([x for x in faults if x["med_varsel"] == "0"], args.no_warning_count)

    if args.healthy:
        faulty = {x["stander_id"] for x in faults}
        start = parse_time(args.healthy_start)
        with open(args.data, encoding="utf-8") as f:
            ids = sorted({row["stander_id"] for row in csv.DictReader(f)})
        for charger in [i for i in ids if i not in faulty][: args.healthy]:
            jobs.append(Job(charger, start, start + timedelta(days=args.days_before), None))
    return jobs


def collect_rows(data_path: Path, jobs: list[Job]) -> dict[str, list[dict]]:
    """Én gennemlæsning af datafilen for alle valgte standere."""
    windows = {job.charger: (job.start, job.end) for job in jobs}
    rows: dict[str, list[dict]] = {job.charger: [] for job in jobs}
    with open(data_path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            window = windows.get(row["stander_id"])
            if window and window[0] <= parse_time(row["tidspunkt"]) <= window[1]:
                rows[row["stander_id"]].append(row)
    for charger_rows in rows.values():
        charger_rows.sort(key=lambda r: r["tidspunkt"])  # API'et forventer stigende tid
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


def run_job(job: Job, rows: list[dict], args: argparse.Namespace) -> dict:
    if args.limit:
        rows = rows[: args.limit]
    kind = "uden fejl" if job.fault is None else (
        f"{job.fault['fejltype']} starter {job.fault['fejl_start']} "
        f"(varsel: {'ja' if job.fault['med_varsel'] == '1' else 'nej'})")
    print(f"\n=== {job.charger}: {kind} - sender {len(rows)} målinger")

    sent = duplicates = rejected = skipped = 0
    first_prediction = None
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
        if answer.get("alarm_opened"):
            print(f"  {row['tidspunkt']}  ALARM: {answer['alarm_reason']}"
                  f"  (risiko: {answer.get('failure_risk')})")
            if answer["alarm_reason"] == "PredictedFailure" and first_prediction is None:
                first_prediction = parse_time(row["tidspunkt"])
        if args.delay:
            time.sleep(args.delay)

    print(f"  sendt {sent}, dubletter {duplicates}, afvist (422) {rejected}, "
          f"sprunget over (manglende værdier) {skipped}")
    lead = None
    if job.fault is not None and first_prediction is not None:
        lead = (parse_time(job.fault["fejl_start"]) - first_prediction) / timedelta(hours=1)
        print(f"  Modellen varslede fejlen {lead:.1f} timer før den startede.")
    elif job.fault is not None:
        print("  Modellen åbnede ikke en forudsigelsesalarm.")
    elif first_prediction is not None:
        print("  Falsk alarm: modellen varslede, selvom standeren ikke har en fejl.")
    return {"fault": job.fault, "predicted": first_prediction is not None, "lead": lead}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--api-key", default=os.getenv("API_KEY", ""))
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "ladestander_data.csv")
    parser.add_argument("--faults", type=Path, default=ROOT / "data" / "ladestander_fejl.csv")
    parser.add_argument("--charger", help="stander-id, fx CP128")
    parser.add_argument("--count", type=int, default=1, help="antal standere med fejl og varsel")
    parser.add_argument("--no-warning-count", type=int, default=0,
                        help="antal standere med fejl uden varsel (modellen kan ikke se dem)")
    parser.add_argument("--healthy", type=int, default=0, help="antal standere uden fejl")
    parser.add_argument("--healthy-start", default="2026-01-20T00:00:00Z")
    parser.add_argument("--days-before", type=float, default=5.0)
    parser.add_argument("--hours-after", type=float, default=2.0)
    parser.add_argument("--limit", type=int, default=0, help="højst så mange målinger pr. stander")
    parser.add_argument("--delay", type=float, default=0.0, help="sekunder mellem målinger")
    args = parser.parse_args()
    if not args.api_key:
        sys.exit("Angiv API-nøglen med --api-key eller miljøvariablen API_KEY")

    jobs = plan_jobs(read_faults(args.faults), args)
    rows = collect_rows(args.data, jobs)
    results = [run_job(job, rows[job.charger], args) for job in jobs]

    with_warning = [r for r in results if r["fault"] and r["fault"]["med_varsel"] == "1"]
    without_warning = [r for r in results if r["fault"] and r["fault"]["med_varsel"] == "0"]
    healthy = [r for r in results if r["fault"] is None]
    print("\n=== Samlet")
    if with_warning:
        found = [r for r in with_warning if r["predicted"]]
        leads = [r["lead"] for r in found]
        average = f", i gennemsnit {sum(leads) / len(leads):.1f} timer før fejlen" if leads else ""
        print(f"Fejl med varsel: {len(found)} af {len(with_warning)} varslet af modellen{average}")
    if without_warning:
        found = sum(r["predicted"] for r in without_warning)
        print(f"Fejl uden varsel: {found} af {len(without_warning)} varslet (forventet få)")
    if healthy:
        false_alarms = sum(r["predicted"] for r in healthy)
        print(f"Standere uden fejl: {false_alarms} af {len(healthy)} fik en falsk alarm")


if __name__ == "__main__":
    main()
