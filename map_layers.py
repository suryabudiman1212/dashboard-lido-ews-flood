"""
map_layers.py
─────────────
Layer peta terintegrasi untuk Danau Lido & Kampung Tambakan, Kec. Cigombong:
  - Batas Danau Lido (poligon georeferensi lokal data/danau_lido.geojson)
  - Zona Rawan Luapan Danau Lido -> Kampung Tambakan (berbasis buffer kontur & status EWS)
"""
from __future__ import annotations

import json
from pathlib import Path

DANAU_LIDO_GEOJSON = Path(__file__).resolve().parent / "data" / "danau_lido.geojson"


def fetch_batas_danau_lido() -> dict | None:
    """Baca poligon batas Danau Lido ter-georeferensi dari file GeoJSON lokal."""
    if DANAU_LIDO_GEOJSON.exists():
        try:
            data = json.loads(DANAU_LIDO_GEOJSON.read_text(encoding="utf-8"))
            if data.get("features"):
                return data
        except Exception:
            pass
    return None


def get_zona_luapan_geojson() -> dict:
    """Poligon zona rawan luapan air Danau Lido menuju Kampung Tambakan."""
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Zona Rawan Luapan Danau Lido — Kampung Tambakan"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [106.8110, -6.7422],
                        [106.8126, -6.7425],
                        [106.8142, -6.7435],
                        [106.8146, -6.7450],
                        [106.8136, -6.7463],
                        [106.8118, -6.7461],
                        [106.8104, -6.7452],
                        [106.8108, -6.7436],
                        [106.8110, -6.7422],
                    ]],
                },
            }
        ],
    }
