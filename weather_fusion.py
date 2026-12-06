"""
weather_fusion.py
─────────────────
Fusi & verifikasi data cuaca multi-sumber untuk Danau Lido & Kampung Tambakan:
  1. AWS-LIDO-01 (stasiun cuaca lokal Danau Lido)
  2. OpenWeatherMap (real-time, diverifikasi dengan AWS)
  3. BMKG Prakiraan Lokal Online (Desa Watesjaya, Kec. Cigombong: 32.01.38.2002)
  4. Tomorrow.io Hyperlocal Forecast Online
"""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import time
from typing import Any

import requests

from config import (
    ADM4_CODE,
    LAT,
    LON,
    WIB,
    get_openweather_key,
    get_tomorrow_key,
)


def fetch_openweathermap() -> dict[str, Any] | None:
    key = get_openweather_key()
    if not key:
        return None
    try:
        url = (
            f"https://api.openweathermap.org/data/2.5/weather"
            f"?lat={LAT}&lon={LON}&appid={key}&units=metric&lang=id"
        )
        r = requests.get(url, timeout=10)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def fetch_bmkg_prakiraan() -> dict[str, Any] | None:
    """Ambil prakiraan cuaca BMKG untuk Desa Watesjaya, Cigombong (adm4=32.01.38.2002)."""
    try:
        url = f"https://api.bmkg.go.id/publik/prakiraan-cuaca?adm4={ADM4_CODE}"
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; LidoFloodEWS/1.0)",
            "Accept": "application/json",
            "Referer": "https://data.bmkg.go.id/",
        }
        r = requests.get(url, headers=headers, timeout=12)
        if r.status_code != 200:
            return None
        data = r.json()
        lokasi = data.get("lokasi", {})
        cuaca_list = []
        for entry in data.get("data", []):
            for blok in entry.get("cuaca", []):
                if isinstance(blok, list):
                    cuaca_list.extend(blok)
                elif isinstance(blok, dict):
                    cuaca_list.append(blok)
        if not cuaca_list:
            return None

        now_str = datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S")
        future = [c for c in cuaca_list if str(c.get("local_datetime", "")) >= now_str]
        current_slot = future[0] if future else cuaca_list[0]

        # Kelompokkan per hari untuk grafik prakiraan 3-7 hari
        daily: dict[str, dict[str, Any]] = {}
        for c in cuaca_list:
            dt = str(c.get("local_datetime", ""))[:10]
            if not dt:
                continue
            b = daily.setdefault(dt, {"temps": [], "rhs": [], "rains": [], "descs": []})
            if c.get("t") is not None:
                b["temps"].append(float(c["t"]))
            if c.get("hu") is not None:
                b["rhs"].append(float(c["hu"]))
            if c.get("tp") is not None:
                b["rains"].append(float(c["tp"]))
            if c.get("weather_desc"):
                b["descs"].append(str(c["weather_desc"]))

        daily_summary = []
        for dt in sorted(daily.keys()):
            b = daily[dt]
            daily_summary.append({
                "date": dt,
                "t_max": max(b["temps"]) if b["temps"] else None,
                "t_min": min(b["temps"]) if b["temps"] else None,
                "rh_avg": round(sum(b["rhs"]) / len(b["rhs"]), 1) if b["rhs"] else None,
                "rain_sum": round(sum(b["rains"]), 2) if b["rains"] else 0.0,
                "desc": max(set(b["descs"]), key=b["descs"].count) if b["descs"] else "-",
            })

        return {
            "lokasi": lokasi,
            "current": current_slot,
            "hourly": cuaca_list[:16],
            "daily": daily_summary,
        }
    except Exception:
        return None


_TOMORROW_CACHE_FILE = Path(__file__).resolve().parent / "data" / "tomorrow_cache.json"
_TOMORROW_TTL_SEC = 1800  # 30 menit


def fetch_tomorrow_io() -> dict[str, Any] | None:
    """Ambil prakiraan hiperlokal Tomorrow.io untuk Danau Lido (dengan cache 30 menit anti-429)."""
    key = get_tomorrow_key()
    if not key:
        return None

    cached: dict[str, Any] | None = None
    if _TOMORROW_CACHE_FILE.exists():
        try:
            raw = json.loads(_TOMORROW_CACHE_FILE.read_text(encoding="utf-8"))
            cached = raw.get("payload")
            if cached and (time.time() - float(raw.get("ts", 0))) < _TOMORROW_TTL_SEC:
                return cached
        except Exception:
            pass

    try:
        url = (
            f"https://api.tomorrow.io/v4/weather/forecast"
            f"?location={LAT},{LON}&timesteps=1h,1d&units=metric&apikey={key}"
        )
        r = requests.get(url, timeout=12)
        if r.status_code != 200:
            return cached
        timelines = r.json().get("timelines", {})
        hourly = timelines.get("hourly", [])
        daily = timelines.get("daily", [])
        current_vals = hourly[0].get("values", {}) if hourly else {}
        next_6h_rain = sum(
            float((h.get("values") or {}).get("rainAccumulation") or 0.0)
            for h in hourly[:6]
        )
        result = {
            "current": current_vals,
            "next_6h_rain_mm": round(next_6h_rain, 2),
            "hourly": hourly[:24],
            "daily": daily[:7],
        }
        try:
            _TOMORROW_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            _TOMORROW_CACHE_FILE.write_text(json.dumps({"ts": time.time(), "payload": result}), encoding="utf-8")
        except Exception:
            pass
        return result
    except Exception:
        return cached


def _wavg(pairs: list[tuple[float | None, float]]) -> float | None:
    valid = [(v, w) for v, w in pairs if v is not None]
    if not valid:
        return None
    tot_w = sum(w for _, w in valid)
    return round(sum(v * w for v, w in valid) / tot_w, 2) if tot_w else None


