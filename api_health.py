"""
api_health.py
─────────────
Monitor kesehatan semua sumber data EWS Banjir Danau Lido — Kampung Tambakan:
  1. AWS-LIDO-01 (Cuaca Lokal LIDO)
  2. AWQ-1 (TMA / water_depth Danau Lido)
  3. OpenWeatherMap
  4. BMKG Prakiraan (Desa Watesjaya, Cigombong)
  5. Tomorrow.io (Hyperlocal Forecast)
  6. NASA CHIRPS (Historis Harian)
  7. Supabase (Database)
  8. Telegram Bot
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any

import requests

from config import (
    ADM4_CODE,
    LAT,
    LON,
    WIB,
    get_lido_api_key,
    get_lido_base_url,
    get_openweather_key,
    get_supabase_key,
    get_supabase_url,
    get_telegram_token,
    get_tomorrow_key,
)


def _now_str() -> str:
    return datetime.now(WIB).strftime("%H:%M:%S WIB")


def _probe(name: str, url: str, headers: dict[str, str] | None = None, timeout: int = 8) -> dict[str, Any]:
    t0 = time.time()
    try:
        r = requests.get(url, headers=headers, timeout=timeout)
        ms = round((time.time() - t0) * 1000)
        ok = r.status_code == 200
        return {
            "name": name,
            "status": "online" if ok else "error",
            "label": "Online" if ok else f"HTTP {r.status_code}",
            "response_ms": ms,
            "checked_at": _now_str(),
        }
    except requests.Timeout:
        return {"name": name, "status": "offline", "label": "Timeout", "response_ms": round((time.time() - t0) * 1000), "checked_at": _now_str()}
    except Exception as exc:
        return {"name": name, "status": "offline", "label": type(exc).__name__, "response_ms": round((time.time() - t0) * 1000), "checked_at": _now_str()}


def _skip(name: str, reason: str) -> dict[str, Any]:
    return {"name": name, "status": "unknown", "label": reason, "response_ms": 0, "checked_at": _now_str()}


def check_all_apis() -> dict[str, Any]:
    results: dict[str, dict[str, Any]] = {}

    # 1. OpenWeatherMap
    owm_key = get_openweather_key()
    results["openweathermap"] = (
        _probe("OpenWeatherMap", f"https://api.openweathermap.org/data/2.5/weather?lat={LAT}&lon={LON}&appid={owm_key}&units=metric")
        if owm_key else _skip("OpenWeatherMap", "API Key belum diset")
    )

    # 2. BMKG Prakiraan
    results["bmkg"] = _probe(
        "BMKG Prakiraan",
        f"https://api.bmkg.go.id/publik/prakiraan-cuaca?adm4={ADM4_CODE}",
        headers={"User-Agent": "Mozilla/5.0 (compatible; LidoFloodEWS/1.0)", "Accept": "application/json"},
    )

    # 3. Tomorrow.io
    tmrw_key = get_tomorrow_key()
    results["tomorrow"] = (
        _probe("Tomorrow.io", f"https://api.tomorrow.io/v4/weather/forecast?location={LAT},{LON}&timesteps=1h&apikey={tmrw_key}")
        if tmrw_key else _skip("Tomorrow.io", "API Key belum diset")
    )

    # 4. Supabase
    sb_url, sb_key = get_supabase_url(), get_supabase_key()
    results["supabase"] = (
        _probe("Supabase", f"{sb_url}/rest/v1/lido_stations?select=code&limit=1", headers={"apikey": sb_key, "Authorization": f"Bearer {sb_key}"})
        if sb_url and sb_key else _skip("Supabase", "URL/Key belum diset")
    )

    # 5. NASA CHIRPS (cek ketersediaan data di Supabase atau server CHIRPS)
    if sb_url and sb_key:
        results["chirps"] = _probe(
            "NASA CHIRPS",
            f"{sb_url}/rest/v1/rainfall_daily?select=date&limit=1",
            headers={"apikey": sb_key, "Authorization": f"Bearer {sb_key}"},
        )
    else:
        results["chirps"] = _probe("NASA CHIRPS", "https://data.chc.ucsb.edu/products/CHIRPS-2.0/")

    # 6. AWS & AWQ-1 (LIDO API / Supabase)
    lido_key = get_lido_api_key()
    if lido_key:
        lido_res = _probe("AWS & AWQ-1 LIDO", f"{get_lido_base_url()}/v1/current", headers={"X-API-KEY": lido_key, "Accept": "application/json"})
        results["lido_stations"] = lido_res
    elif sb_url and sb_key:
        results["lido_stations"] = _probe(
            "AWS & AWQ-1 (DB)",
            f"{sb_url}/rest/v1/lido_readings?select=station_code&limit=1",
            headers={"apikey": sb_key, "Authorization": f"Bearer {sb_key}"},
        )
    else:
        results["lido_stations"] = _skip("AWS & AWQ-1 LIDO", "LIDO_API_KEY/Supabase belum diset")

    # 7. Telegram Bot
    tg_token = get_telegram_token()
    results["telegram"] = (
        _probe("Telegram Bot", f"https://api.telegram.org/bot{tg_token}/getMe")
        if tg_token else _skip("Telegram Bot", "Token belum diset")
    )

    online = sum(1 for v in results.values() if v["status"] == "online")
    total = len(results)
    if online == total:
        msg, color = f"Semua Sistem Online ({online}/{total})", "#16a34a"
    elif online >= total // 2:
        msg, color = f"Sebagian Online ({online}/{total})", "#d97706"
    else:
        msg, color = f"Perlu Perhatian ({online}/{total})", "#dc2626"

    return {
        "results": results,
        "summary": {"online": online, "total": total, "overall_msg": msg, "overall_color": color, "checked_at": _now_str()},
    }
