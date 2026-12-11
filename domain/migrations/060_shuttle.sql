CREATE TABLE shuttle_assignments (
    assignment TEXT PRIMARY KEY CHECK(length(assignment)=24),
    lot TEXT NOT NULL,
    permit TEXT NOT NULL,
    door_width_cm INTEGER NOT NULL CHECK(door_width_cm BETWEEN 1 AND 800),
    outcome TEXT NOT NULL CHECK(outcome IN ('shuttle','stored')),
    run_day TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(permit) REFERENCES collection_permits(permit)
);
-- The cooperative runs a single shuttle trip per day, carrying one table.
CREATE UNIQUE INDEX one_shuttle_trip_per_day
    ON shuttle_assignments(run_day) WHERE outcome='shuttle';
-- A permit is adjudicated at most once, so retries never dispatch twice.
CREATE UNIQUE INDEX one_assignment_per_permit ON shuttle_assignments(permit);
CREATE INDEX shuttle_assignments_by_lot ON shuttle_assignments(lot);
