"""
Genererer syntetiske måledata for ladestandere.

  * 150 standere, 60 dage, én måling hvert 15. minut (864.000 målinger)
  * Kolonner: tidspunkt, stander_id, effekt_kw, spaending_v, fejlkode, heartbeat
  * Fejl med og uden varselsperiode: før en "varslet" fejl kommer der
    gradvist flere varselskoder (og fx faldende effekt eller ustabil spænding)
  * Lidt dårlige data: dubletter, manglende målinger, tomme felter, få outliers
  * Fast seed -> præcis samme data hver gang og på alle maskiner

Kun Pythons standardbibliotek bruges, så der skal ikke installeres noget.

Kørsel:
    python generer_ladestander_data.py
    python generer_ladestander_data.py --seed 42 --output ladestander_data.csv

Ud over datafilen skrives en "facitliste" over de indlagte fejl
(ladestander_fejl.csv), så man kan teste, om en model finder dem.
"""

import argparse
import csv
import random
from datetime import UTC, datetime, timedelta

# --------------------------------------------------------------------------
# Indstillinger
# --------------------------------------------------------------------------
SEED = 42
ANTAL_STANDERE = 150
ANTAL_DAGE = 60
INTERVAL_MIN = 15
START = datetime(2026, 1, 1, tzinfo=UTC)
LOKAL_UTC_OFFSET = 1  # Dansk vintertid (bruges til døgnprofilen)

PR_DOEGN = 24 * 60 // INTERVAL_MIN  # 96 målinger pr. døgn
N = ANTAL_DAGE * PR_DOEGN  # målinger pr. stander

# Andel/antal dårlige data
ANDEL_TILFAELDIGT_MANGLENDE = 0.007  # enkelte målinger der mangler
ANTAL_HULLER = 12  # sammenhængende huller (logger nede)
HUL_LAENGDE = (4, 48)  # 1-12 timer
ANDEL_TOM_EFFEKT = 0.0025
ANDEL_TOM_SPAENDING = 0.0025
ANTAL_OUTLIERS = 30
ANDEL_DUBLETTER = 0.004  # helt identiske rækker
ANDEL_MODSTRIDENDE_DUBLETTER = 0.001  # samme tidspunkt/stander, andre værdier

# Fejlkoder
FEJLKODER = {
    0: "OK",
    101: "Kommunikationstimeout",
    102: "Session afbrudt (bruger/RFID)",
    201: "Høj temperatur (varsel)",
    202: "Overophedning - nedlukning",
    301: "Lækstrøm målt (varsel)",
    302: "Isolationsfejl - nedlukning",
    401: "Kontaktor reagerer langsomt (varsel)",
    402: "Kontaktorfejl - nedlukning",
    501: "Netspænding uden for tolerance (varsel)",
    502: "Strømforsyningsfejl - stander offline",
}

FEJLTYPER = {
    "overophedning": {"varsel": 201, "fejl": 202, "offline": False},
    "isolationsfejl": {"varsel": 301, "fejl": 302, "offline": False},
    "kontaktorfejl": {"varsel": 401, "fejl": 402, "offline": False},
    "stroemforsyning": {"varsel": 501, "fejl": 502, "offline": True},
}

# Standertyper: navn -> (maks effekt kW, sessionslængde i intervaller,
#                        basis-sandsynlighed for sessionsstart pr. interval)
STANDERTYPER = {
    "AC22": (22.0, (4, 28), 0.045),
    "DC50": (50.0, (1, 4), 0.10),
    "DC150": (150.0, (1, 3), 0.12),
}
TYPEFORDELING = ["AC22"] * 90 + ["DC50"] * 45 + ["DC150"] * 15

# Relativ sandsynlighed for at en session starter, pr. lokal time
DOEGNPROFIL = [
    0.15,
    0.10,
    0.08,
    0.08,
    0.10,
    0.20,
    0.45,
    0.80,
    0.90,
    0.70,
    0.60,
    0.60,
    0.65,
    0.60,
    0.60,
    0.70,
    0.90,
    1.00,
    1.00,
    0.90,
    0.70,
    0.50,
    0.35,
    0.25,
]


# --------------------------------------------------------------------------
# Hjælpefunktioner
# --------------------------------------------------------------------------
def tidspunkt(i):
    return START + timedelta(minutes=INTERVAL_MIN * i)


def tid_str(i):
    return tidspunkt(i).strftime("%Y-%m-%dT%H:%M:%SZ")


