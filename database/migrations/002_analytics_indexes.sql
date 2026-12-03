-- 002_analytics_indexes.sql: indexes for dashboard filters and time-series queries.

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
