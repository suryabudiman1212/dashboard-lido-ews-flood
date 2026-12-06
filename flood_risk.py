"""
flood_risk.py
─────────────
Perhitungan Indeks Risiko Banjir Kampung Tambakan (Luapan Danau Lido, Cigombong).
Menggabungkan:
  1. Curah hujan aktual (AWS-LIDO-01 + OpenWeatherMap) terhadap persentil terbaru:
     P75 (20.4), P90 (46.475), P95 (71.9), P98 (90.12), P99 (95.2475)
  2. Akumulasi hujan 24 jam / H-1 (respon TMA terlihat 4-5 jam & H+1 setelah hujan ekstrem)
  3. Tinggi Muka Air (TMA / water_depth) & laju kenaikan TMA dari AWQ-LIDO-01
  4. Prakiraan hujan 3-24 jam ke depan (BMKG & Tomorrow.io)
"""
from __future__ import annotations

from typing import Any
from config import FLOOD_THRESHOLDS, RAINFALL_PERCENTILES


RISIKO_WEIGHTS = {
    "rain_now": 35,     # Intensitas hujan aktual (mm/jam) vs P75..P99
    "rain_24h": 20,     # Akumulasi hujan 24 jam / H-1 (lag respon H+1)
    "tma": 25,          # Tinggi Muka Air AWQ-1 (cm)
    "delta_tma": 10,    # Kenaikan TMA (cm) dalam periode pantau
    "forecast": 10,     # Potensi hujan prakiraan BMKG / Tomorrow.io
}


def classify_rain_percentile(rain_mm: float) -> dict[str, Any]:
    """Klasifikasikan curah hujan terhadap persentil riset terbaru Danau Lido."""
    if rain_mm >= RAINFALL_PERCENTILES["P99"]:
        return {"band": "> P99", "label": "Sangat Ekstrem (Pemicu Banjir)", "color": "#dc2626"}
    if rain_mm >= RAINFALL_PERCENTILES["P98"]:
        return {"band": "P98–P99", "label": "Ekstrem (SIAGA)", "color": "#ea580c"}
    if rain_mm >= RAINFALL_PERCENTILES["P95"]:
        return {"band": "P95–P98", "label": "Sangat Lebat (WASPADA)", "color": "#d97706"}
    if rain_mm >= RAINFALL_PERCENTILES["P90"]:
        return {"band": "P90–P95", "label": "Lebat", "color": "#0284c7"}
    if rain_mm >= RAINFALL_PERCENTILES["P75"]:
        return {"band": "P75–P90", "label": "Sedang–Lebat", "color": "#0d9488"}
    if rain_mm > 0:
        return {"band": "< P75", "label": "Hujan Ringan", "color": "#16a34a"}
    return {"band": "0 mm", "label": "Tidak Hujan", "color": "#64748b"}