def opret_standere(rng):
    typer = TYPEFORDELING[:]
    rng.shuffle(typer)
    standere = []
    for n in range(ANTAL_STANDERE):
        standere.append(
            {
                "id": f"CP{n + 1:03d}",
                "type": typer[n],
                "popularitet": rng.uniform(0.5, 1.5),
                "spaending_offset": rng.gauss(0, 2.0),  # lokale netforhold
            }
        )
    return standere


def planlaeg_fejl(rng, standere):
    """Lægger 0-2 fejl ind pr. stander, nogle med varselsperiode."""
    haendelser = []
    for s in standere:
        antal = rng.choices([0, 1, 2], weights=[0.25, 0.45, 0.30])[0]
        egne = []
        for _ in range(antal):
            for _forsoeg in range(50):
                fejltype = rng.choice(sorted(FEJLTYPER))
                med_varsel = rng.random() < 0.7
                varsel_laengde = (
                    rng.randint(1 * PR_DOEGN, 5 * PR_DOEGN) if med_varsel else 0
                )
                nede_laengde = rng.randint(24, 3 * PR_DOEGN)  # 6 timer - 3 døgn
                fejl_start = rng.randint(6 * PR_DOEGN, N - PR_DOEGN)
                varsel_start = fejl_start - varsel_laengde
                fejl_slut = min(N, fejl_start + nede_laengde)
                # Ingen overlap med andre fejl på samme stander (+ 2 døgns luft)
                luft = 2 * PR_DOEGN
                if all(
                    varsel_start >= h["fejl_slut"] + luft
                    or fejl_slut + luft <= h["varsel_start"]
                    for h in egne
                ):
                    h = {
                        "stander_id": s["id"],
                        "fejltype": fejltype,
                        "med_varsel": med_varsel,
                        "varsel_start": varsel_start,
                        "fejl_start": fejl_start,
                        "fejl_slut": fejl_slut,
                        "varselskode": FEJLTYPER[fejltype]["varsel"],
                        "fejlkode": FEJLTYPER[fejltype]["fejl"],
                    }
                    egne.append(h)
                    break
        haendelser.extend(sorted(egne, key=lambda h: h["fejl_start"]))
    return haendelser


def find_tilstand(i, egne_haendelser):
    """Returnerer ('normal'|'varsel'|'nede', haendelse, fremdrift 0-1)."""
    for h in egne_haendelser:
        if h["fejl_start"] <= i < h["fejl_slut"]:
            return "nede", h, 1.0
        if h["varsel_start"] <= i < h["fejl_start"]:
            laengde = h["fejl_start"] - h["varsel_start"]
            return "varsel", h, (i - h["varsel_start"]) / laengde
    return "normal", None, 0.0


