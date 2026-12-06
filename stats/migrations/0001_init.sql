-- biruni-stats: anonymous counts only. Never an IP address, user agent or referrer.
-- All tables WITHOUT ROWID, no secondary indexes (rows written stay at one per table per count).

-- the random key of one UTC day; created on the first request of the day, deleted by the cron
CREATE TABLE salt (
  day  TEXT PRIMARY KEY,
  salt TEXT NOT NULL
) WITHOUT ROWID;

-- scrambled codes (SHA-256 of key + kind + IP, first 24 hex chars) so one visitor / one NAT is counted once a day
-- kind: 'v' website visit, 'i' program update check; n = counted events from this code today
CREATE TABLE seen (
  day  TEXT,
  kind TEXT,
  h    TEXT,
  n    INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (day, kind, h)
) WITHOUT ROWID;

-- website visits per day: city = region || '/' || name, or '' when Cloudflare gave no city
CREATE TABLE visits (
  day     TEXT,
  country TEXT,
  city    TEXT,
  n       INTEGER,
  PRIMARY KEY (day, country, city)
) WITHOUT ROWID;

-- finished days rolled up by the cron (nothing is lost when old daily rows are deleted)
CREATE TABLE visits_total (
  country TEXT,
  city    TEXT,
  n       INTEGER,
  PRIMARY KEY (country, city)
) WITHOUT ROWID;

-- one coordinate per city (1 decimal, about 10 km), written once
CREATE TABLE places (
  country TEXT,
  city    TEXT,
  lat     REAL,
  lon     REAL,
  PRIMARY KEY (country, city)
) WITHOUT ROWID;

-- program update checks: period 'd' = first check of a UTC day (day = YYYY-MM-DD),
-- period 'm' = first check of a UTC month (day = YYYY-MM)
CREATE TABLE installs (
  day     TEXT,
  period  TEXT,
  version TEXT,
  engine  TEXT,
  country TEXT,
  n       INTEGER,
  PRIMARY KEY (day, period, version, engine, country)
) WITHOUT ROWID;

-- the two public JSON documents, computed by the hourly cron
CREATE TABLE published (
  name    TEXT PRIMARY KEY,
  json    TEXT,
  updated TEXT
) WITHOUT ROWID;

CREATE TABLE meta (
  k TEXT PRIMARY KEY,
  v TEXT
) WITHOUT ROWID;
