-- ============================================================
-- Skema Terpadu EWS Banjir Kampung Tambakan — Danau Lido
-- Gabungan tabel LIDO EWS (AWS/AWQ) + NASA CHIRPS (rainfall_daily)
-- Jalankan di: Supabase Dashboard -> SQL Editor -> New Query
-- ============================================================

-- 1. Stasiun LIDO (AWS-LIDO-01, AWQ-LIDO-01, dll.)
CREATE TABLE IF NOT EXISTS lido_stations (
  code           TEXT PRIMARY KEY,
  name           TEXT,
  type           TEXT,
  lat            DOUBLE PRECISION,
  lon            DOUBLE PRECISION,
  elevation      DOUBLE PRECISION,
  link           TEXT,
  link_dashboard TEXT,
  timezone       TEXT,
  status         TEXT,
  notes          TEXT,
  last_seen_utc  TIMESTAMPTZ,
  api_time_utc   TIMESTAMPTZ,
  alert_level    TEXT NOT NULL DEFAULT 'normal',
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Pembacaan 5-menitan AWS & AWQ (termasuk water_depth untuk TMA AWQ-1)
CREATE TABLE IF NOT EXISTS lido_readings (
  station_code TEXT NOT NULL REFERENCES lido_stations(code),
  created_at   TIMESTAMPTZ NOT NULL,
  data         JSONB NOT NULL,
  inserted_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (station_code, created_at)
);

-- 3. Indeks harian FWI & ETo
CREATE TABLE IF NOT EXISTS lido_daily_index (
  station_code TEXT NOT NULL REFERENCES lido_stations(code),
  metric       TEXT NOT NULL,
  date_local   DATE NOT NULL,
  value        DOUBLE PRECISION,
  PRIMARY KEY (station_code, metric, date_local)
);

-- 4. Status mesin alert Telegram
CREATE TABLE IF NOT EXISTS lido_alert_state (
  station_code TEXT NOT NULL,
  rule_id      TEXT NOT NULL,
  level        TEXT NOT NULL DEFAULT 'normal',
  consecutive  INT  NOT NULL DEFAULT 0,
  since        TIMESTAMPTZ,
  last_sent    TIMESTAMPTZ,
  PRIMARY KEY (station_code, rule_id)
);

-- 5. Curah hujan harian historis (NASA CHIRPS)
CREATE TABLE IF NOT EXISTS rainfall_daily (
  id          BIGSERIAL PRIMARY KEY,
  date        DATE        NOT NULL UNIQUE,
  rainfall_mm NUMERIC(8,2) NOT NULL DEFAULT 0,
  source      TEXT        DEFAULT 'NASA CHIRPS',
  created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_rainfall_daily_date ON rainfall_daily(date DESC);
CREATE INDEX IF NOT EXISTS idx_lido_readings_time ON lido_readings(station_code, created_at DESC);

-- 6. Mikrometeorologi harian historis (NASA POWER)
CREATE TABLE IF NOT EXISTS micromet_daily (
  id          BIGSERIAL PRIMARY KEY,
  date        DATE             NOT NULL UNIQUE,
  t2m         DOUBLE PRECISION,
  t2m_max     DOUBLE PRECISION,
  t2m_min     DOUBLE PRECISION,
  rh2m        DOUBLE PRECISION,
  ws2m        DOUBLE PRECISION,
  wd2m        DOUBLE PRECISION,
  radiation   DOUBLE PRECISION,
  pressure    DOUBLE PRECISION,
  et0         DOUBLE PRECISION,
  prec_nasa   DOUBLE PRECISION,
  qv2m        DOUBLE PRECISION,
  t2m_dew     DOUBLE PRECISION,
  source      TEXT             DEFAULT 'NASA_POWER',
  created_at  TIMESTAMPTZ      DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_micromet_daily_date ON micromet_daily(date DESC);
