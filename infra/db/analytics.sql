-- Analytics-lag til BI (Power BI). Læser KUN fra de operationelle tabeller via views.
-- Kan køres igen uden problemer (IF NOT EXISTS / CREATE OR REPLACE).

CREATE SCHEMA IF NOT EXISTS analytics;

-- Facit over fejl (fra scripts/generer_ladestander_data.py). Indlæses fra CSV, se docs/power-bi.md.
-- Det er en datakilde uden for den operationelle løsning (svarer til driftsdata, case A7.4).
CREATE TABLE IF NOT EXISTS analytics.fault_log (
    stander_id TEXT NOT NULL,
    standertype TEXT,
    fejltype TEXT,
    med_varsel INTEGER,
    varsel_start TIMESTAMPTZ,
    fejl_start TIMESTAMPTZ NOT NULL,
    fejl_slut TIMESTAMPTZ,
    varselskode TEXT,
    fejlkode TEXT,
    beskrivelse TEXT
);

-- Alle risikovurderinger over tid
CREATE OR REPLACE VIEW analytics.v_risk_timeline AS
SELECT charger_id, assessed_at, risk_score, threshold,
       risk_score >= threshold AS is_high_risk
FROM failure_risk_assessments;

-- Alarmer med type og om de stadig er åbne
CREATE OR REPLACE VIEW analytics.v_alarms AS
SELECT id AS alarm_id, charger_id, reason,
       CASE WHEN reason = 'PredictedFailure' THEN 'Forudsigelse' ELSE 'Fejlkode' END AS alarm_type,
       opened_at, closed_at,
       closed_at IS NULL AS is_open
FROM alarms;

-- Datakvalitet og aktivitet pr. stander og dag
CREATE OR REPLACE VIEW analytics.v_data_quality_daily AS
SELECT charger_id,
       date_trunc('day', at) AS reading_day,
       count(*) AS readings,
       count(*) FILTER (WHERE NOT heartbeat_ok) AS heartbeat_missing,
       count(*) FILTER (WHERE error_code IS NOT NULL) AS error_codes,
       count(*) FILTER (WHERE warning_code IS NOT NULL) AS warning_codes
FROM telemetry_readings
GROUP BY charger_id, date_trunc('day', at);

-- Én række pr. stander: aktivitet, alarmer og seneste risiko
CREATE OR REPLACE VIEW analytics.v_charger_summary AS
WITH readings AS (
    SELECT charger_id,
           count(*) AS readings,
           min(at) AS first_reading_at,
           max(at) AS last_reading_at,
           count(*) FILTER (WHERE NOT heartbeat_ok) AS heartbeat_missing,
           count(*) FILTER (WHERE warning_code IS NOT NULL) AS warning_codes,
           count(*) FILTER (WHERE error_code IS NOT NULL) AS error_codes
    FROM telemetry_readings
    GROUP BY charger_id
),
latest_risk AS (
    SELECT DISTINCT ON (charger_id) charger_id, assessed_at, risk_score, threshold
    FROM failure_risk_assessments
    ORDER BY charger_id, assessed_at DESC
),
alarm_stats AS (
    SELECT charger_id,
           count(*) AS alarms_total,
           count(*) FILTER (WHERE closed_at IS NULL) AS alarms_open
    FROM alarms
    GROUP BY charger_id
)
SELECT r.charger_id, r.readings, r.first_reading_at, r.last_reading_at,
       r.heartbeat_missing, r.warning_codes, r.error_codes,
       COALESCE(a.alarms_total, 0) AS alarms_total,
       COALESCE(a.alarms_open, 0) AS alarms_open,
       l.assessed_at AS risk_assessed_at,
       l.risk_score,
       l.threshold,
       COALESCE(l.risk_score >= l.threshold, FALSE) AS is_high_risk
FROM readings r
LEFT JOIN latest_risk l ON l.charger_id = r.charger_id
LEFT JOIN alarm_stats a ON a.charger_id = r.charger_id;

-- Hvor mange timer før en fejl varslede modellen?
-- "Varslet" = første gang risikoscoren lå over tærsklen inden for 7 dage før fejlen. Vi bruger
-- risikoscoren og ikke alarmerne, fordi en åben alarm på en fejlkode forhindrer en ny alarm
-- (reglen "højst én åben alarm"), og så ville en korrekt forudsigelse ikke tælle med.
-- Kun fejl, hvor standeren har sendt data i døgnene før (så fejl uden for den simulerede periode
-- ikke tæller som overset).
CREATE OR REPLACE VIEW analytics.v_prediction_vs_fault AS
SELECT f.stander_id AS charger_id,
       f.standertype,
       f.fejltype,
       f.med_varsel = 1 AS had_warning_period,
       f.fejl_start,
       p.assessed_at AS predicted_at,
       p.assessed_at IS NOT NULL AS was_predicted,
       EXTRACT(EPOCH FROM (f.fejl_start - p.assessed_at)) / 3600.0 AS lead_hours
FROM analytics.fault_log f
LEFT JOIN LATERAL (
    SELECT r.assessed_at
    FROM failure_risk_assessments r
    WHERE r.charger_id = f.stander_id
      AND r.risk_score >= r.threshold
      AND r.assessed_at < f.fejl_start
      AND r.assessed_at >= f.fejl_start - INTERVAL '7 days'
    ORDER BY r.assessed_at
    LIMIT 1
) p ON TRUE
WHERE (
    SELECT count(*)
    FROM telemetry_readings t
    WHERE t.charger_id = f.stander_id
      AND t.at >= f.fejl_start - INTERVAL '48 hours'
      AND t.at < f.fejl_start
) >= 96;