# --------------------------------------------------------------------------
# Generering af rene data
# --------------------------------------------------------------------------
def generer_stander(rng, s, egne_haendelser):
    maks_kw, (min_len, max_len), basis_start = STANDERTYPER[s["type"]]
    er_dc = s["type"].startswith("DC")
    raekker = []

    session_rest = 0  # intervaller tilbage i aktuel session
    session_len = 0
    session_maal = 0.0  # mål-effekt for session

    for i in range(N):
        t = tidspunkt(i)
        lokal_time = (t.hour + LOKAL_UTC_OFFSET) % 24
        weekend = (t + timedelta(hours=LOKAL_UTC_OFFSET)).weekday() >= 5
        tilstand, h, fremdrift = find_tilstand(i, egne_haendelser)

        # ---- Stander er nede ------------------------------------------------
        if tilstand == "nede":
            session_rest = 0
            info = FEJLTYPER[h["fejltype"]]
            if info["offline"] and i > h["fejl_start"]:
                # Offline: ingen heartbeat og ingen spændingsmåling
                raekker.append([i, s["id"], 0.0, None, h["fejlkode"], 0])
            else:
                spaending = 400 + s["spaending_offset"] + rng.gauss(0, 2.5)
                raekker.append([i, s["id"], 0.0, spaending, h["fejlkode"], 1])
            continue

        # ---- Sessioner (opladning) -------------------------------------------
        if session_rest == 0:
            p = basis_start * DOEGNPROFIL[lokal_time] * s["popularitet"]
            if weekend:
                p *= 0.85
            if rng.random() < p:
                session_len = rng.randint(min_len, max_len)
                session_rest = session_len
                if er_dc:
                    session_maal = maks_kw * rng.uniform(0.5, 0.95)
                else:
                    session_maal = min(
                        maks_kw, rng.choice([3.7, 7.4, 11.0, 11.0, 22.0])
                    )

        effekt = 0.0
        if session_rest > 0:
            nr = session_len - session_rest  # 0-baseret nr. i session
            if er_dc:
                # DC: effekten falder hen over sessionen (batteriet fyldes)
                effekt = (
                    session_maal
                    * (1 - 0.35 * nr / max(1, session_len))
                    * rng.uniform(0.95, 1.02)
                )
            else:
                effekt = session_maal * rng.uniform(0.94, 1.0)
            if session_rest == 1:
                effekt *= rng.uniform(0.2, 1.0)  # sidste interval er ofte delvist
            session_rest -= 1

        # ---- Spænding --------------------------------------------------------
        aftenspids = -4.0 if 16 <= lokal_time <= 20 else 0.0
        belastning = -3.0 * effekt / maks_kw
        stoej = 2.5
        drift = 0.0

        # ---- Fejlkoder og heartbeat (normal drift) ---------------------------
        fejlkode = 0
        heartbeat = 1
        r = rng.random()
        if r < 0.002:
            fejlkode = 101
            if rng.random() < 0.7:
                heartbeat = 0
        elif r < 0.005 and effekt > 0:
            fejlkode = 102
        elif r < 0.0055:
            # Enkeltstående "falsk alarm" - varselskode uden at fejl følger
            fejlkode = rng.choice([201, 301, 401, 501])
        if rng.random() < 0.004:
            heartbeat = 0

        # ---- Varselsperiode: flere og flere varselskoder ---------------------
        if tilstand == "varsel":
            if rng.random() < 0.03 + 0.55 * fremdrift**2:
                fejlkode = h["varselskode"]
            if h["fejltype"] == "overophedning" and effekt > 0:
                effekt *= 1 - 0.5 * fremdrift * rng.random()  # nedregulering
            elif h["fejltype"] == "stroemforsyning":
                stoej += 12 * fremdrift  # ustabil spænding
                drift = -15 * fremdrift
            elif h["fejltype"] == "kontaktorfejl" and session_rest > 0:
                if rng.random() < 0.3 * fremdrift:
                    session_rest = 0  # afbrudte sessioner
            elif h["fejltype"] == "isolationsfejl" and rng.random() < 0.05 * fremdrift:
                heartbeat = 0

        spaending = (
            400
            + s["spaending_offset"]
            + aftenspids
            + belastning
            + drift
            + rng.gauss(0, stoej)
        )
        raekker.append([i, s["id"], effekt, spaending, fejlkode, heartbeat])

    return raekker


# --------------------------------------------------------------------------
# Dårlige data
# --------------------------------------------------------------------------
def tilfoej_daarlige_data(rng, raekker, standere):
    stat = {}

    # 1) Sammenhængende huller (fx datalogger/netværk nede)
    fjern = set()
    for _ in range(ANTAL_HULLER):
        sid = rng.choice(standere)["id"]
        laengde = rng.randint(*HUL_LAENGDE)
        start = rng.randint(0, N - laengde)
        for i in range(start, start + laengde):
            fjern.add((i, sid))
    stat["huller"] = ANTAL_HULLER

    # 2) Enkelte tilfældigt manglende målinger
    for r in raekker:
        if rng.random() < ANDEL_TILFAELDIGT_MANGLENDE:
            fjern.add((r[0], r[1]))
    foer = len(raekker)
    raekker = [r for r in raekker if (r[0], r[1]) not in fjern]
    stat["manglende_maalinger"] = foer - len(raekker)

    # 3) Tomme felter
    tom_e = tom_s = 0
    for r in raekker:
        if rng.random() < ANDEL_TOM_EFFEKT:
            r[2] = None
            tom_e += 1
        if rng.random() < ANDEL_TOM_SPAENDING:
            r[3] = None
            tom_s += 1
    stat["tom_effekt"] = tom_e
    stat["tom_spaending"] = tom_s

    # 4) Få outliers (sensor-/registreringsfejl)
    for _ in range(ANTAL_OUTLIERS):
        r = rng.choice(raekker)
        slags = rng.choice(
            ["spaending_nul", "spaending_hoej", "effekt_negativ", "effekt_hoej"]
        )
        if slags == "spaending_nul":
            r[3] = 0.0
        elif slags == "spaending_hoej":
            r[3] = 9999.9
        elif slags == "effekt_negativ":
            r[2] = -rng.uniform(0.5, 5.0)
        else:
            r[2] = rng.uniform(500, 2000)
    stat["outliers"] = ANTAL_OUTLIERS

    # 5) Dubletter
    nye = []
    for r in raekker:
        x = rng.random()
        if x < ANDEL_DUBLETTER:
            nye.append(list(r))  # identisk
        elif x < ANDEL_DUBLETTER + ANDEL_MODSTRIDENDE_DUBLETTER:
            d = list(r)  # samme nøgle, andre værdier
            if d[2] is not None:
                d[2] = d[2] * rng.uniform(0.5, 1.5)
            if d[3] is not None:
                d[3] = d[3] + rng.gauss(0, 5)
            nye.append(d)
    stat["dubletter"] = len(nye)
    raekker.extend(nye)

    # Sortér efter tid og stander (dubletter havner ved siden af originalen)
    raekker.sort(key=lambda r: (r[0], r[1]))
    return raekker, stat


