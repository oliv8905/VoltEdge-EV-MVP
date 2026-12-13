# VoltEdge EV MVP

MVP til eksamensopgave 6.2 (Design og implementering af digitale løsninger). Case: **VoltEdge Mobility A/S**.

> \*\*Status:\*\* skabelon. Udfyld og ret, efterhånden som koden bygges. Skriv kun "implementeret" om det, der findes i repoet.

## Gruppe

\-Abdullah Tanveer

\-Ali Baker

\-August Fischer

\-Mads Juul

\-Oliver Dall Hansen

## Problemfelt

Uklar sessiondefinition og ustabil telemetri (case A4.1 + A4.2). Se rapportens afsnit 1.

## Hvad er implementeret / design

|Del|Status|
|-|-|
|Charging Session (aggregat + invarianter + unit tests)|Skabelon findes, skal udvides|
|Charger Monitoring (aggregat, alarm)|\[ikke startet]|
|PostgreSQL-persistering (repositories)|\[ikke startet]|
|ML: fejlforudsigelse som domain service|\[ikke startet]|
|Power BI-dashboard|\[ikke startet]|
|Billing \& Settlement|Kun design (rapport)|

## Kør lokalt

```bash
cp .env.example .env      # ret password
docker compose up --build
curl localhost:8000/health
```

## Test

```bash
pip install -r requirements-dev.txt
pytest
```

## Domænemodel

```mermaid
classDiagram
  class ChargingSession { <<Aggregate Root>> +addMeterValue() +complete() }
  class MeterValue { <<Value Object>> }
  ChargingSession "1" \*-- "many" MeterValue
```

*(Udvid med Charger, Alarm, FailurePredictor. Se rapportens figur 9.)*

## Datamodel

Se rapportens figur 10. \[Indsæt Mermaid ER-diagram her, når tabellerne er implementeret.]

## Sikkerhed

Container kører som ikke-root, secrets i miljøvariabler (`.env` ignoreret), sikkerhedsscan i CI.
\[Tilføj, når implementeret: HTTPS via gateway, autentificering, rate limiting.]

## CI/CD

GitHub Actions: lint, test, sikkerhedsscan, docker build. \[Tilføj deploy til Azure.]

## Brug af AI i koden

\[Udfyld: hvilke værktøjer, hvad de blev brugt til, og hvordan resultatet er kontrolleret. Brug `Co-authored-by:` i commits.]

## Struktur

```
src/voltedge/
  session/domain/      # Charging Session: aggregater, value objects, domain services
  monitoring/domain/   # Charger Monitoring (ML som domain service)
  shared/
tests/unit/
docs/
.github/workflows/
```

## Model til fejlforudsigelse

Forudsiger, om en ladestander går i fejl inden for 24 timer.
CSV-filerne `ladestander_data.csv` og `ladestander_fejl.csv` skal ligge i `data/`.

```powershell
python -m pip install -r requirements-dev.txt
python scripts/train_failure_model.py
```

Resultaterne skrives til `results/`. Begrundelsen for modelvalget står i
`results/afsnit_6_modelresultater.md`.
Gruppens beslutning om ML-modellen er dokumenteret i [issue #1](../../issues/1).
