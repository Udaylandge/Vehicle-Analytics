-- 002_analytics_indexes.sql: upgrade any pre-existing legacy schema.sql tables
-- in-place, then create indexes for dashboard filters and time-series queries.

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'vehicles' AND column_name = 'vehicle_color'
    ) AND NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'vehicles' AND column_name = 'color'
    ) THEN
        ALTER TABLE vehicles RENAME COLUMN vehicle_color TO color;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'vehicle_events' AND column_name = 'vehicle_color'
    ) AND NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'vehicle_events' AND column_name = 'color'
    ) THEN
        ALTER TABLE vehicle_events RENAME COLUMN vehicle_color TO color;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'vehicle_events' AND column_name = 'confidence'
    ) THEN
        ALTER TABLE vehicle_events
            ADD COLUMN confidence DOUBLE PRECISION
            CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0));
    END IF;
END $$;

UPDATE vehicles
SET color = CASE color
    WHEN 'silver/gray' THEN 'silver'
    WHEN 'yellow/orange' THEN 'yellow'
    WHEN 'grey' THEN 'gray'
    WHEN 'unknown' THEN 'other'
    ELSE color
END
WHERE color IN ('silver/gray', 'yellow/orange', 'grey', 'unknown');

UPDATE vehicle_events
SET color = CASE color
    WHEN 'silver/gray' THEN 'silver'
    WHEN 'yellow/orange' THEN 'yellow'
    WHEN 'grey' THEN 'gray'
    WHEN 'unknown' THEN 'other'
    ELSE color
END
WHERE color IN ('silver/gray', 'yellow/orange', 'grey', 'unknown');

ALTER TABLE vehicles
    ALTER COLUMN first_seen TYPE TIMESTAMPTZ USING first_seen AT TIME ZONE 'UTC',
    ALTER COLUMN last_seen TYPE TIMESTAMPTZ USING last_seen AT TIME ZONE 'UTC';

ALTER TABLE vehicle_events
    ALTER COLUMN event_time TYPE TIMESTAMPTZ USING event_time AT TIME ZONE 'UTC';

CREATE INDEX IF NOT EXISTS idx_vehicle_events_event_time
    ON vehicle_events (event_time DESC);

CREATE INDEX IF NOT EXISTS idx_vehicle_events_color
    ON vehicle_events (color);

CREATE INDEX IF NOT EXISTS idx_vehicle_events_type
    ON vehicle_events (vehicle_type);

CREATE INDEX IF NOT EXISTS idx_vehicle_events_direction
    ON vehicle_events (direction);

CREATE INDEX IF NOT EXISTS idx_vehicle_events_camera_time
    ON vehicle_events (camera_id, event_time DESC);

CREATE INDEX IF NOT EXISTS idx_vehicle_counts_date
    ON vehicle_counts (count_date);

INSERT INTO schema_migrations (version)
VALUES ('002_analytics_indexes.sql')
ON CONFLICT (version) DO NOTHING;
