CREATE TABLE IF NOT EXISTS chargers (
    id UUID PRIMARY KEY,
    vendor TEXT NOT NULL,
    firmware_version TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS connectors (
    id UUID PRIMARY KEY,
    charger_id UUID NOT NULL REFERENCES chargers(id)
);

CREATE TABLE IF NOT EXISTS sessions (
    id UUID PRIMARY KEY,
    connector_id UUID NOT NULL REFERENCES connectors(id),
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'COMPLETED')),
    energy_kwh NUMERIC NOT NULL DEFAULT 0 CHECK (energy_kwh >= 0)
);

CREATE TABLE IF NOT EXISTS meter_values (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    at TIMESTAMPTZ NOT NULL,
    kwh NUMERIC NOT NULL CHECK (kwh >= 0),
    sequence_no INTEGER NOT NULL,
    UNIQUE (session_id, sequence_no)
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_active_session_connector
ON sessions (connector_id)
WHERE status = 'ACTIVE';

-- ---------------------------------------------------------------------------
-- Charger Monitoring: målinger, alarmer og risikovurderinger
-- charger_id er den tekst, standeren selv sender (fx CP001). Der er bevidst ingen
-- fremmednøgle til chargers (som bruger UUID), jf. rapportens afsnit 4.4.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS telemetry_readings (
    id BIGSERIAL PRIMARY KEY,
    charger_id TEXT NOT NULL,
    at TIMESTAMPTZ NOT NULL,
    power_kw NUMERIC NOT NULL CHECK (power_kw >= 0),
    voltage_v NUMERIC NOT NULL CHECK (voltage_v >= 0),
    current_a NUMERIC CHECK (current_a >= 0),
    error_code TEXT,
    warning_code TEXT,
    heartbeat_ok BOOLEAN NOT NULL,
    -- Samme måling to gange (samme stander og tidspunkt) gemmes kun én gang
    UNIQUE (charger_id, at)
);

CREATE TABLE IF NOT EXISTS alarms (
    id UUID PRIMARY KEY,
    charger_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    opened_at TIMESTAMPTZ NOT NULL,
    closed_at TIMESTAMPTZ
);

-- Sidste forsvarslinje for reglen "højst én åben alarm pr. stander"
CREATE UNIQUE INDEX IF NOT EXISTS ux_open_alarm_per_charger
ON alarms (charger_id)
WHERE closed_at IS NULL;

CREATE TABLE IF NOT EXISTS failure_risk_assessments (
    id BIGSERIAL PRIMARY KEY,
    charger_id TEXT NOT NULL,
    assessed_at TIMESTAMPTZ NOT NULL,
    risk_score NUMERIC NOT NULL CHECK (risk_score >= 0 AND risk_score <= 1),
    threshold NUMERIC NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_risk_charger_time
ON failure_risk_assessments (charger_id, assessed_at);
