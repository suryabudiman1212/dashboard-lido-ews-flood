"""Aturan evaluasi status & alert bersama untuk Dashboard dan Bot Telegram.

Modul ini menjadi satu sumber kebenaran (single source of truth) agar:
  - Level alert (normal | waspada | bahaya | offline)
  - Ambang batas parameter cuaca & kualitas air
  - Alasan peringatan & format pesan Telegram
selalu konsisten antara tampilan dashboard web dan notifikasi Telegram.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# Urutan tingkat keparahan untuk menentukan level tertinggi dari beberapa aturan.
SEVERITY_ORDER: dict[str, int] = {
    "normal": 0,
    "waspada": 1,
    "offline": 2,
    "bahaya": 3,
}

# Ambang batas standar awal (dapat disesuaikan di satu tempat ini).
DEFAULT_THRESHOLDS: dict[str, Any] = {
    # Kualitas air (AWQ)
    "do_waspada_min": 4.0,     # mg/L: DO < 4.0 -> waspada
    "do_bahaya_min": 2.0,      # mg/L: DO < 2.0 -> bahaya
    "ph_min": 6.5,             # pH < 6.5 atau > 8.5 -> waspada
    "ph_max": 8.5,
    "ph_bahaya_min": 5.5,      # pH < 5.5 atau > 9.5 -> bahaya
    "ph_bahaya_max": 9.5,
    "water_temp_waspada_max": 32.0,  # °C
    "water_temp_bahaya_max": 35.0,   # °C
    # Cuaca (AWS)
    "rain_rate_waspada_min": 10.0,   # mm/jam (hujan sedang-lebat)
    "rain_rate_bahaya_min": 25.0,    # mm/jam (hujan sangat lebat)
    "wind_speed_waspada_min": 10.0,  # m/s (~36 km/jam)
    "wind_speed_bahaya_min": 17.0,   # m/s (~61 km/jam)
    "fwi_waspada_min": 15.0,
    "fwi_bahaya_min": 30.0,
}


@dataclass(frozen=True)
class AlertEvaluation:
    station_code: str
    station_name: str
    level: str  # normal | waspada | bahaya | offline
    reasons: list[str] = field(default_factory=list)
    summary: str = ""
    telegram_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _pick_higher(current: str, candidate: str) -> str:
    if SEVERITY_ORDER.get(candidate, 0) > SEVERITY_ORDER.get(current, 0):
        return candidate
    return current


def _num(data: dict[str, Any], key: str) -> float | None:
    val = data.get(key)
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def evaluate_station_alert(
    station: dict[str, Any],
    reading_data: dict[str, Any] | None = None,
    *,
    daily_index: dict[str, float] | None = None,
    thresholds: dict[str, Any] | None = None,
) -> AlertEvaluation:
    """Evaluasi status satu stasiun dari metadata + pembacaan terakhir."""
    th = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    code = str(station.get("code", "UNKNOWN"))
    name = str(station.get("name") or code)
    st_type = str(station.get("type") or "").upper()
    status = str(station.get("status") or "").lower()
    notes = station.get("notes")
    data = reading_data or {}
    daily = daily_index or {}

    level = "normal"
    reasons: list[str] = []

    if status == "offline":
        level = _pick_higher(level, "offline")
        reasons.append("Stasiun offline (data terakhir > 60 menit lalu)")

    if isinstance(notes, str) and notes.strip():
        level = _pick_higher(level, "waspada")
        reasons.append(f"Catatan sensor: {notes.strip()}")

    if st_type == "AWQ":
        do_val = _num(data, "do")
        if do_val is not None:
            if do_val < th["do_bahaya_min"]:
                level = _pick_higher(level, "bahaya")
                reasons.append(f"DO kritis: {do_val:.2f} mg/L (< {th['do_bahaya_min']})")
            elif do_val < th["do_waspada_min"]:
                level = _pick_higher(level, "waspada")
                reasons.append(f"DO rendah: {do_val:.2f} mg/L (< {th['do_waspada_min']})")

        ph_val = _num(data, "ph")
        if ph_val is not None:
            if ph_val < th["ph_bahaya_min"] or ph_val > th["ph_bahaya_max"]:
                level = _pick_higher(level, "bahaya")
                reasons.append(f"pH ekstrem: {ph_val:.2f}")
            elif ph_val < th["ph_min"] or ph_val > th["ph_max"]:
                level = _pick_higher(level, "waspada")
                reasons.append(f"pH di luar normal ({th['ph_min']}-{th['ph_max']}): {ph_val:.2f}")

        wtemp = _num(data, "water_temperature")
        if wtemp is not None:
            if wtemp >= th["water_temp_bahaya_max"]:
                level = _pick_higher(level, "bahaya")
                reasons.append(f"Suhu air sangat tinggi: {wtemp:.1f} °C")
            elif wtemp >= th["water_temp_waspada_max"]:
                level = _pick_higher(level, "waspada")
                reasons.append(f"Suhu air tinggi: {wtemp:.1f} °C")

    elif st_type == "AWS":
        rain = _num(data, "rain_rate")
        if rain is not None:
            if rain >= th["rain_rate_bahaya_min"]:
                level = _pick_higher(level, "bahaya")
                reasons.append(f"Hujan sangat lebat: {rain:.1f} mm/jam")
            elif rain >= th["rain_rate_waspada_min"]:
                level = _pick_higher(level, "waspada")
                reasons.append(f"Hujan sedang-lebat: {rain:.1f} mm/jam")

        wind = _num(data, "wind_speed")
        if wind is not None:
            if wind >= th["wind_speed_bahaya_min"]:
                level = _pick_higher(level, "bahaya")
                reasons.append(f"Angin kencang berbahaya: {wind:.1f} m/s")
            elif wind >= th["wind_speed_waspada_min"]:
                level = _pick_higher(level, "waspada")
                reasons.append(f"Angin kencang: {wind:.1f} m/s")

        fwi = daily.get("fwi")
        if fwi is not None:
            if fwi >= th["fwi_bahaya_min"]:
                level = _pick_higher(level, "bahaya")
                reasons.append(f"FWI tinggi (risiko kebakaran): {fwi:.0f}")
            elif fwi >= th["fwi_waspada_min"]:
                level = _pick_higher(level, "waspada")
                reasons.append(f"FWI meningkat: {fwi:.0f}")

    if not reasons:
        summary = "Semua parameter terpantau normal."
    else:
        summary = "; ".join(reasons)

    telegram_text = format_telegram_alert(code, name, level, reasons, station.get("last_seen_utc"))
    return AlertEvaluation(
        station_code=code,
        station_name=name,
        level=level,
        reasons=reasons,
        summary=summary,
        telegram_text=telegram_text,
    )


def format_telegram_alert(
    code: str,
    name: str,
    level: str,
    reasons: list[str],
    last_seen_utc: str | None = None,
) -> str:
    """Format teks notifikasi Telegram agar identik dengan ringkasan di dashboard."""
    badge = level.upper()
    lines = [f"[{badge}] {code} — {name}"]
    if reasons:
        for reason in reasons:
            lines.append(f"• {reason}")
    else:
        lines.append("• Semua parameter terpantau normal.")
    if last_seen_utc:
        lines.append(f"Data terakhir (UTC): {last_seen_utc}")
    return "\n".join(lines)