def fuse_weather_sources(
    aws_snapshot: dict[str, Any] | None,
    owm_data: dict[str, Any] | None,
    bmkg_data: dict[str, Any] | None,
    tomorrow_data: dict[str, Any] | None,
) -> dict[str, Any]:
    """
    Gabungkan data cuaca dari AWS-LIDO-01, OpenWeatherMap, BMKG, dan Tomorrow.io.
    Sertakan verifikasi silang antara OpenWeatherMap dan AWS-LIDO-01.
    """
    aws_d = ((aws_snapshot or {}).get("aws") or {}).get("data") or {}
    owm_main = (owm_data or {}).get("main") or {}
    owm_wind = (owm_data or {}).get("wind") or {}
    owm_rain = (owm_data or {}).get("rain") or {}
    bmkg_cur = (bmkg_data or {}).get("current") or {}
    tmrw_cur = (tomorrow_data or {}).get("current") or {}

    # Ekstrak tiap parameter
    aws_temp = aws_d.get("temperature")
    owm_temp = owm_main.get("temp")
    bmkg_temp = bmkg_cur.get("t")
    tmrw_temp = tmrw_cur.get("temperature")

    aws_rh = aws_d.get("humidity")
    owm_rh = owm_main.get("humidity")
    bmkg_rh = bmkg_cur.get("hu")
    tmrw_rh = tmrw_cur.get("humidity")

    aws_rain = aws_d.get("rain_rate")
    owm_rain_1h = owm_rain.get("1h", 0.0 if owm_data else None)
    bmkg_rain = bmkg_cur.get("tp")
    tmrw_rain = tmrw_cur.get("rainIntensity")

    aws_wind = aws_d.get("wind_speed")
    owm_wind_ms = owm_wind.get("speed")
    bmkg_wind = (bmkg_cur.get("ws") / 3.6) if bmkg_cur.get("ws") is not None else None
    tmrw_wind = tmrw_cur.get("windSpeed")

    aws_pres = aws_d.get("pressure")
    owm_pres = owm_main.get("pressure")
    tmrw_pres = tmrw_cur.get("pressureSurfaceLevel")

    # Bobot fusi: AWS lokal paling tinggi bila tersedia
    fused_temp = _wavg([(aws_temp, 0.45), (owm_temp, 0.20), (bmkg_temp, 0.20), (tmrw_temp, 0.15)])
    fused_rh = _wavg([(aws_rh, 0.45), (owm_rh, 0.20), (bmkg_rh, 0.20), (tmrw_rh, 0.15)])
    fused_rain = _wavg([(aws_rain, 0.50), (owm_rain_1h, 0.20), (bmkg_rain, 0.15), (tmrw_rain, 0.15)])
    fused_wind = _wavg([(aws_wind, 0.45), (owm_wind_ms, 0.20), (bmkg_wind, 0.20), (tmrw_wind, 0.15)])
    fused_pres = _wavg([(aws_pres, 0.50), (owm_pres, 0.30), (tmrw_pres, 0.20)])

    # Verifikasi OpenWeatherMap terhadap AWS-LIDO-01
    verification = {
        "status": "Menunggu data",
        "temp_diff": None,
        "rain_diff": None,
        "detail": "Verifikasi silang OWM vs AWS-LIDO-01 belum tersedia.",
    }
    if aws_temp is not None and owm_temp is not None:
        t_diff = round(float(owm_temp) - float(aws_temp), 2)
        r_diff = round(float(owm_rain_1h or 0.0) - float(aws_rain or 0.0), 2)
        abs_t = abs(t_diff)
        if abs_t <= 1.5:
            v_status = "Terverifikasi Akurat"
        elif abs_t <= 3.0:
            v_status = "Selisih Wajar (Mikroklimat)"
        else:
            v_status = "Deviasi Signifikan (Prioritas AWS)"
        verification = {
            "status": v_status,
            "temp_diff": t_diff,
            "rain_diff": r_diff,
            "detail": f"OWM vs AWS: ΔT {t_diff:+.1f}°C · ΔCH {r_diff:+.1f} mm/jam",
        }

    sources_active = []
    if aws_d:
        sources_active.append("AWS-LIDO-01")
    if owm_data:
        sources_active.append("OpenWeatherMap")
    if bmkg_data:
        sources_active.append("BMKG")
    if tomorrow_data:
        sources_active.append("Tomorrow.io")

    return {
        "temp": fused_temp,
        "humidity": fused_rh,
        "rain_1h": fused_rain if fused_rain is not None else 0.0,
        "wind_speed": fused_wind,
        "pressure": fused_pres,
        "solar": aws_d.get("solar"),
        "dew_point": aws_d.get("dew_point"),
        "wind_dir": aws_d.get("wind_direction") or owm_wind.get("deg"),
        "bmkg_desc": bmkg_cur.get("weather_desc") or ((owm_data or {}).get("weather") or [{}])[0].get("description", "-"),
        "tomorrow_6h_rain": (tomorrow_data or {}).get("next_6h_rain_mm", 0.0),
        "sources_active": sources_active,
        "verification": verification,
        "raw": {
            "aws": aws_d,
            "owm": {"temp": owm_temp, "rh": owm_rh, "rain": owm_rain_1h, "wind": owm_wind_ms},
            "bmkg": {"temp": bmkg_temp, "rh": bmkg_rh, "rain": bmkg_rain, "desc": bmkg_cur.get("weather_desc")},
            "tomorrow": {"temp": tmrw_temp, "rh": tmrw_rh, "rain": tmrw_rain, "6h_rain": (tomorrow_data or {}).get("next_6h_rain_mm")},
        },
    }
