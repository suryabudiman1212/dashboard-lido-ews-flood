"""Bot Telegram & mesin alert LIDO EWS.

Terhubung langsung dengan aturan di `lido/alerts.py` dan tabel Supabase
(`lido_stations`, `lido_readings`, `lido_daily_index`, `lido_alert_state`)
sehingga isi notifikasi Telegram dan tampilan Dashboard selalu sama.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from lido.alerts import AlertEvaluation, evaluate_station_alert
from lido.db import SupabaseDB

log = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"
DEFAULT_REMINDER_MINUTES = 60


class TelegramError(RuntimeError):
    """Gagal berkomunikasi dengan Telegram Bot API."""


class TelegramClient:
    def __init__(self, bot_token: str, *, timeout: float = 35.0) -> None:
        if not bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN kosong")
        self._base = f"{TELEGRAM_API_BASE}/bot{bot_token}"
        self._timeout = timeout
        self._session = requests.Session()

    def get_me(self) -> dict[str, Any]:
        return self._call("getMe")

    def send_message(self, chat_id: str | int, text: str) -> dict[str, Any]:
        return self._call("sendMessage", json={"chat_id": str(chat_id), "text": text})

    def get_updates(self, *, offset: int | None = None, timeout: int = 25) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"timeout": timeout}
        if offset is not None:
            params["offset"] = offset
        result = self._call("getUpdates", params=params)
        return result if isinstance(result, list) else []

    def close(self) -> None:
        self._session.close()

    def __enter__(self) -> "TelegramClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _call(self, method: str, **kwargs: Any) -> Any:
        try:
            resp = self._session.post(f"{self._base}/{method}", timeout=self._timeout, **kwargs)
        except requests.RequestException as exc:
            raise TelegramError(f"Tidak bisa menghubungi Telegram ({type(exc).__name__}).") from None
        try:
            body = resp.json()
        except ValueError:
            raise TelegramError(f"Respons Telegram bukan JSON (HTTP {resp.status_code}).") from None
        if not resp.ok or not body.get("ok"):
            desc = body.get("description") or resp.text[:200]
            raise TelegramError(f"Telegram {method} gagal: HTTP {resp.status_code} {desc}")
        return body.get("result")


def load_station_snapshots(db: SupabaseDB) -> list[tuple[dict[str, Any], dict[str, Any] | None, dict[str, float], AlertEvaluation]]:
    """Ambil state stasiun terbaru dari Supabase dan evaluasi dengan `lido/alerts.py`."""
    stations = db.select("lido_stations", select="*", order="code.asc")
    daily_rows = db.select(
        "lido_daily_index",
        select="station_code,metric,date_local,value",
        order="date_local.desc",
        limit="20",
    )
    daily_by_station: dict[str, dict[str, float]] = {}
    for row in daily_rows:
        code = row.get("station_code")
        metric = row.get("metric")
        val = row.get("value")
        if code and metric in ("fwi", "eto") and isinstance(val, (int, float)):
            bucket = daily_by_station.setdefault(code, {})
            if metric not in bucket:
                bucket[metric] = float(val)

    snapshots = []
    for st in stations:
        code = st["code"]
        rows = db.select(
            "lido_readings",
            select="station_code,created_at,data",
            station_code=f"eq.{code}",
            order="created_at.desc",
            limit="1",
        )
        reading_row = rows[0] if rows else None
        reading_data = reading_row.get("data") if isinstance(reading_row, dict) else None
        daily = daily_by_station.get(code, {})
        ev = evaluate_station_alert(st, reading_data, daily_index=daily)
        snapshots.append((st, reading_row, daily, ev))
    return snapshots


def _parse_iso(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        return None


def process_alerts(
    db: SupabaseDB,
    tg: TelegramClient,
    chat_id: str,
    *,
    now: datetime | None = None,
    reminder_minutes: int = DEFAULT_REMINDER_MINUTES,
) -> int:
    """Evaluasi semua stasiun, perbarui `lido_alert_state` & `lido_stations.alert_level`, lalu kirim alert jika perlu."""
    now = now or datetime.now(timezone.utc)
    snapshots = load_station_snapshots(db)
    existing_states = {
        row["station_code"]: row
        for row in db.select("lido_alert_state", select="*", rule_id="eq.overall")
        if row.get("station_code")
    }

    sent = 0
    station_updates: list[dict[str, Any]] = []
    state_updates: list[dict[str, Any]] = []

    for st, _, _, ev in snapshots:
        code = ev.station_code
        prev = existing_states.get(code, {})
        prev_level = str(prev.get("level") or "normal")
        last_sent = _parse_iso(prev.get("last_sent"))
        since = _parse_iso(prev.get("since")) or now

        changed = ev.level != prev_level
        reminder_due = (
            ev.level != "normal"
            and last_sent is not None
            and (now - last_sent) >= timedelta(minutes=reminder_minutes)
        )
        should_send = bool(chat_id) and (
            (changed and (ev.level != "normal" or prev_level != "normal")) or reminder_due
        )

        new_last_sent = prev.get("last_sent")
        if should_send:
            tg.send_message(chat_id, ev.telegram_text)
            sent += 1
            new_last_sent = now.isoformat()

        station_updates.append({"code": code, "alert_level": ev.level})
        state_updates.append(
            {
                "station_code": code,
                "rule_id": "overall",
                "level": ev.level,
                "consecutive": (int(prev.get("consecutive") or 0) + 1) if ev.level != "normal" else 0,
                "since": (now if changed else since).isoformat(),
                "last_sent": new_last_sent,
            }
        )

    if station_updates:
        db.upsert("lido_stations", station_updates, on_conflict="code")
    if state_updates:
        db.upsert("lido_alert_state", state_updates, on_conflict="station_code,rule_id")
    return sent


def handle_command(
    text: str,
    chat_id: str | int,
    db: SupabaseDB,
) -> str:
    """Bangun balasan perintah bot Telegram menggunakan data & evaluasi yang sama dengan dashboard."""
    cmd = (text or "").strip().split()[0].lower() if text and text.strip() else ""
    cmd = cmd.split("@")[0]

    if cmd in ("/start", "/help"):
        return (
            "LIDO EWS Bot — Pemantauan Danau LIDO, Cigombong\n\n"
            "Perintah tersedia:\n"
            "/status — Status & alert semua stasiun (sinkron dengan dashboard)\n"
            "/cuaca  — Data cuaca terbaru (AWS-LIDO-01)\n"
            "/air    — Data kualitas air terbaru (AWQ-LIDO-01 & 02)\n"
            "/chatid — Tampilkan Chat ID chat ini (untuk TELEGRAM_OPS_CHAT_ID)"
        )

    if cmd == "/chatid":
        return f"Chat ID kamu: {chat_id}\nSalin angka ini ke TELEGRAM_OPS_CHAT_ID di file .env."

    snapshots = load_station_snapshots(db)
    if not snapshots:
        return "Belum ada data stasiun di database. Pastikan worker.py sudah berjalan."

    if cmd == "/status":
        return "\n\n".join(ev.telegram_text for _, _, _, ev in snapshots)

    if cmd == "/cuaca":
        aws = [item for item in snapshots if item[0].get("type") == "AWS"]
        if not aws:
            return "Data stasiun cuaca (AWS) belum tersedia."
        st, reading, daily, ev = aws[0]
        data = (reading or {}).get("data") or {}
        lines = [
            ev.telegram_text,
            "",
            f"Suhu: {data.get('temperature', '-')} °C | Kelembaban: {data.get('humidity', '-')} %",
            f"Hujan: {data.get('rain_rate', '-')} mm/jam | Angin: {data.get('wind_speed', '-')} m/s",
            f"Tekanan: {data.get('pressure', '-')} hPa | Radiasi: {data.get('solar', '-')} W/m²",
        ]
        if daily:
            lines.append(f"FWI: {daily.get('fwi', '-')} | ETo: {daily.get('eto', '-')} mm/hari")
        return "\n".join(lines)

    if cmd == "/air":
        awq = [item for item in snapshots if item[0].get("type") == "AWQ"]
        if not awq:
            return "Data stasiun kualitas air (AWQ) belum tersedia."
        parts = []
        for st, reading, _, ev in awq:
            data = (reading or {}).get("data") or {}
            parts.append(
                "\n".join(
                    [
                        ev.telegram_text,
                        f"Suhu Air: {data.get('water_temperature', '-')} °C | pH: {data.get('ph', '-')}",
                        f"DO: {data.get('do', '-')} mg/L | TDS: {data.get('tds', '-')} ppm | EC: {data.get('ec', '-')} µS/cm",
                    ]
                )
            )
        return "\n\n".join(parts)

    return "Perintah tidak dikenal. Ketik /help untuk daftar perintah."
