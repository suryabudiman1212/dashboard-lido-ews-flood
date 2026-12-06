"""Ambil /v1/current dari API LIDO, ubah ke bentuk rapi, simpan ke Supabase.

Catatan dari dokumen API:
  - Semua nilai pengukuran berupa STRING (atau null). Di sini diubah menjadi angka.
  - Waktu created_at dan time berformat UTC ("YYYY-MM-DD HH:MM[:SS]").
  - data.aws / data.awq bisa null bila stasiun belum punya pembacaan.
  - FWI dan ETo di /v1/current adalah nilai KEMARIN, jadi disimpan per tanggal.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

log = logging.getLogger(__name__)

# Sama dengan aturan "offline" di dokumen API (bagian 8.7).
STALE_AFTER_MINUTES = 60

_TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M")
_SKIP_KEYS = frozenset({"created_at", "created_at_localtime"})
_DAILY_METRICS = ("fwi", "eto")


# ---- fungsi bantu parsing -----------------------------------------------


def parse_float(value: Any) -> float | None:
    """String/angka -> float. None, string kosong, 'nan', dll -> None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def parse_utc(value: Any) -> datetime | None:
    """'2026-11-30 02:35' atau '2026-11-30 02:36:10' (UTC) -> datetime aware."""
    if not isinstance(value, str):
        return None
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(value.strip(), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def clean_measurements(block: dict[str, Any]) -> dict[str, float | None]:
    """Buang field waktu, ubah semua nilai menjadi float. Sensor tanpa data tetap disimpan sebagai null."""
    return {key: parse_float(val) for key, val in block.items() if key not in _SKIP_KEYS}


def _measurement_block(station: dict[str, Any], data: dict[str, Any]) -> dict[str, Any] | None:
    key = str(station.get("type", "")).lower()  # "aws" | "awq"
    block = data.get(key)
    if block is None:
        block = data.get("aws") or data.get("awq")
    return block if isinstance(block, dict) else None


def build_station_row(
    station: dict[str, Any],
    last_seen: datetime | None,
    api_time: datetime | None,
    now: datetime,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "code": station["code"],
        "name": station.get("name"),
        "type": station.get("type"),
        "lat": parse_float(station.get("lat")),
        "lon": parse_float(station.get("lon")),
        "elevation": parse_float(station.get("elevation")),
        "link": station.get("link"),
        "link_dashboard": station.get("link_dashboard"),
        "timezone": station.get("timezone"),
        "status": station.get("status"),
        "notes": station.get("notes"),  # null = semua sensor normal, jadi tetap dikirim
        "api_time_utc": api_time.isoformat() if api_time else None,
        "updated_at": now.isoformat(),
    }
    # Jangan menimpa nilai lama dengan null bila API kebetulan tidak mengirimnya.
    for key in ("lat", "lon", "elevation", "api_time_utc"):
        if row[key] is None:
            del row[key]
    if last_seen is not None:
        row["last_seen_utc"] = last_seen.isoformat()
    # alert_level SENGAJA tidak disertakan: kolom itu dikelola mesin alert.
    return row


def build_daily_rows(code: str, fwi_eto: Any) -> list[dict[str, Any]]:
    if not isinstance(fwi_eto, dict):
        return []
    rows = []
    for metric in _DAILY_METRICS:
        raw_date = fwi_eto.get(f"created_at_{metric}_localtime")  # tanggal lokal WIB
        value = parse_float(fwi_eto.get(metric))
        try:
            day = date.fromisoformat(str(raw_date))
        except ValueError:
            continue
        if value is None:
            continue
        rows.append(
            {"station_code": code, "metric": metric, "date_local": day.isoformat(), "value": value}
        )
    return rows


# ---- proses utama ----------------------------------------------------------


@dataclass
class PollSummary:
    api_time: datetime | None = None
    stations: int = 0
    readings_found: int = 0  # pembacaan yang ada di respons API
    new_readings: int = 0  # yang benar-benar baru tersimpan (0 pada dry-run)
    stations_without_reading: list[str] = field(default_factory=list)
    stale_stations: list[str] = field(default_factory=list)
    skipped_items: int = 0


def poll_once(client: Any, db: Any | None = None, *, now: datetime | None = None) -> PollSummary:
    """Satu siklus polling. db=None berarti dry-run: ambil dan parse, tanpa menulis apa pun."""
    now = now or datetime.now(timezone.utc)
    payload = client.get_current()
    api_time = parse_utc(payload.get("time"))
    summary = PollSummary(api_time=api_time)

    station_rows: list[dict[str, Any]] = []
    reading_rows: list[dict[str, Any]] = []
    daily_rows: list[dict[str, Any]] = []

    for item in payload["data"]:
        station = item.get("station") if isinstance(item, dict) else None
        if not isinstance(station, dict) or not station.get("code"):
            summary.skipped_items += 1
            log.warning("Item tanpa kode stasiun dilewati.")
            continue

        code = station["code"]
        data = item.get("data") if isinstance(item.get("data"), dict) else {}
        block = _measurement_block(station, data)
        last_seen = parse_utc(block.get("created_at")) if block else None

        if block and last_seen is None:
            log.warning("%s: created_at tidak terbaca, pembacaan dilewati.", code)

        if last_seen is not None:
            measurements = clean_measurements(block)
            reading_rows.append(
                {
                    "station_code": code,
                    "created_at": last_seen.isoformat(),
                    "data": measurements,
                }
            )
            age_min = (now - last_seen).total_seconds() / 60
            if age_min > STALE_AFTER_MINUTES:
                summary.stale_stations.append(code)
            log.info(
                "%s | API: %s | data %s UTC (%.0f menit lalu) | notes: %s",
                code,
                station.get("status"),
                last_seen.strftime("%Y-%m-%d %H:%M"),
                age_min,
                station.get("notes") or "-",
            )
            log.debug("%s | nilai: %s", code, measurements)
        else:
            summary.stations_without_reading.append(code)
            log.warning(
                "%s | API: %s | belum ada pembacaan | notes: %s",
                code,
                station.get("status"),
                station.get("notes") or "-",
            )

        station_rows.append(build_station_row(station, last_seen, api_time, now))
        daily_rows.extend(build_daily_rows(code, data.get("fwi_eto")))

    summary.stations = len(station_rows)
    summary.readings_found = len(reading_rows)

    if db is None:
        log.info(
            "DRY-RUN: %d stasiun, %d pembacaan, %d nilai FWI/ETo (tidak ada yang ditulis ke database).",
            len(station_rows),
            len(reading_rows),
            len(daily_rows),
        )
        return summary

    # Urutan penting: stasiun dulu (tabel lain mereferensikan lido_stations.code).
    # Satu per satu karena kolom tiap baris bisa berbeda (mis. last_seen_utc).
    for row in station_rows:
        db.upsert("lido_stations", [row], on_conflict="code")

    inserted = db.upsert(
        "lido_readings",
        reading_rows,
        on_conflict="station_code,created_at",
        ignore_duplicates=True,
        return_rows=True,
    )
    summary.new_readings = len(inserted)

    db.upsert("lido_daily_index", daily_rows, on_conflict="station_code,metric,date_local")
    return summary
