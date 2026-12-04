-- Cases and their audit log. D1 is SQLite, so this runs on both.

CREATE TABLE cases (
  id         TEXT PRIMARY KEY,
  state      TEXT NOT NULL,
  data       TEXT NOT NULL DEFAULT '{}',   -- JSON: step outputs, reviewer note, error
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE events (
  seq        INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id    TEXT NOT NULL REFERENCES cases(id),
  event      TEXT NOT NULL,
  from_state TEXT NOT NULL,
  to_state   TEXT NOT NULL,
  actor      TEXT NOT NULL,
  at         TEXT NOT NULL,
  detail     TEXT
);

CREATE INDEX events_by_case ON events (case_id, seq);

-- The audit log is append-only: the database itself refuses edits and deletes.
CREATE TRIGGER events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;

CREATE TRIGGER events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;