# --------------------------------------------------------------------------
# Skrivning
# --------------------------------------------------------------------------
def fmt(v, dec):
    return "" if v is None else f"{v:.{dec}f}"


def skriv_data(sti, raekker):
    with open(sti, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "tidspunkt",
                "stander_id",
                "effekt_kw",
                "spaending_v",
                "fejlkode",
                "heartbeat",
            ]
        )
        for i, sid, effekt, spaending, kode, hb in raekker:
            w.writerow([tid_str(i), sid, fmt(effekt, 2), fmt(spaending, 1), kode, hb])


def skriv_fejl(sti, haendelser, standere):
    typer = {s["id"]: s["type"] for s in standere}
    with open(sti, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "stander_id",
                "standertype",
                "fejltype",
                "med_varsel",
                "varsel_start",
                "fejl_start",
                "fejl_slut",
                "varselskode",
                "fejlkode",
                "beskrivelse",
            ]
        )
        for h in sorted(haendelser, key=lambda h: (h["fejl_start"], h["stander_id"])):
            w.writerow(
                [
                    h["stander_id"],
                    typer[h["stander_id"]],
                    h["fejltype"],
                    int(h["med_varsel"]),
                    tid_str(h["varsel_start"]) if h["med_varsel"] else "",
                    tid_str(h["fejl_start"]),
                    tid_str(h["fejl_slut"]),
                    h["varselskode"] if h["med_varsel"] else "",
                    h["fejlkode"],
                    FEJLKODER[h["fejlkode"]],
                ]
            )


# --------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Generér syntetiske ladestanderdata.")
    parser.add_argument(
        "--seed", type=int, default=SEED, help=f"Seed (standard: {SEED})"
    )
    parser.add_argument(
        "--output", default="ladestander_data.csv", help="Datafil (CSV)"
    )
    parser.add_argument(
        "--fejl-output",
        default="ladestander_fejl.csv",
        help="Facitliste over indlagte fejl (CSV)",
    )
    args = parser.parse_args()

    rng = random.Random(args.seed)
    standere = opret_standere(rng)
    haendelser = planlaeg_fejl(rng, standere)

    raekker = []
    for s in standere:
        egne = [h for h in haendelser if h["stander_id"] == s["id"]]
        raekker.extend(generer_stander(rng, s, egne))
    rene = len(raekker)

    raekker, stat = tilfoej_daarlige_data(rng, raekker, standere)

    skriv_data(args.output, raekker)
    skriv_fejl(args.fejl_output, haendelser, standere)

    med_varsel = sum(h["med_varsel"] for h in haendelser)
    print(f"Seed: {args.seed}")
    print(
        f"Standere: {ANTAL_STANDERE}, dage: {ANTAL_DAGE}, interval: {INTERVAL_MIN} min"
    )
    print(f"Forventede målinger: {rene:,}  ->  rækker i fil: {len(raekker):,}")
    print(
        f"Fejl indlagt: {len(haendelser)} ({med_varsel} med varsel, "
        f"{len(haendelser) - med_varsel} uden)"
    )
    print("Dårlige data: " + ", ".join(f"{k}={v}" for k, v in stat.items()))
    print(f"Skrevet: {args.output} og {args.fejl_output}")


if __name__ == "__main__":
    main()
