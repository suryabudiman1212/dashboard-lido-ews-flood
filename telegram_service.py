"""
telegram_service.py
───────────────────
Integrasi Bot Telegram EWS Banjir Kampung Tambakan — Danau Lido, Cigombong.
Mendukung:
  - Pengiriman alert otomatis saat level risiko berubah ke WASPADA / SIAGA / AWAS
  - Perintah interaktif webhook: /start, /help, /status, /cuaca, /tma, /banjir, /prakiraan, /chatid
  - Tes koneksi bot dari tombol dashboard
"""
from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from config import (
    LOCATION_NAME,
    RAINFALL_PERCENTILES,
    WIB,
    get_telegram_chat_id,
    get_telegram_token,
)

SUBSCRIBERS_FILE = Path(__file__).resolve().parent / "data" / "telegram_subscribers.json"


def _load_subscribers() -> list[str]:
    ids: list[str] = []
    default_id = get_telegram_chat_id()
    if default_id:
        ids.append(str(default_id))
    if SUBSCRIBERS_FILE.exists():
        try:
            saved = json.loads(SUBSCRIBERS_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, list):
                for cid in saved:
                    s = str(cid).strip()
                    if s and s not in ids:
                        ids.append(s)
        except Exception:
            pass
    return ids


def _save_subscriber(chat_id: str | int) -> None:
    cid = str(chat_id).strip()
    if not cid:
        return
    SUBSCRIBERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    current = _load_subscribers()
    if cid not in current:
        current.append(cid)
        SUBSCRIBERS_FILE.write_text(json.dumps(current, indent=2), encoding="utf-8")


def send_telegram_message(text: str, chat_id: str | int | None = None) -> tuple[bool, str]:
    token = get_telegram_token()
    if not token:
        return False, "TELEGRAM_BOT_TOKEN belum dikonfigurasi."
    targets = [str(chat_id)] if chat_id else _load_subscribers()
    if not targets:
        return False, "Belum ada Chat ID tujuan (set TELEGRAM_OPS_CHAT_ID atau chat /start ke bot)."

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    ok_count = 0
    last_err = ""
    for tid in targets:
        try:
            r = requests.post(url, json={"chat_id": tid, "text": text, "parse_mode": "HTML"}, timeout=10)
            if r.status_code == 200 and r.json().get("ok"):
                ok_count += 1
            else:
                last_err = r.text[:120]
        except Exception as exc:
            last_err = str(exc)

    if ok_count > 0:
        return True, f"Terkirim ke {ok_count} penerima."
    return False, f"Gagal kirim: {last_err}"


def test_bot_connection() -> tuple[bool, str]:
    token = get_telegram_token()
    if not token:
        return False, "TELEGRAM_BOT_TOKEN belum diset di .env"
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=8)
        body = r.json()
        if r.status_code == 200 and body.get("ok"):
            uname = body["result"].get("username", "bot")
            subs = _load_subscribers()
            return True, f"Bot @{uname} aktif · {len(subs)} penerima terdaftar"
        return False, f"Error Telegram: {body.get('description', r.status_code)}"
    except Exception as exc:
        return False, f"Koneksi gagal: {exc}"


def format_flood_alert(risiko: dict[str, Any], fused: dict[str, Any], station_snap: dict[str, Any]) -> str:
    now_str = datetime.now(WIB).strftime("%d %b %Y %H:%M WIB")
    inp = risiko.get("input", {})
    tma = inp.get("tma_cm")
    tma_str = f"{tma:.1f} cm" if tma is not None else ("Offline" if not station_snap.get("awq1_online") else "-")
    delta = inp.get("delta_tma_cm", 0.0)
    band = html.escape(str(risiko.get("percentile_info", {}).get("band", "-")))
    triggers = "\n".join(f"• {html.escape(str(t))}" for t in risiko.get("triggers", []))

    return (
        f"{risiko.get('emoji', '⚠️')} <b>EWS BANJIR KAMPUNG TAMBAKAN — {html.escape(str(risiko.get('level')))}</b>\n"
        f"📍 {html.escape(LOCATION_NAME)}\n"
        f"🕐 {now_str}\n\n"
        f"📊 <b>Indeks Risiko:</b> {risiko.get('indeks', 0)}/100\n"
        f"🌧️ <b>Hujan Aktual:</b> {inp.get('rain_now', 0):.1f} mm/jam ({band})\n"
        f"☔ <b>Akumulasi 24 Jam:</b> {inp.get('rain_24h', 0):.1f} mm\n"
        f"🌊 <b>TMA AWQ-1:</b> {tma_str} (Δ {delta:+.1f} cm)\n"
        f"🌡️ <b>Suhu / RH:</b> {fused.get('temp', '-')} °C / {fused.get('humidity', '-')} %\n\n"
        f"<b>Pemicu:</b>\n{triggers}\n\n"
        f"<i>Ambang Persentil: P95={RAINFALL_PERCENTILES['P95']} | P98={RAINFALL_PERCENTILES['P98']} | P99={RAINFALL_PERCENTILES['P99']} mm</i>"
    )


