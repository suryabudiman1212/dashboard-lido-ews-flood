"""
micromet_db.py
──────────────
Pengambilan data mikrometeorologi historis NASA POWER:
  1. Membaca dari tabel `micromet_daily` di Supabase jika tersedia.
  2. Jika kosong/belum ada di Supabase, otomatis mengambil langsung dari
     NASA POWER API (https://power.larc.nasa.gov) untuk koordinat Danau Lido.
"""
from __future__ import annotations

from datetime import date
import pandas as pd
import requests

from config import LAT, LON, get_supabase_key, get_supabase_url

TABLE_NAME = "micromet_daily"


def _fetch_nasa_power_api(start_year: int = 2000) -> pd.DataFrame:
    """Fallback langsung ke NASA POWER Daily API untuk Danau Lido."""
    end_date = date.today().strftime("%Y%m%d")
    start_date = f"{start_year}0101"
    params = {
        "parameters": "T2M,T2M_MAX,T2M_MIN,RH2M,WS2M,ALLSKY_SFC_SW_DWN,PS,PRECTOTCORR",
        "community": "AG",
        "longitude": LON,
        "latitude": LAT,
        "start": start_date,
        "end": end_date,
        "format": "JSON",
    }
    r = requests.get("https://power.larc.nasa.gov/api/temporal/daily/point", params=params, timeout=25)
    r.raise_for_status()
    param_data = r.json().get("properties", {}).get("parameter", {})
    if not param_data or "T2M" not in param_data:
        return pd.DataFrame()

    dates = sorted(param_data["T2M"].keys())
    rows = []
    for d in dates:
        def _val(key: str):
            v = param_data.get(key, {}).get(d)
            return None if v is None or v <= -900 else float(v)

        rows.append({
            "date": pd.to_datetime(d, format="%Y%m%d"),
            "t2m": _val("T2M"),
            "t2m_max": _val("T2M_MAX"),
            "t2m_min": _val("T2M_MIN"),
            "rh2m": _val("RH2M"),
            "ws2m": _val("WS2M"),
            "radiation": _val("ALLSKY_SFC_SW_DWN"),
            "pressure": _val("PS"),
            "prec_nasa": _val("PRECTOTCORR"),
            "et0": None,
        })
    df = pd.DataFrame(rows)
    df["year"] = df["date"].dt.year
    df["month"] = df["date"].dt.month
    df["ym"] = df["date"].dt.to_period("M").dt.to_timestamp()
    return df


def load_micromet_historical() -> tuple[pd.DataFrame, str]:
    """Ambil data mikrometeorologi dari Supabase, atau fallback ke NASA POWER API."""
    sb_url = get_supabase_url()
    sb_key = get_supabase_key()

    if sb_url and sb_key:
        try:
            headers = {
                "apikey": sb_key,
                "Authorization": f"Bearer {sb_key}",
                "Content-Type": "application/json",
            }
            all_rows: list[dict] = []
            page_size = 1000
            offset = 0
            while True:
                url = (
                    f"{sb_url}/rest/v1/{TABLE_NAME}"
                    f"?select=date,t2m,t2m_max,t2m_min,rh2m,ws2m,radiation,pressure,et0,prec_nasa"
                    f"&order=date.asc&limit={page_size}&offset={offset}"
                )
                r = requests.get(url, headers=headers, timeout=15)
                if r.status_code != 200:
                    break
                rows = r.json()
                if not rows:
                    break
                all_rows.extend(rows)
                if len(rows) < page_size:
                    break
                offset += page_size

            if all_rows:
                df = pd.DataFrame(all_rows)
                df["date"] = pd.to_datetime(df["date"])
                df["year"] = df["date"].dt.year
                df["month"] = df["date"].dt.month
                df["ym"] = df["date"].dt.to_period("M").dt.to_timestamp()
                return df.sort_values("date").reset_index(drop=True), "Supabase (NASA POWER)"
        except Exception:
            pass

    try:
        df = _fetch_nasa_power_api(2005)
        if not df.empty:
            return df, "NASA POWER API (Live)"
    except Exception:
        pass

    return pd.DataFrame(), "Belum Tersedia"
