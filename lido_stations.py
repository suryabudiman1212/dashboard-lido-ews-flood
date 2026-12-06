"""
lido_stations.py
────────────────
Ambil data stasiun AWS-LIDO-01 & AWQ-LIDO-01 dari Supabase (atau fallback API LIDO)
untuk pemantauan cuaca lokal & perubahan Tinggi Muka Air (TMA / water_depth).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

import pandas as pd
import requests

from config import WIB, get_lido_api_key, get_lido_base_url, get_supabase_key, get_supabase_url


def _sb_headers() -> dict[str, str]:
    key = get_supabase_key()
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def fetch_lido_api_current() -> dict[str, Any] | None:
    """Fallback langsung ke API LIDO /v1/current jika Supabase kosong/belum siap."""
    api_key = get_lido_api_key()
    if not api_key:
        return None
    url = f"{get_lido_base_url()}/v1/current"
    try:
        r = requests.get(
            url,
            headers={"X-API-KEY": api_key, "Accept": "application/json"},
            timeout=12,
        )
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def fetch_lido_api_history(code: str, date_start: str, date_end: str, interval: str = "hourly") -> list[dict[str, Any]]:
    """Ambil data historis langsung dari API LIDO /v1/history."""
    api_key = get_lido_api_key()
    if not api_key:
        return []
    url = f"{get_lido_base_url()}/v1/history"
    try:
        r = requests.get(
            url,
            params={"code": code, "date_start": date_start, "date_end": date_end, "interval": interval},
            headers={"X-API-KEY": api_key, "Accept": "application/json"},
            timeout=15,
        )
        if r.status_code == 200:
            return r.json().get("data", [])
    except Exception:
        pass
    return []


def get_stations_snapshot() -> dict[str, Any]:
    """
    Ambil snapshot terbaru AWS-LIDO-01 dan AWQ-LIDO-01 beserta riwayat 24 jam
    untuk menghitung delta TMA (water_depth) dan akumulasi hujan.
    """
    sb_url = get_supabase_url()
    sb_key = get_supabase_key()
    result: dict[str, Any] = {
        "aws": None,
        "awq1": None,
        "awq1_history": [],
        "aws_history": [],
        "tma_cm": None,
        "awq1_online": False,
        "awq1_last_seen_wib": None,
        "delta_tma_1h": 0.0,
        "delta_tma_3h": 0.0,
        "delta_tma_24h": 0.0,
        "aws_rain_24h": 0.0,
        "source": "offline",
        "updated_wib": datetime.now(WIB).strftime("%H:%M:%S WIB"),
    }

    # 1. Coba dari Supabase
    if sb_url and sb_key:
        try:
            headers = _sb_headers()
            since_24h = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()

            st_resp = requests.get(
                f"{sb_url}/rest/v1/lido_stations?select=*&order=code.asc",
                headers=headers,
                timeout=10,
            )
            stations = st_resp.json() if st_resp.status_code == 200 else []

            for st in stations:
                code = st.get("code", "")
                r_resp = requests.get(
                    f"{sb_url}/rest/v1/lido_readings?select=station_code,created_at,data"
                    f"&station_code=eq.{code}&created_at=gte.{since_24h}&order=created_at.desc&limit=360",
                    headers=headers,
                    timeout=10,
                )
                rows = r_resp.json() if r_resp.status_code == 200 else []
                if not rows:
                    # Ambil minimal 1 pembacaan terakhir tanpa filter waktu
                    r_last = requests.get(
                        f"{sb_url}/rest/v1/lido_readings?select=station_code,created_at,data"
                        f"&station_code=eq.{code}&order=created_at.desc&limit=1",
                        headers=headers,
                        timeout=10,
                    )
                    rows = r_last.json() if r_last.status_code == 200 else []

                latest_data = rows[0].get("data", {}) if rows else {}
                latest_ts = rows[0].get("created_at") if rows else st.get("last_seen_utc")

                if code == "AWS-LIDO-01":
                    result["aws"] = {
                        "station": st,
                        "created_at": latest_ts,
                        "data": latest_data,
                    }
                    result["aws_history"] = list(reversed(rows))
                    # Estimasi akumulasi hujan 24 jam dari pembacaan 5-menitan (mm/jam * 5/60)
                    rain_vals = [
                        _to_float((r.get("data") or {}).get("rain_rate"))
                        for r in rows[:288]
                    ]
                    valid_rain = [v for v in rain_vals if v is not None]
                    if valid_rain:
                        result["aws_rain_24h"] = round(sum(v / 12.0 for v in valid_rain), 2)

                elif code == "AWQ-LIDO-01":
                    result["awq1"] = {
                        "station": st,
                        "created_at": latest_ts,
                        "data": latest_data,
                    }
                    result["awq1_history"] = list(reversed(rows))
                    tma_now = _to_float(latest_data.get("water_depth"))
                    result["tma_cm"] = tma_now
                    t_last = _parse_iso(latest_ts)
                    st_status = str(st.get("status") or "").lower()
                    is_fresh = bool(t_last and (datetime.now(timezone.utc) - t_last).total_seconds() <= 3600)
                    result["awq1_online"] = (st_status != "offline") and is_fresh
                    if t_last:
                        result["awq1_last_seen_wib"] = t_last.astimezone(WIB).strftime("%d %b %H:%M WIB")
                    if tma_now is not None and len(rows) > 1:
                        t_now = _parse_iso(latest_ts)
                        if t_now:
                            for row in rows[1:]:
                                t_prev = _parse_iso(row.get("created_at"))
                                d_prev = _to_float((row.get("data") or {}).get("water_depth"))
                                if t_prev and d_prev is not None:
                                    diff_h = (t_now - t_prev).total_seconds() / 3600.0
                                    if 0.8 <= diff_h <= 1.5 and result["delta_tma_1h"] == 0.0:
                                        result["delta_tma_1h"] = round(tma_now - d_prev, 2)
                                    elif 2.5 <= diff_h <= 3.5 and result["delta_tma_3h"] == 0.0:
                                        result["delta_tma_3h"] = round(tma_now - d_prev, 2)
                                    elif diff_h >= 20.0:
                                        result["delta_tma_24h"] = round(tma_now - d_prev, 2)
                                        break

            if result["aws"] or result["awq1"]:
                result["source"] = "supabase"
                return result
        except Exception:
            pass

    # 2. Fallback langsung ke API LIDO /v1/current jika Supabase tidak tersedia
    payload = fetch_lido_api_current()
    if payload and isinstance(payload.get("data"), list):
        for item in payload["data"]:
            st = item.get("station") or {}
            code = st.get("code", "")
            data = item.get("data") or {}
            if code == "AWS-LIDO-01":
                aws_block = data.get("aws") or {}
                result["aws"] = {
                    "station": st,
                    "created_at": aws_block.get("created_at"),
                    "data": {k: _to_float(v) for k, v in aws_block.items() if k not in ("created_at", "created_at_localtime")},
                }
            elif code == "AWQ-LIDO-01":
                awq_block = data.get("awq") or {}
                cleaned = {k: _to_float(v) for k, v in awq_block.items() if k not in ("created_at", "created_at_localtime")}
                result["awq1"] = {
                    "station": st,
                    "created_at": awq_block.get("created_at"),
                    "data": cleaned,
                }
                result["tma_cm"] = cleaned.get("water_depth")
                result["awq1_online"] = str(st.get("status") or "").lower() != "offline"
                result["awq1_last_seen_wib"] = awq_block.get("created_at_localtime") or awq_block.get("created_at")
        if result["aws"] or result["awq1"]:
            result["source"] = "lido_api"

    return result


def get_aws_historical_rainfall(start_year: int = 2023, end_year: int | None = None) -> tuple[pd.DataFrame, str]:
    """
    Ambil data curah hujan harian historis dari AWS-LIDO-01:
      1. API LIDO /v1/history (interval=daily, per rentang 365 hari)
      2. Fallback dari tabel Supabase `lido_readings` (agregasi harian)
    """
    today = date.today()
    end_y = min(end_year or today.year, today.year)
    start_d = date(max(start_year, 2020), 1, 1)
    end_d = min(date(end_y, 12, 31), today)
    if start_d > end_d:
        start_d = date(end_d.year, 1, 1)

    rows: list[dict[str, Any]] = []
    api_key = get_lido_api_key()
    if api_key:
        cur_start = start_d
        while cur_start <= end_d:
            cur_end = min(cur_start + timedelta(days=364), end_d)
            chunk = fetch_lido_api_history(
                "AWS-LIDO-01",
                cur_start.isoformat(),
                cur_end.isoformat(),
                interval="daily",
            )
            for item in chunk:
                dt_raw = item.get("created_at_localtime") or item.get("created_at") or item.get("date")
                rain_val = None
                for k in ("rainfall", "rain", "rain_rate", "rain_daily", "ch"):
                    if item.get(k) is not None:
                        rain_val = _to_float(item.get(k))
                        if rain_val is not None:
                            break
                if dt_raw and rain_val is not None:
                    rows.append({"date": str(dt_raw)[:10], "rainfall": rain_val})
            cur_start = cur_end + timedelta(days=1)

        if rows:
            df = pd.DataFrame(rows)
            df["date"] = pd.to_datetime(df["date"], errors="coerce")
            df = df.dropna(subset=["date"]).drop_duplicates(subset=["date"])
            df["month"] = df["date"].dt.month
            df["year"] = df["date"].dt.year
            df["month_str"] = df["date"].dt.strftime("%b")
            return df.sort_values("date").reset_index(drop=True), "AWS-LIDO-01 (API LIDO)"

    # Fallback: agregasi dari Supabase lido_readings
    sb_url = get_supabase_url()
    sb_key = get_supabase_key()
    if sb_url and sb_key:
        try:
            r = requests.get(
                f"{sb_url}/rest/v1/lido_readings?select=created_at,data"
                f"&station_code=eq.AWS-LIDO-01&order=created_at.asc&limit=5000",
                headers=_sb_headers(),
                timeout=15,
            )
            if r.status_code == 200 and r.json():
                sb_rows = []
                for item in r.json():
                    ts = item.get("created_at")
                    rain = _to_float((item.get("data") or {}).get("rain_rate"))
                    if ts and rain is not None:
                        sb_rows.append({"ts": ts, "rain_mm_5m": rain / 12.0})
                if sb_rows:
                    df_raw = pd.DataFrame(sb_rows)
                    df_raw["date"] = pd.to_datetime(df_raw["ts"]).dt.tz_convert("Asia/Jakarta").dt.date
                    df = df_raw.groupby("date", as_index=False)["rain_mm_5m"].sum()
                    df = df.rename(columns={"rain_mm_5m": "rainfall"})
                    df["date"] = pd.to_datetime(df["date"])
                    df["month"] = df["date"].dt.month
                    df["year"] = df["date"].dt.year
                    df["month_str"] = df["date"].dt.strftime("%b")
                    return df.sort_values("date").reset_index(drop=True), "AWS-LIDO-01 (Supabase)"
        except Exception:
            pass

    return pd.DataFrame(columns=["date", "rainfall", "month", "year", "month_str"]), "AWS-LIDO-01 (Kosong)"