def handle_telegram_command(
    chat_id: str | int,
    text: str,
    risiko: dict[str, Any],
    fused: dict[str, Any],
    station_snap: dict[str, Any],
    bmkg_data: dict[str, Any] | None = None,
) -> str:
    _save_subscriber(chat_id)
    cmd = (text or "").strip().split()[0].lower().split("@")[0] if text and text.strip() else ""

    if cmd in ("/start", "/help"):
        return (
            "🌊 <b>EWS Banjir Kampung Tambakan — Danau Lido</b>\n"
            "Pemantauan Hujan Ekstrem & Tinggi Muka Air (AWQ-1)\n\n"
            "Perintah tersedia:\n"
            "/status — Ringkasan status banjir & cuaca terkini\n"
            "/banjir — Detail indeks risiko & ambang persentil\n"
            "/tma — Tinggi Muka Air (AWQ-1) & perubahan\n"
            "/cuaca — Data cuaca fusi (AWS + OWM + BMKG + Tomorrow.io)\n"
            "/prakiraan — Prakiraan cuaca lokal Cigombong (BMKG)\n"
            "/chatid — Tampilkan Chat ID Anda"
        )

    if cmd == "/chatid":
        return f"🆔 Chat ID Anda: <code>{chat_id}</code>"

    if cmd == "/status":
        aws_st = ((station_snap or {}).get("aws") or {}).get("station") or {}
        awq_st = ((station_snap or {}).get("awq1") or {}).get("station") or {}
        aws_online = "Online" if str(aws_st.get("status") or "").lower() != "offline" and aws_st else "Offline"
        awq_online = "Online" if station_snap.get("awq1_online") else "Offline"
        tma_val = station_snap.get("tma_cm")
        tma_info = f"{tma_val:.1f} cm" if (tma_val is not None and station_snap.get("awq1_online")) else f"Offline (terakhir {tma_val:.1f} cm)" if tma_val is not None else "Offline"
        now_str = datetime.now(WIB).strftime("%d %b %Y %H:%M WIB")
        return (
            f"{risiko.get('emoji', '🟢')} <b>STATUS EWS DANAU LIDO — {html.escape(str(risiko.get('level', 'NORMAL')))}</b>\n"
            f"🕐 {now_str}\n\n"
            f"• <b>Indeks Risiko:</b> {risiko.get('indeks', 0)}/100\n"
            f"• <b>AWS-LIDO-01:</b> {aws_online} | Hujan: {fused.get('rain_1h', 0):.1f} mm/jam\n"
            f"• <b>AWQ-LIDO-01:</b> {awq_online} | TMA: {tma_info}\n"
            f"• <b>Suhu / RH:</b> {fused.get('temp', '-')} °C / {fused.get('humidity', '-')} %\n"
            f"• <b>Kondisi BMKG:</b> {html.escape(str(fused.get('bmkg_desc', '-')))}\n\n"
            f"Ketik /banjir untuk detail skor & ambang persentil."
        )

    if cmd == "/banjir":
        skor = risiko.get("skor", {})
        inp = risiko.get("input", {})
        band = html.escape(str(risiko.get("percentile_info", {}).get("band", "-")))
        triggers = "\n".join(f"• {html.escape(str(t))}" for t in risiko.get("triggers", []))
        return (
            f"{risiko.get('emoji', '⚠️')} <b>ANALISIS RISIKO BANJIR KAMPUNG TAMBAKAN</b>\n"
            f"Status: <b>{html.escape(str(risiko.get('level')))} ({risiko.get('indeks', 0)}/100)</b>\n\n"
            f"<b>Kontribusi Skor (Maks 100):</b>\n"
            f"• Hujan Aktual ({inp.get('rain_now', 0):.1f} mm/jam · {band}): <b>{skor.get('rain_now', 0)}/35</b>\n"
            f"• TMA AWQ-1: <b>{skor.get('tma', 0)}/25</b>\n"
            f"• Akumulasi 24 Jam ({inp.get('rain_24h', 0):.1f} mm): <b>{skor.get('rain_24h', 0)}/20</b>\n"
            f"• Kenaikan TMA (Δ {inp.get('delta_tma_cm', 0):+.1f} cm): <b>{skor.get('delta_tma', 0)}/10</b>\n"
            f"• Prakiraan 6 Jam ({inp.get('forecast_rain_mm', 0):.1f} mm): <b>{skor.get('forecast', 0)}/10</b>\n\n"
            f"<b>Pemicu:</b>\n{triggers}\n\n"
            f"<b>Ambang Persentil Terbaru:</b>\n"
            f"P75={RAINFALL_PERCENTILES['P75']} | P90={RAINFALL_PERCENTILES['P90']} | "
            f"P95={RAINFALL_PERCENTILES['P95']} (Waspada) | P98={RAINFALL_PERCENTILES['P98']} (Siaga) | "
            f"P99={RAINFALL_PERCENTILES['P99']} mm (Awas)\n"
            f"<i>Ambang TMA Kritis: 600 cm (lag respon 4–5 jam &amp; H+1)</i>"
        )

    if cmd == "/tma":
        awq = ((station_snap or {}).get("awq1") or {}).get("data") or {}
        tma = station_snap.get("tma_cm")
        return (
            "🌊 <b>Monitoring AWQ-1 Danau Lido</b>\n"
            f"• TMA (water_depth): <b>{tma if tma is not None else '-'} cm</b>\n"
            f"• Perubahan 1 Jam: <b>{station_snap.get('delta_tma_1h', 0):+.1f} cm</b>\n"
            f"• Perubahan 3 Jam: <b>{station_snap.get('delta_tma_3h', 0):+.1f} cm</b>\n"
            f"• Perubahan 24 Jam: <b>{station_snap.get('delta_tma_24h', 0):+.1f} cm</b>\n"
            f"• Suhu Air: {awq.get('water_temperature', '-')} °C | pH: {awq.get('ph', '-')}\n"
            f"• DO: {awq.get('do', '-')} mg/L | EC: {awq.get('ec', '-')} µS/cm"
        )

    if cmd == "/cuaca":
        ver = fused.get("verification", {})
        return (
            "🌤️ <b>Cuaca Terpadu Danau Lido</b>\n"
            f"• Suhu: <b>{fused.get('temp', '-')} °C</b>\n"
            f"• Kelembaban: <b>{fused.get('humidity', '-')} %</b>\n"
            f"• Curah Hujan: <b>{fused.get('rain_1h', 0):.1f} mm/jam</b>\n"
            f"• Angin: <b>{fused.get('wind_speed', '-')} m/s</b>\n"
            f"• Tekanan: <b>{fused.get('pressure', '-')} hPa</b>\n"
            f"• Kondisi BMKG: {fused.get('bmkg_desc', '-')}\n"
            f"• Verifikasi OWM vs AWS: {ver.get('status', '-')}"
        )

    if cmd == "/prakiraan":
        daily = (bmkg_data or {}).get("daily") or []
        if not daily:
            return "Prakiraan BMKG Cigombong belum tersedia saat ini."
        lines = ["📅 <b>Prakiraan BMKG Desa Watesjaya, Cigombong</b>"]
        for d in daily[:4]:
            lines.append(f"• {d['date']}: {d['desc']} | Hujan {d['rain_sum']} mm | {d['t_min']}–{d['t_max']}°C")
        return "\n".join(lines)

    return "Perintah tidak dikenali. Ketik /help untuk melihat daftar perintah."