def hitung_risiko_banjir(
    rain_now: float = 0.0,
    rain_24h: float = 0.0,
    tma_cm: float | None = None,
    delta_tma_cm: float = 0.0,
    forecast_rain_mm: float = 0.0,
) -> dict[str, Any]:
    """
    Hitung indeks risiko banjir Kampung Tambakan (0-100) akibat luapan Danau Lido.
    """
    th = FLOOD_THRESHOLDS

    # 1. Skor hujan aktual (dibandingkan dengan P99 = 95.2475 mm)
    s_rain_now = min(max(rain_now, 0.0) / th["rain_p99"], 1.0) * RISIKO_WEIGHTS["rain_now"]

    # 2. Skor akumulasi hujan 24 jam / H-1 (referensi 100 mm/hari)
    s_rain_24h = min(max(rain_24h, 0.0) / 100.0, 1.0) * RISIKO_WEIGHTS["rain_24h"]

    # 3. Skor TMA AWQ-1 (baseline normal ~550 cm, kritis 600-620 cm; jika water_depth lebih kecil, pakai relatif)
    if tma_cm is not None and tma_cm > 0:
        if tma_cm >= 300:  # Skala elevasi/TMA ~500-650 cm
            tma_ratio = max(tma_cm - 540.0, 0.0) / (th["tma_awas_cm"] - 540.0)
        else:  # Skala kedalaman sensor lokal (~150-300 cm)
            tma_ratio = max(tma_cm - 160.0, 0.0) / 80.0
        s_tma = min(tma_ratio, 1.0) * RISIKO_WEIGHTS["tma"]
    else:
        s_tma = 0.0

    # 4. Skor laju kenaikan TMA (delta cm)
    s_delta = min(max(delta_tma_cm, 0.0) / th["delta_tma_awas_cm"], 1.0) * RISIKO_WEIGHTS["delta_tma"]

    # 5. Skor prakiraan hujan ke depan (BMKG / Tomorrow.io)
    s_fc = min(max(forecast_rain_mm, 0.0) / th["rain_p95"], 1.0) * RISIKO_WEIGHTS["forecast"]

    indeks = round(min(s_rain_now + s_rain_24h + s_tma + s_delta + s_fc, 100.0), 1)

    # Penentuan level dasar dari indeks
    if indeks >= 75:
        level, warna, emoji = "AWAS", "#dc2626", "🔴"
    elif indeks >= 50:
        level, warna, emoji = "SIAGA", "#ea580c", "🟠"
    elif indeks >= 25:
        level, warna, emoji = "WASPADA", "#d97706", "🟡"
    else:
        level, warna, emoji = "NORMAL", "#16a34a", "🟢"

    # Override berbasis ambang persentil terbaru & TMA kritis
    triggers: list[str] = []
    if rain_now >= th["rain_p99"]:
        level, warna, emoji = "AWAS", "#dc2626", "🔴"
        indeks = max(indeks, 80.0)
        triggers.append(f"Curah hujan {rain_now:.1f} mm/jam melewati P99 ({th['rain_p99']} mm)")
    elif rain_now >= th["rain_p98"]:
        if level in ("NORMAL", "WASPADA"):
            level, warna, emoji = "SIAGA", "#ea580c", "🟠"
            indeks = max(indeks, 55.0)
        triggers.append(f"Curah hujan {rain_now:.1f} mm/jam melewati P98 ({th['rain_p98']} mm)")
    elif rain_now >= th["rain_p95"]:
        if level == "NORMAL":
            level, warna, emoji = "WASPADA", "#d97706", "🟡"
            indeks = max(indeks, 30.0)
        triggers.append(f"Curah hujan {rain_now:.1f} mm/jam melewati P95 ({th['rain_p95']} mm)")
    elif rain_now >= th["rain_p90"]:
        triggers.append(f"Hujan lebat {rain_now:.1f} mm/jam (>= P90 {th['rain_p90']} mm)")

    if tma_cm is not None and tma_cm >= th["tma_awas_cm"]:
        level, warna, emoji = "AWAS", "#dc2626", "🔴"
        indeks = max(indeks, 85.0)
        triggers.append(f"TMA AWQ-1 kritis {tma_cm:.1f} cm (>= {th['tma_awas_cm']} cm)")
    elif tma_cm is not None and tma_cm >= th["tma_siaga_cm"]:
        if level in ("NORMAL", "WASPADA"):
            level, warna, emoji = "SIAGA", "#ea580c", "🟠"
            indeks = max(indeks, 60.0)
        triggers.append(f"TMA AWQ-1 melewati ambang 600 cm ({tma_cm:.1f} cm)")

    if delta_tma_cm >= th["delta_tma_awas_cm"]:
        if level in ("NORMAL", "WASPADA"):
            level, warna, emoji = "SIAGA", "#ea580c", "🟠"
            indeks = max(indeks, 55.0)
        triggers.append(f"Kenaikan TMA cepat (+{delta_tma_cm:.1f} cm)")

    if not triggers:
        triggers.append("Curah hujan & TMA Danau Lido dalam batas normal.")

    return {
        "indeks": round(indeks, 1),
        "level": level,
        "warna": warna,
        "emoji": emoji,
        "percentile_info": classify_rain_percentile(rain_now),
        "triggers": triggers,
        "skor": {
            "rain_now": round(s_rain_now, 1),
            "rain_24h": round(s_rain_24h, 1),
            "tma": round(s_tma, 1),
            "delta_tma": round(s_delta, 1),
            "forecast": round(s_fc, 1),
        },
        "input": {
            "rain_now": round(rain_now, 2),
            "rain_24h": round(rain_24h, 2),
            "tma_cm": round(tma_cm, 2) if tma_cm is not None else None,
            "delta_tma_cm": round(delta_tma_cm, 2),
            "forecast_rain_mm": round(forecast_rain_mm, 2),
        },
    }
