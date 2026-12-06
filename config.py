"""
config.py
─────────
Konfigurasi terpusat untuk Dashboard & EWS Banjir Kampung Tambakan — Danau Lido, Cigombong.
"""
from __future__ import annotations

import os
from datetime import timedelta, timezone

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ─── TIMEZONE WIB (UTC+7) ─────────────────────────────────────────────────────
WIB = timezone(timedelta(hours=7))

# ─── LOKASI DANAU LIDO & KAMPUNG TAMBAKAN, CIGOMBONG ──────────────────────────
LAT = -6.7419
LON = 106.8117
LOCATION_NAME = "Danau Lido & Kampung Tambakan, Cigombong, Bogor"
DESA_NAME = "Desa Watesjaya"
KEC_NAME = "Kecamatan Cigombong"
KAB_NAME = "Kabupaten Bogor"

# Kode wilayah Kemendagri / BMKG
ADM4_CODE = "32.01.38.2002"   # Desa Watesjaya, Kec. Cigombong
PROV_CODE = "32"
KAB_CODE = "3201"
KEC_CODE = "320138"           # Kec. Cigombong (untuk BMKG CAP)

# Koordinat titik penting untuk peta
STATIONS_META = {
    "AWS-LIDO-01": {
        "name": "AWS LIDO Bageur",
        "lat": -6.741900,
        "lon": 106.811700,
        "type": "AWS",
    },
    "AWQ-LIDO-01": {
        "name": "AWQ-1 Danau Lido (TMA & Kualitas Air)",
        "lat": -6.741822,
        "lon": 106.811688,
        "type": "AWQ",
    },
    "KAMPUNG-TAMBAKAN": {
        "name": "Kampung Tambakan (Area Terdampak Luapan)",
        "lat": -6.744500,
        "lon": 106.813200,
        "type": "TARGET",
    },
}

# ─── AMBANG BATAS PERSENTIL CURAH HUJAN TERBARU (DANAU LIDO) ───────────────────
# Sesuai hasil riset terbaru:
# P75 = 20.4 mm | P90 = 46.475 mm | P95 = 71.9 mm | P98 = 90.12 mm | P99 = 95.2475 mm
RAINFALL_PERCENTILES = {
    "P75": 20.4,
    "P90": 46.475,
    "P95": 71.9,
    "P98": 90.12,
    "P99": 95.2475,
}

# Ambang batas operasional EWS Banjir Kampung Tambakan
FLOOD_THRESHOLDS = {
    # Curah hujan (mm/jam atau mm/hari) berdasarkan persentil terbaru
    "rain_p75": 20.4,       # Hujan sedang-lebat (pantau)
    "rain_p90": 46.475,     # Hujan lebat (perhatian)
    "rain_p95": 71.9,       # WASPADA (hujan sangat lebat)
    "rain_p98": 90.12,      # SIAGA (hujan ekstrem)
    "rain_p99": 95.2475,    # AWAS (hujan sangat ekstrem pemicu banjir)
    # Tinggi Muka Air (TMA / water_depth dari AWQ-1, dalam cm)
    "tma_waspada_cm": 580.0,
    "tma_siaga_cm": 600.0,   # Ambang kritis 600 cm sesuai grafik riset
    "tma_awas_cm": 620.0,
    # Laju kenaikan TMA (delta cm dalam 1-3 jam)
    "delta_tma_waspada_cm": 10.0,
    "delta_tma_siaga_cm": 20.0,
    "delta_tma_awas_cm": 30.0,
}

# ─── ENVIRONMENT HELPERS ──────────────────────────────────────────────────────
def get_env(name: str, default: str = "") -> str:
    val = os.getenv(name, default).strip()
    if val.startswith(("GANTI_", "YOUR_", "isi_")):
        return ""
    return val

def get_openweather_key() -> str:
    val = get_env("OPENWEATHER_API_KEY")
    return "" if val.startswith("http") else val

def get_tomorrow_key() -> str:
    val = get_env("TOMORROW_API_KEY")
    return "" if val.startswith("http") else val

def get_lido_api_key() -> str:
    return get_env("LIDO_API_KEY")

def get_lido_base_url() -> str:
    return (get_env("LIDO_BASE_URL", "https://api.lidobageur.id") or "https://api.lidobageur.id").rstrip("/")

def get_supabase_url() -> str:
    val = get_env("SUPABASE_URL").rstrip("/")
    if val.endswith("/rest/v1"):
        val = val[:-8]
    return val

def get_supabase_key() -> str:
    return get_env("SUPABASE_SERVICE_KEY") or get_env("SUPABASE_ANON_KEY")

def get_telegram_token() -> str:
    return get_env("TELEGRAM_BOT_TOKEN")

def get_telegram_chat_id() -> str:
    return get_env("TELEGRAM_OPS_CHAT_ID") or get_env("TELEGRAM_CHAT_ID")
