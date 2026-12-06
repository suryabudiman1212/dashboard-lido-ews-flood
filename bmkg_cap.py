"""
bmkg_cap.py
───────────
Peringatan Dini BMKG berbasis Common Alerting Protocol (CAP)
untuk Kecamatan Cigombong, Kabupaten Bogor (kode 32/3201/320138).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

import requests

from config import KAB_CODE, KEC_CODE, PROV_CODE

CAP_BASE_URL = (
    f"https://raw.githubusercontent.com/infoBMKG/data-cap/main"
    f"/{PROV_CODE}/{KAB_CODE}/{KEC_CODE}.xml"
)

SEVERITY_MAP = {
    "Extreme": {"level": "AWAS", "color": "#dc2626", "emoji": "🔴"},
    "Severe": {"level": "SIAGA", "color": "#ea580c", "emoji": "🟠"},
    "Moderate": {"level": "WASPADA", "color": "#d97706", "emoji": "🟡"},
    "Minor": {"level": "RINGAN", "color": "#16a34a", "emoji": "🟢"},
    "Unknown": {"level": "INFO", "color": "#0284c7", "emoji": "🔵"},
}


def fetch_bmkg_cap() -> list[dict[str, Any]]:
    try:
        r = requests.get(CAP_BASE_URL, timeout=10)
        if r.status_code == 404 or r.status_code != 200:
            return []
        text = r.text.strip()
        if len(text) < 50:
            return []
        root = ET.fromstring(text)
        ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""

        def findtext(el: ET.Element, tag: str, default: str = "") -> str:
            node = el.find(f"{ns}{tag}")
            return node.text.strip() if node is not None and node.text else default

        alerts_el = [root] if root.tag.endswith("alert") else root.findall(f"{ns}alert")
        alerts: list[dict[str, Any]] = []
        for al in alerts_el:
            info = al.find(f"{ns}info")
            if info is None:
                continue
            severity = findtext(info, "severity", "Unknown")
            sev_meta = SEVERITY_MAP.get(severity, SEVERITY_MAP["Unknown"])
            alerts.append({
                "event": findtext(info, "event", "Peringatan Dini Cuaca"),
                "headline": findtext(info, "headline", ""),
                "description": findtext(info, "description", ""),
                "instruction": findtext(info, "instruction", ""),
                "severity": severity,
                "level": sev_meta["level"],
                "color": sev_meta["color"],
                "emoji": sev_meta["emoji"],
                "expires": findtext(info, "expires", ""),
            })
        return alerts
    except Exception:
        return []
