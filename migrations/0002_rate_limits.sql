-- Request counters for rate limiting: one row per caller, bucket and time window.
CREATE TABLE rate_limits (
  key        TEXT NOT NULL,      -- e.g. "create:client:203.0.113.5"
  window     INTEGER NOT NULL,   -- which time window this count belongs to
  count      INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,   -- unix seconds; old rows are deleted when a new window starts
  PRIMARY KEY (key, window)
);

CREATE INDEX rate_limits_expiry ON rate_limits (expires_at);
