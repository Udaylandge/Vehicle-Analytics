-- 001_init.sql: core tables for tracked vehicles, crossing events, and daily counts.
-- Timestamps use TIMESTAMPTZ so Postgres normalizes and compares all instants in UTC.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version VARCHAR(255) PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS vehicles (
    id BIGSERIAL PRIMARY KEY,
    camera_id VARCHAR(64) NOT NULL,
    track_id BIGINT NOT NULL,
    vehicle_type VARCHAR(32) NOT NULL,
    color VARCHAR(32) NOT NULL DEFAULT 'other',
    first_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_vehicle_track UNIQUE (camera_id, track_id)
);

CREATE TABLE IF NOT EXISTS vehicle_events (
    id BIGSERIAL PRIMARY KEY,
    camera_id VARCHAR(64) NOT NULL,
    track_id BIGINT NOT NULL,
    vehicle_type VARCHAR(32) NOT NULL,
    color VARCHAR(32) NOT NULL DEFAULT 'other',
    event_type VARCHAR(32) NOT NULL DEFAULT 'line_cross',
    direction VARCHAR(16) NOT NULL CHECK (direction IN ('in', 'out', 'unknown')),
    confidence DOUBLE PRECISION CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
    event_time TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- Database-level dedupe guarantee complementing in-memory tracker dedupe
    CONSTRAINT uq_event_once UNIQUE (camera_id, track_id, event_type)
);

CREATE TABLE IF NOT EXISTS vehicle_counts (
    id BIGSERIAL PRIMARY KEY,
    count_date DATE NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC')::DATE,
    camera_id VARCHAR(64) NOT NULL,
    vehicle_type VARCHAR(32) NOT NULL,
    total_count INT NOT NULL DEFAULT 0,
    CONSTRAINT uq_daily_count UNIQUE (count_date, camera_id, vehicle_type)
);

INSERT INTO schema_migrations (version)
VALUES ('001_init.sql')
ON CONFLICT (version) DO NOTHING;
