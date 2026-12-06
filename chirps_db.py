"""
chirps_db.py
────────────
Pengambilan data curah hujan historis NASA CHIRPS dari Supabase (tabel rainfall_daily),
dengan fallback otomatis ke CSV lokal bila Supabase belum terisi.
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from config import get_supabase_key, get_supabase_url

TABLE_NAME = "rainfall_daily"
LOCAL_CSV_CANDIDATES = [
    Path(__file__).resolve().parent / "data" / "rainfall_historical.csv",
    Path(__file__).resolve().parent / "dashboard-petir-dramaga-main" / "data" / "rainfall_historical.csv",
]


def load_chirps_historical(years: int | None = None) -> tuple[pd.DataFrame, str]:
    """Ambil data CHIRPS harian dari Supabase, atau fallback ke CSV lokal."""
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
            date_filter = ""
            if years:
                start_year = date.today().year - years
                date_filter = f"&date=gte.{start_year}-01-01"

            while True:
                url = (
                    f"{sb_url}/rest/v1/{TABLE_NAME}"
                    f"?select=date,rainfall_mm{date_filter}&order=date.asc"
                    f"&limit={page_size}&offset={offset}"
                )
                r = requests.get(url, headers=headers, timeout=15)
                if r.status_code != 200:
                    raise RuntimeError(f"HTTP {r.status_code}")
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
                df = df.rename(columns={"rainfall_mm": "rainfall"})
                df["rainfall"] = pd.to_numeric(df["rainfall"], errors="coerce").fillna(0.0)
                df["month"] = df["date"].dt.month
                df["year"] = df["date"].dt.year
                df["month_str"] = df["date"].dt.strftime("%b")
                df = df.sort_values("date").reset_index(drop=True)
                return df, "Supabase (NASA CHIRPS)"
        except Exception:
            pass

    for csv_path in LOCAL_CSV_CANDIDATES:
        if csv_path.exists():
            df = pd.read_csv(csv_path, parse_dates=["date"])
            df.columns = ["date", "rainfall"]
            df["rainfall"] = pd.to_numeric(df["rainfall"], errors="coerce").fillna(0.0)
            df["month"] = df["date"].dt.month
            df["year"] = df["date"].dt.year
            df["month_str"] = df["date"].dt.strftime("%b")
            df = df.sort_values("date").reset_index(drop=True)
            return df, "CSV Lokal (Fallback)"

    return pd.DataFrame(columns=["date", "rainfall", "month", "year", "month_str"]), "Kosong"
