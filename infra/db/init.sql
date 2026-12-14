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
