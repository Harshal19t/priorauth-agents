-- One row per workflow step that called a model: what it cost and how long it took.
-- Counts and ids only; no note text, letters or model answers are ever stored here.
CREATE TABLE model_usage (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id       TEXT NOT NULL,
  step          TEXT NOT NULL,     -- process | payer-and-appeal
  model         TEXT NOT NULL,
  calls         INTEGER NOT NULL,
  failures      INTEGER NOT NULL,
  input_tokens  INTEGER NOT NULL,
  output_tokens INTEGER NOT NULL,
  latency_ms    INTEGER NOT NULL,  -- time spent waiting for the model
  at            TEXT NOT NULL,     -- ISO 8601, UTC
  day           TEXT NOT NULL      -- YYYY-MM-DD, UTC, for daily totals
);

CREATE INDEX model_usage_by_day ON model_usage (day);
CREATE INDEX model_usage_by_case ON model_usage (case_id);
