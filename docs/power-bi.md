# Power BI-dashboard: opsætning

Dashboardet er en **uafhængig analytics-løsning**: Power BI læser direkte fra databasen (via views i schemaet `analytics`) og fra en CSV-fil, og går ikke gennem API'et.

## 1. Klargør databasen (én gang)

Docker skal køre (`docker compose up -d`). Porten 5433 er nu åben på din computer.

```powershell
# Sørg for at PowerShell sender tekst som UTF-8 til Docker (æ, ø og å)
$OutputEncoding = [System.Text.Encoding]::UTF8

# Opret views og tabellen til facit (kan køres flere gange)
Get-Content -Encoding UTF8 infra\db\analytics.sql | docker compose exec -T db psql -U voltedge -d voltedge

# Indlæs facit over fejl fra CSV (to kommandoer, fordi \copy skal stå alene)
docker compose exec db psql -U voltedge -d voltedge -c "TRUNCATE analytics.fault_log;"
Get-Content -Encoding UTF8 data\ladestander_fejl.csv | docker compose exec -T db psql -U voltedge -d voltedge -c "\copy analytics.fault_log FROM STDIN WITH (FORMAT csv, HEADER true)"
```

Du skulle gerne se `CREATE VIEW` flere gange og til sidst `COPY 159`.

Send data ind, så der er noget at vise (mange standere giver et bedre dashboard):

```powershell
python scripts/simulate_stream.py --api-key <din nøgle> --count 8 --no-warning-count 2 --healthy 4
```

Tjek: `docker compose exec db psql -U voltedge -d voltedge -c "SELECT * FROM analytics.v_charger_summary;"`

## 2. Forbind Power BI Desktop

1. **Hent data → PostgreSQL-database**. (Hvis Power BI beder om en Npgsql-driver, så installér den via linket i dialogen.)
2. Server: `localhost:5433`, Database: `voltedge`, tilstand: **Import**.
3. Log ind under **Database**: bruger `voltedge`, password fra din `.env` (`POSTGRES_PASSWORD`).
4. Vælg views i schemaet `analytics`: `v_charger_summary`, `v_risk_timeline`, `v_alarms`, `v_data_quality_daily`, `v_prediction_vs_fault`.

## 3. Sider i dashboardet

| Side | Visuals | Beslutning den understøtter |
|---|---|---|
| **Flådeoverblik** | Kort: antal standere, standere med høj risiko, åbne alarmer. Tabel af `v_charger_summary` sorteret efter `risk_score` (betinget farve efter `is_high_risk`). Søjlediagram: risiko pr. stander | Hvilke standere skal have servicebesøg først? |
| **Alarmer** | Søjler: alarmer pr. dag (`opened_at`) fordelt på `alarm_type`. Cirkel/søjle: åbne mod lukkede. Tabel over åbne alarmer | Hvor mange alarmer skal driftsteamet håndtere, og hvad er forudsigelser mod fejlkoder? |
| **Model og datakvalitet** | Søjler: `lead_hours` pr. fejl (`v_prediction_vs_fault`). Kort: andel fejl, der blev varslet. Linje: `heartbeat_missing` og `warning_codes` pr. dag (`v_data_quality_daily`) | Kan vi stole på modellen, og hvor er dataene dårlige? |

Brug `charger_id` som fælles slicer. Tilføj gerne en slicer på `fejltype` (fra `v_prediction_vs_fault`).

## 4. Nyttige målinger (DAX)

```
Antal standere = DISTINCTCOUNT(v_charger_summary[charger_id])
Standere med høj risiko = CALCULATE(COUNTROWS(v_charger_summary), v_charger_summary[is_high_risk] = TRUE())
Åbne alarme = CALCULATE(COUNTROWS(v_alarms), v_alarms[is_open] = TRUE())
Andel varslede fejl = DIVIDE(CALCULATE(COUNTROWS(v_prediction_vs_fault), v_prediction_vs_fault[was_predicted] = TRUE()), COUNTROWS(v_prediction_vs_fault))
Gns. timer varslet før fejl = AVERAGE(v_prediction_vs_fault[lead_hours])
Heartbeat mangler % = DIVIDE(SUM(v_data_quality_daily[heartbeat_missing]), SUM(v_data_quality_daily[readings]))
```

## 5. Husk i rapporten (afsnit 6.4)

- Brugere: driftschef og servicekoordinator. Beslutning: prioritering af servicebesøg.
- Datakilder uden for den operationelle løsning: facit over fejl (`analytics.fault_log`, indlæst fra CSV). Vejr og energipriser indgår ikke, fordi generatoren ikke laver dem.
- Gem `.pbix`-filen i repoet (fx `bi/`), eller skriv hvor den ligger, og tag skærmbilleder af de tre sider.
- Dashboardet bruger databasebrugeren `voltedge`. I drift skulle der være en skrivebeskyttet bruger til BI.
