"""Backend web FastAPI untuk Dashboard LIDO EWS.

Membaca data terbaru dari Supabase (lido_stations, lido_readings, lido_daily_index)
dan data historis dari API LIDO (/v1/history) di sisi server, sehingga
service_role key dan LIDO_API_KEY tidak pernah dikirim ke browser.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse

from lido.alerts import DEFAULT_THRESHOLDS, evaluate_station_alert
from lido.client import LidoAPIError, LidoClient
from lido.db import SupabaseDB, SupabaseError
from lido.settings import Settings, load_settings

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

INTERVAL_MAX_DAYS: dict[str, int] = {
    "5min": 31,
    "hourly": 92,
    "daily": 366,
    "monthly": 1096,
}


def _validate_history_params(code: str, date_start: str, date_end: str, interval: str) -> None:
    if not code.strip():
        raise HTTPException(status_code=400, detail="Parameter code wajib diisi.")
    if interval not in INTERVAL_MAX_DAYS:
        raise HTTPException(
            status_code=400,
            detail=f"Interval tidak valid. Pilih salah satu: {', '.join(INTERVAL_MAX_DAYS)}.",
        )
    try:
        start = date.fromisoformat(date_start)
        end = date.fromisoformat(date_end)
    except ValueError:
        raise HTTPException(status_code=400, detail="Format tanggal harus YYYY-MM-DD.") from None
    if end < start:
        raise HTTPException(status_code=400, detail="date_end tidak boleh sebelum date_start.")
    max_days = INTERVAL_MAX_DAYS[interval]
    if (end - start).days + 1 > max_days:
        raise HTTPException(
            status_code=400,
            detail=f"Rentang tanggal untuk interval {interval} maksimal {max_days} hari.",
        )


def create_app(
    *,
    settings_loader: Callable[[], Settings] | None = None,
    db_factory: Callable[[Settings], Any] | None = None,
    client_factory: Callable[[Settings], Any] | None = None,
) -> FastAPI:
    app = FastAPI(title="LIDO EWS Dashboard", version="1.0.0")
    get_settings = settings_loader or (lambda: load_settings(need_db=True))
    make_db = db_factory or (lambda s: SupabaseDB(s.supabase_url, s.supabase_service_key))
    make_client = client_factory or (lambda s: LidoClient(s.lido_api_key, s.lido_base_url))

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/overview")
    def overview() -> dict[str, Any]:
        settings = get_settings()
        try:
            with make_db(settings) as db:
                stations = db.select("lido_stations", select="*", order="code.asc")
                daily_rows = db.select(
                    "lido_daily_index",
                    select="station_code,metric,date_local,value",
                    order="date_local.desc",
                    limit="20",
                )
                latest_by_station: dict[str, dict[str, Any] | None] = {}
                for st in stations:
                    code = st["code"]
                    rows = db.select(
                        "lido_readings",
                        select="station_code,created_at,data",
                        station_code=f"eq.{code}",
                        order="created_at.desc",
                        limit="1",
                    )
                    latest_by_station[code] = rows[0] if rows else None
        except SupabaseError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from None

        daily_by_station: dict[str, dict[str, Any]] = {}
        for row in daily_rows:
            code = row.get("station_code")
            metric = row.get("metric")
            if not code or not metric:
                continue
            bucket = daily_by_station.setdefault(code, {})
            if metric not in bucket:
                bucket[metric] = row.get("value")
                bucket[f"{metric}_date_local"] = row.get("date_local")

        items = []
        for st in stations:
            code = st["code"]
            reading_row = latest_by_station.get(code)
            reading_data = reading_row.get("data") if isinstance(reading_row, dict) else None
            daily = daily_by_station.get(code, {})
            numeric_daily = {
                k: float(v)
                for k, v in daily.items()
                if k in ("fwi", "eto") and isinstance(v, (int, float))
            }
            alert = evaluate_station_alert(st, reading_data, daily_index=numeric_daily)
            items.append(
                {
                    "station": st,
                    "latest_reading": reading_row,
                    "daily_index": daily,
                    "alert": alert.to_dict(),
                }
            )

        return {
            "stations": items,
            "thresholds": DEFAULT_THRESHOLDS,
        }

    @app.get("/api/history")
    def history(
        code: str = Query(..., description="Kode stasiun, mis. AWS-LIDO-01"),
        date_start: str = Query(..., description="YYYY-MM-DD"),
        date_end: str = Query(..., description="YYYY-MM-DD"),
        interval: str = Query("hourly", description="5min | hourly | daily | monthly"),
    ) -> dict[str, Any]:
        _validate_history_params(code, date_start, date_end, interval)
        settings = get_settings()
        try:
            with make_client(settings) as client:
                return client.get_history(code.strip(), date_start, date_end, interval)
        except LidoAPIError as exc:
            status_code = exc.http_status if exc.http_status and 400 <= exc.http_status < 500 else 502
            raise HTTPException(status_code=status_code, detail=str(exc)) from None

    return app
