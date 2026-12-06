"""
app.py
──────
Dashboard & Early Warning System (EWS) Banjir Kampung Tambakan — Danau Lido, Cigombong.
Menggabungkan:
  - Peletakkan & struktur dashboard dari Dashboard Petir Dramaga
  - Tema visual cerah/bersih (light hydro-meteorology UI, tidak monoton gelap)
  - Data real-time AWS-LIDO-01 & AWQ-LIDO-01 (TMA / water_depth) via Supabase / LIDO API
  - Fusi cuaca: AWS-LIDO-01 + OpenWeatherMap + BMKG Prakiraan + Tomorrow.io
  - Data historis NASA CHIRPS + ambang batas persentil terbaru (P75–P99)
  - Peta interaktif Dash-Leaflet + layer InaRisk BNPB + BIG
  - Bot Telegram interaktif & notifikasi peringatan dini otomatis
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import dash
import dash_leaflet as dl
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, dcc, html
from flask import jsonify, request

from api_health import check_all_apis
from bmkg_cap import fetch_bmkg_cap
from chirps_db import load_chirps_historical
from config import (
    ADM4_CODE,
    FLOOD_THRESHOLDS,
    LAT,
    LON,
    LOCATION_NAME,
    RAINFALL_PERCENTILES,
    STATIONS_META,
    WIB,
    get_telegram_token,
)
from flood_risk import hitung_risiko_banjir
from lido_stations import get_aws_historical_rainfall, get_stations_snapshot
from map_layers import get_zona_luapan_geojson
from micromet_db import load_micromet_historical
from telegram_service import (
    format_flood_alert,
    handle_telegram_command,
    send_telegram_message,
    test_bot_connection,
)
from weather_fusion import (
    fetch_bmkg_prakiraan,
    fetch_openweathermap,
    fetch_tomorrow_io,
    fuse_weather_sources,
)

# ─── INISIALISASI APP ─────────────────────────────────────────────────────────
app = dash.Dash(
    __name__,
    title="EWS Banjir Kampung Tambakan — Danau Lido, Cigombong",
    meta_tags=[{"name": "viewport", "content": "width=device-width, initial-scale=1.0"}],
    external_stylesheets=[
        "https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css",
    ],
)
server = app.server

_CHIRPS_CACHE: tuple[pd.DataFrame, str] | None = None
_MICROMET_CACHE: tuple[pd.DataFrame, str] | None = None


def _get_chirps() -> tuple[pd.DataFrame, str]:
    global _CHIRPS_CACHE
    if _CHIRPS_CACHE is None:
        _CHIRPS_CACHE = load_chirps_historical()
    return _CHIRPS_CACHE


def _get_micromet() -> tuple[pd.DataFrame, str]:
    global _MICROMET_CACHE
    if _MICROMET_CACHE is None:
        _MICROMET_CACHE = load_micromet_historical()
    return _MICROMET_CACHE


def _basemap_btn_style(active: bool = False) -> dict[str, str]:
    if active:
        return {
            "background": "#0284c7",
            "color": "#ffffff",
            "border": "1px solid #0284c7",
            "borderRadius": "8px",
            "padding": "5px 10px",
            "fontSize": "11.5px",
            "fontWeight": "600",
            "cursor": "pointer",
        }
    return {
        "background": "#f8fafc",
        "color": "#475569",
        "border": "1px solid #cbd5e1",
        "borderRadius": "8px",
        "padding": "5px 10px",
        "fontSize": "11.5px",
        "fontWeight": "600",
        "cursor": "pointer",
    }


def _layer_btn_style(color: str, active: bool = True) -> dict[str, str]:
    if active:
        return {
            "background": "#ffffff",
            "color": "#0f172a",
            "border": f"1.5px solid {color}",
            "borderRadius": "999px",
            "padding": "5px 12px",
            "fontSize": "11.5px",
            "fontWeight": "600",
            "cursor": "pointer",
            "display": "inline-flex",
            "alignItems": "center",
            "gap": "6px",
            "boxShadow": "0 2px 6px rgba(15,23,42,0.06)",
        }
    return {
        "background": "#f8fafc",
        "color": "#64748b",
        "border": "1px solid #cbd5e1",
        "borderRadius": "999px",
        "padding": "5px 12px",
        "fontSize": "11.5px",
        "fontWeight": "500",
        "cursor": "pointer",
        "display": "inline-flex",
        "alignItems": "center",
        "gap": "6px",
    }


# ─── LAYOUT UTAMA (PELETAKKAN SAMA DENGAN DASHBOARD PETIR DRAMAGA) ──────────
app.layout = html.Div([
    # Intervals & Stores
    dcc.Interval(id="interval-clock", interval=1_000, n_intervals=0),
    dcc.Interval(id="interval-live", interval=300_000, n_intervals=0),      # 5 menit
    dcc.Interval(id="interval-forecast", interval=1_800_000, n_intervals=0), # 30 menit
    dcc.Interval(id="interval-health", interval=300_000, n_intervals=0),    # 5 menit
    dcc.Interval(id="interval-cap", interval=1_800_000, n_intervals=0),      # 30 menit

    dcc.Store(id="store-stations"),
    dcc.Store(id="store-owm"),
    dcc.Store(id="store-bmkg"),
    dcc.Store(id="store-tomorrow"),
    dcc.Store(id="store-fused"),
    dcc.Store(id="store-risiko"),
    dcc.Store(id="store-health"),
    dcc.Store(id="store-cap"),
    dcc.Store(id="store-alert-state", data={"last_level": "NORMAL"}),

    # ── HEADER ────────────────────────────────────────────────────────────────
    html.Div([
        html.Div([
            html.Div([
                html.Div(
                    html.I(className="fa fa-water", style={"fontSize": "20px", "color": "#0284c7"}),
                    style={
                        "width": "44px", "height": "44px", "borderRadius": "12px",
                        "background": "linear-gradient(135deg, #e0f2fe, #bae6fd)",
                        "border": "1px solid #7dd3fc",
                        "display": "flex", "alignItems": "center", "justifyContent": "center",
                        "flexShrink": "0",
                    },
                ),
                html.Div([
                    html.Div([
                        html.H1(
                            "Dashboard EWS Banjir Kampung Tambakan — Danau Lido",
                            style={"margin": "0", "fontSize": "20px", "fontWeight": "800", "color": "#0f172a", "letterSpacing": "-0.02em"},
                        ),
                        html.Span([
                            html.Span(className="live-dot", style={"marginRight": "6px"}),
                            "LIVE",
                        ], style={
                            "display": "inline-flex", "alignItems": "center",
                            "fontSize": "10.5px", "fontWeight": "700", "letterSpacing": "0.06em",
                            "color": "#15803d", "background": "#dcfce7",
                            "border": "1px solid #86efac", "borderRadius": "999px",
                            "padding": "2px 10px",
                        }),
                    ], style={"display": "flex", "alignItems": "center", "gap": "10px", "flexWrap": "wrap"}),
                    html.P(
                        f"📍 {LOCATION_NAME} · Kode Wilayah {ADM4_CODE} · {LAT:.4f}°, {LON:.4f}°",
                        style={"margin": "3px 0 0", "fontSize": "12px", "color": "#64748b"},
                    ),
                ]),
            ], style={"display": "flex", "alignItems": "center", "gap": "14px"}),

            html.Div([
                html.Div(id="header-datetime", style={"fontSize": "13.5px", "color": "#475569", "fontWeight": "600", "textAlign": "right"}),
                html.Div(id="header-alert-badge", style={"marginTop": "4px", "textAlign": "right"}),
            ]),
        ], className="responsive-header", style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "maxWidth": "1600px", "margin": "0 auto"}),
    ], className="lido-header"),

    # ── BANNER PERINGATAN BMKG CAP ────────────────────────────────────────────
    html.Div(id="bmkg-cap-banner", style={"maxWidth": "1600px", "margin": "14px auto 0", "padding": "0 24px"}),

    # ── MAIN CONTENT ──────────────────────────────────────────────────────────
    html.Div([

        # ── ROW 1: CUACA TERPADU + AWQ-1 TMA & PETA (Berdampingan) ────────────
        html.Div([
            # Panel Kiri: Cuaca Terpadu & Monitoring AWQ-1
            html.Div([
                html.Div([
                    html.Div([
                        html.Div("🌦️", style={
                            "width": "36px", "height": "36px", "borderRadius": "10px",
                            "background": "#e0f2fe", "border": "1px solid #bae6fd",
                            "display": "flex", "alignItems": "center", "justifyContent": "center", "fontSize": "17px",
                        }),
                        html.Div([
                            html.Div("Cuaca Terpadu & Tinggi Muka Air (AWQ-1)", style={"fontSize": "16px", "fontWeight": "700", "color": "#0f172a"}),
                            html.Div("AWS-LIDO-01 · AWQ-LIDO-01 · OpenWeatherMap · BMKG · Tomorrow.io", style={"fontSize": "11.5px", "color": "#64748b"}),
                        ]),
                    ], style={"display": "flex", "alignItems": "center", "gap": "12px"}),
                    html.Div(id="fusion-sources-badge", style={"marginLeft": "auto"}),
                ], style={"display": "flex", "alignItems": "center", "justifyContent": "space-between", "marginBottom": "18px", "flexWrap": "wrap", "gap": "10px"}),

                # Grid 4 KPI Utama
                html.Div([
                    html.Div([
                        html.Div("🌡️ Suhu Udara", style={"fontSize": "11.5px", "color": "#64748b", "fontWeight": "600", "marginBottom": "6px"}),
                        html.Div([
                            html.Span(id="fused-temp", className="metric-value", style={"fontSize": "25px", "fontWeight": "800", "color": "#0f172a"}),
                            html.Span(" °C", style={"fontSize": "12px", "color": "#64748b"}),
                        ]),
                    ], className="metric-tile", style={"borderTop": "3px solid #f97316"}),

                    html.Div([
                        html.Div("💧 Kelembaban", style={"fontSize": "11.5px", "color": "#64748b", "fontWeight": "600", "marginBottom": "6px"}),
                        html.Div([
                            html.Span(id="fused-humidity", className="metric-value", style={"fontSize": "25px", "fontWeight": "800", "color": "#0f172a"}),
                            html.Span(" %", style={"fontSize": "12px", "color": "#64748b"}),
                        ]),
                    ], className="metric-tile", style={"borderTop": "3px solid #0ea5e9"}),

                    html.Div([
                        html.Div("🌧️ Curah Hujan", style={"fontSize": "11.5px", "color": "#64748b", "fontWeight": "600", "marginBottom": "6px"}),
                        html.Div([
                            html.Span(id="fused-rain", className="metric-value", style={"fontSize": "25px", "fontWeight": "800", "color": "#0f172a"}),
                            html.Span(" mm/jam", style={"fontSize": "12px", "color": "#64748b"}),
                        ]),
                        html.Div(id="rain-percentile-tag", style={"marginTop": "4px"}),
                    ], className="metric-tile", style={"borderTop": "3px solid #0284c7"}),

                    html.Div([
                        html.Div("🌊 TMA AWQ-1", style={"fontSize": "11.5px", "color": "#64748b", "fontWeight": "600", "marginBottom": "6px"}),
                        html.Div([
                            html.Span(id="awq-tma-val", className="metric-value", style={"fontSize": "25px", "fontWeight": "800", "color": "#0f172a"}),
                            html.Span(" cm", style={"fontSize": "12px", "color": "#64748b"}),
                        ]),
                        html.Div(id="awq-tma-delta", style={"fontSize": "11px", "color": "#475569", "marginTop": "4px"}),
                    ], className="metric-tile", style={"borderTop": "3px solid #0d9488"}),
                ], className="responsive-grid-4", style={"display": "grid", "gridTemplateColumns": "repeat(4, 1fr)", "gap": "12px", "marginBottom": "14px"}),

                # Grid 4 KPI Sekunder
                html.Div([
                    html.Div([
                        html.Div("💨 Kec. Angin", style={"fontSize": "11.5px", "color": "#64748b", "fontWeight": "600", "marginBottom": "4px"}),
                        html.Div([
                            html.Span(id="fused-wind", className="metric-value", style={"fontSize": "20px", "fontWeight": "700", "color": "#0f172a"}),
                            html.Span(" m/s", style={"fontSize": "11.5px", "color": "#64748b"}),
                        ]),
                    ], className="metric-tile"),

                    html.Div([
                        html.Div("🔵 Tekanan Udara", style={"fontSize": "11.5px", "color": "#64748b", "fontWeight": "600", "marginBottom": "4px"}),
                        html.Div([
                            html.Span(id="fused-pressure", className="metric-value", style={"fontSize": "20px", "fontWeight": "700", "color": "#0f172a"}),
                            html.Span(" hPa", style={"fontSize": "11.5px", "color": "#64748b"}),
                        ]),
                    ], className="metric-tile"),

                    html.Div([
                        html.Div("⏱️ Prakiraan 6 Jam (Tomorrow.io)", style={"fontSize": "11.5px", "color": "#64748b", "fontWeight": "600", "marginBottom": "4px"}),
                        html.Div([
                            html.Span(id="tmrw-6h-rain", className="metric-value", style={"fontSize": "20px", "fontWeight": "700", "color": "#0284c7"}),
                            html.Span(" mm", style={"fontSize": "11.5px", "color": "#64748b"}),
                        ]),
                    ], className="metric-tile"),

                    html.Div([
                        html.Div("📡 Kondisi BMKG", style={"fontSize": "11.5px", "color": "#64748b", "fontWeight": "600", "marginBottom": "4px"}),
                        html.Div(id="fused-bmkg-desc", style={"fontSize": "14px", "fontWeight": "700", "color": "#0284c7", "lineHeight": "1.35"}),
                    ], className="metric-tile"),
                ], className="responsive-grid-4", style={"display": "grid", "gridTemplateColumns": "repeat(4, 1fr)", "gap": "12px", "marginBottom": "16px"}),

                # Strip Verifikasi OWM vs AWS & Kualitas Air AWQ-1
                html.Div([
                    html.Div([
                        html.Div([
                            html.Span("✅ Verifikasi OWM vs AWS-LIDO-01", style={"fontSize": "11.5px", "color": "#475569", "fontWeight": "700"}),
                            html.Button("ⓘ", id="btn-verif-info", n_clicks=0, title="Klik untuk info verifikasi OWM vs AWS", style={
                                "marginLeft": "6px", "width": "20px", "height": "20px", "borderRadius": "999px",
                                "border": "1px solid #cbd5e1", "background": "#ffffff", "color": "#475569",
                                "fontSize": "11px", "fontWeight": "700", "cursor": "pointer", "padding": "0",
                                "display": "inline-flex", "alignItems": "center", "justifyContent": "center",
                            }),
                        ], style={"display": "flex", "alignItems": "center", "marginBottom": "8px"}),
                        html.Div(id="owm-aws-verification"),
                    ], className="sub-strip"),
                    html.Div([
                        html.Div([
                            html.Span("🧪 Kualitas Air AWQ-1 (Danau Lido)", style={"fontSize": "11.5px", "color": "#475569", "fontWeight": "700"}),
                            html.Button("ⓘ", id="btn-wq-info", n_clicks=0, title="Klik untuk info parameter kualitas air AWQ-1", style={
                                "marginLeft": "6px", "width": "20px", "height": "20px", "borderRadius": "999px",
                                "border": "1px solid #cbd5e1", "background": "#ffffff", "color": "#475569",
                                "fontSize": "11px", "fontWeight": "700", "cursor": "pointer", "padding": "0",
                                "display": "inline-flex", "alignItems": "center", "justifyContent": "center",
                            }),
                        ], style={"display": "flex", "alignItems": "center", "marginBottom": "8px"}),
                        html.Div(id="awq-water-quality"),
                    ], className="sub-strip"),
                ], style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(260px, 1fr))", "gap": "12px"}),

                # Modal Info Verifikasi OWM vs AWS
                html.Div(
                    id="modal-verif-info",
                    style={"display": "none"},
                    children=[
                        html.Div([
                            html.Div([
                                html.Div([
                                    html.H3("Informasi Verifikasi OpenWeatherMap vs AWS-LIDO-01", style={"margin": "0", "fontSize": "16px", "fontWeight": "800", "color": "#0f172a"}),
                                    html.Button("✕", id="btn-close-verif-info", n_clicks=0, style={"background": "transparent", "border": "none", "fontSize": "18px", "color": "#64748b", "cursor": "pointer"}),
                                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "10px"}),
                                html.P(
                                    "Sistem membandingkan data cuaca global OpenWeatherMap (OWM) dengan sensor lapangan AWS-LIDO-01 di Danau Lido untuk memastikan akurasi kondisi lokal.",
                                    style={"fontSize": "13px", "color": "#475569", "lineHeight": "1.55", "margin": "0 0 12px"},
                                ),
                                html.Table([
                                    html.Thead(html.Tr([
                                        html.Th("Status Verifikasi", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                        html.Th("Selisih Suhu (|ΔT|)", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                        html.Th("Arti", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    ])),
                                    html.Tbody([
                                        html.Tr([
                                            html.Td(html.B("Terverifikasi Akurat"), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px", "color": "#15803d"}),
                                            html.Td("≤ 1.5 °C", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("Data OWM selaras dengan sensor AWS di Danau Lido.", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        ]),
                                        html.Tr([
                                            html.Td(html.B("Selisih Wajar (Mikroklimat)"), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px", "color": "#b45309"}),
                                            html.Td("1.6 – 3.0 °C", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("Perbedaan normal akibat elevasi/mikroklimat lembah Lido.", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        ]),
                                        html.Tr([
                                            html.Td(html.B("Deviasi Signifikan"), style={"padding": "8px 10px", "fontSize": "12px", "color": "#c2410c"}),
                                            html.Td("> 3.0 °C", style={"padding": "8px 10px", "fontSize": "12px"}),
                                            html.Td("Kondisi lokal berbeda jauh; fusi memberi bobot utama ke AWS-LIDO-01 (45–50%).", style={"padding": "8px 10px", "fontSize": "12px"}),
                                        ]),
                                    ]),
                                ], style={"width": "100%", "borderCollapse": "collapse"}),
                            ], style={"background": "#ffffff", "borderRadius": "16px", "padding": "22px 26px", "maxWidth": "680px", "width": "92%", "boxShadow": "0 20px 50px rgba(15,23,42,0.22)", "border": "1px solid #e2e8f0"}),
                        ], style={"position": "fixed", "inset": "0", "background": "rgba(15, 23, 42, 0.45)", "backdropFilter": "blur(3px)", "zIndex": "2000", "display": "flex", "alignItems": "center", "justifyContent": "center"}),
                    ],
                ),

                # Modal Info Kualitas Air AWQ-1
                html.Div(
                    id="modal-wq-info",
                    style={"display": "none"},
                    children=[
                        html.Div([
                            html.Div([
                                html.Div([
                                    html.H3("Informasi Parameter Kualitas Air AWQ-1", style={"margin": "0", "fontSize": "16px", "fontWeight": "800", "color": "#0f172a"}),
                                    html.Button("✕", id="btn-close-wq-info", n_clicks=0, style={"background": "transparent", "border": "none", "fontSize": "18px", "color": "#64748b", "cursor": "pointer"}),
                                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "10px"}),
                                html.P(
                                    "Parameter kualitas air diukur oleh stasiun AWQ-LIDO-01 di Danau Lido sebagai konteks kondisi perairan.",
                                    style={"fontSize": "13px", "color": "#475569", "lineHeight": "1.55", "margin": "0 0 12px"},
                                ),
                                html.Table([
                                    html.Thead(html.Tr([
                                        html.Th("Parameter", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                        html.Th("Batas Normal", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                        html.Th("Keterangan", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    ])),
                                    html.Tbody([
                                        html.Tr([
                                            html.Td(html.B("Suhu Air"), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("< 32 °C", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("Suhu permukaan perairan Danau Lido.", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        ]),
                                        html.Tr([
                                            html.Td(html.B("pH"), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("6.5 – 8.5", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("Tingkat keasaman air (< 6.5 asam, > 8.5 basa).", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        ]),
                                        html.Tr([
                                            html.Td(html.B("DO (Oksigen Terlarut)"), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("≥ 4.0 mg/L", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("DO < 2.0 mg/L menandakan kondisi kritis bagi biota air.", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        ]),
                                        html.Tr([
                                            html.Td(html.B("EC (Konduktivitas)"), style={"padding": "8px 10px", "fontSize": "12px"}),
                                            html.Td("µS/cm", style={"padding": "8px 10px", "fontSize": "12px"}),
                                            html.Td("Menggambarkan jumlah ion/padatan terlarut di air danau.", style={"padding": "8px 10px", "fontSize": "12px"}),
                                        ]),
                                    ]),
                                ], style={"width": "100%", "borderCollapse": "collapse"}),
                            ], style={"background": "#ffffff", "borderRadius": "16px", "padding": "22px 26px", "maxWidth": "680px", "width": "92%", "boxShadow": "0 20px 50px rgba(15,23,42,0.22)", "border": "1px solid #e2e8f0"}),
                        ], style={"position": "fixed", "inset": "0", "background": "rgba(15, 23, 42, 0.45)", "backdropFilter": "blur(3px)", "zIndex": "2000", "display": "flex", "alignItems": "center", "justifyContent": "center"}),
                    ],
                ),
            ], className="lido-card", style={"flex": "1.15", "minWidth": "380px"}),

            # Panel Kanan: Peta Risiko Banjir & Stasiun Danau Lido
            html.Div([
                html.Div([
                    html.Div([
                        html.Div("🗺️", style={
                            "width": "36px", "height": "36px", "borderRadius": "10px",
                            "background": "#fef3c7", "border": "1px solid #fde68a",
                            "display": "flex", "alignItems": "center", "justifyContent": "center", "fontSize": "17px",
                        }),
                        html.Div([
                            html.H3("Peta Risiko Banjir & Stasiun Lido", style={"color": "#0f172a", "margin": "0", "fontSize": "16px", "fontWeight": "700"}),
                            html.Div("Danau Lido · Kampung Tambakan · Stasiun AWS & AWQ-1", style={"fontSize": "11px", "color": "#64748b"}),
                        ]),
                    ], style={"display": "flex", "alignItems": "center", "gap": "12px"}),

                    html.Div([
                        html.Button("🛰️ Hybrid", id="btn-basemap-sat", n_clicks=0, style=_basemap_btn_style(True)),
                        html.Button("🌍 Satelit", id="btn-basemap-osm", n_clicks=0, style=_basemap_btn_style(False)),
                        html.Button("🏔️ Terrain", id="btn-basemap-topo", n_clicks=0, style=_basemap_btn_style(False)),
                    ], style={"display": "flex", "gap": "6px", "flexWrap": "wrap"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "12px", "flexWrap": "wrap", "gap": "10px"}),

                html.Div([
                    html.Button([html.Span("●", style={"color": "#0284c7", "fontSize": "10px"}), "Zona Rawan Luapan"], id="btn-layer-banjir", n_clicks=1, style=_layer_btn_style("#0284c7", True)),
                    html.Button([html.Span("●", style={"color": "#dc2626", "fontSize": "10px"}), "Kampung Tambakan"], id="btn-layer-tambakan", n_clicks=1, style=_layer_btn_style("#dc2626", True)),
                ], style={"display": "flex", "gap": "7px", "flexWrap": "wrap", "marginBottom": "12px"}),

                html.Div([
                    dl.Map([
                        dl.TileLayer(
                            id="basemap-tile",
                            url="https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}",
                            attribution="© Google Maps Satellite",
                        ),
                        dl.LayerGroup(id="layer-banjir"),
                        dl.LayerGroup(id="layer-tambakan"),
                        dl.CircleMarker(
                            center=[STATIONS_META["AWS-LIDO-01"]["lat"], STATIONS_META["AWS-LIDO-01"]["lon"]],
                            radius=8, color="#ffffff", weight=2, fillColor="#0284c7", fillOpacity=1.0,
                            children=[dl.Tooltip("📡 AWS-LIDO-01 (Cuaca Lokal Danau Lido)")],
                        ),
                        dl.CircleMarker(
                            center=[STATIONS_META["AWQ-LIDO-01"]["lat"], STATIONS_META["AWQ-LIDO-01"]["lon"]],
                            radius=8, color="#ffffff", weight=2, fillColor="#0d9488", fillOpacity=1.0,
                            children=[dl.Tooltip("🌊 AWQ-LIDO-01 (Sensor TMA & Kualitas Air)")],
                        ),
                    ], center=[LAT - 0.002, LON - 0.001], zoom=15, style={"height": "370px", "width": "100%"}, id="main-map"),
                ], className="map-wrapper"),
            ], className="lido-card", style={"flex": "1", "minWidth": "380px", "display": "flex", "flexDirection": "column"}),
        ], className="responsive-flex-row", style={"display": "flex", "gap": "20px", "marginBottom": "20px", "flexWrap": "wrap"}),

        # ── ROW 2: PRAKIRAAN HARIAN & MONITORING TMA AWQ-1 ────────────────────
        html.Div([
            html.Div([
                html.Div([
                    html.Div([
                        html.H3("📅 Prakiraan Cuaca Lokal & Hiperlokal", style={"color": "#0f172a", "margin": "0", "fontSize": "15.5px", "fontWeight": "700"}),
                        html.Button(
                            "ⓘ",
                            id="btn-forecast-info",
                            n_clicks=0,
                            title="Klik untuk melihat sumber data BMKG & Tomorrow.io",
                            style={
                                "marginLeft": "8px", "width": "22px", "height": "22px", "borderRadius": "999px",
                                "border": "1px solid #cbd5e1", "background": "#f8fafc", "color": "#475569",
                                "fontSize": "12px", "fontWeight": "700", "cursor": "pointer", "padding": "0",
                                "display": "inline-flex", "alignItems": "center", "justifyContent": "center",
                            },
                        ),
                    ], style={"display": "flex", "alignItems": "center"}),
                    html.Span("BMKG Cigombong · Tomorrow.io", style={
                        "fontSize": "11px", "color": "#0369a1", "background": "#e0f2fe",
                        "border": "1px solid #bae6fd", "borderRadius": "999px", "padding": "3px 10px", "fontWeight": "600",
                    }),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "12px"}),
                dcc.Graph(id="chart-forecast", config={"displayModeBar": False}, style={"height": "250px"}),

                # Pop-up Modal Informasi Sumber Prakiraan Cuaca
                html.Div(
                    id="modal-forecast-info",
                    style={"display": "none"},
                    children=[
                        html.Div([
                            html.Div([
                                html.Div([
                                    html.H3("Informasi Sumber Prakiraan Cuaca", style={"margin": "0", "fontSize": "16px", "fontWeight": "800", "color": "#0f172a"}),
                                    html.Button("✕", id="btn-close-forecast-info", n_clicks=0, style={
                                        "background": "transparent", "border": "none", "fontSize": "18px",
                                        "color": "#64748b", "cursor": "pointer", "padding": "4px 8px",
                                    }),
                                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "10px"}),

                                html.P(
                                    "Grafik ini menggabungkan prakiraan cuaca resmi tingkat desa dari BMKG dan prakiraan hiperlokal dari Tomorrow.io untuk area Danau Lido & Kampung Tambakan.",
                                    style={"fontSize": "13px", "color": "#475569", "lineHeight": "1.55", "margin": "0 0 12px"},
                                ),

                                html.Table([
                                    html.Thead(html.Tr([
                                        html.Th("Sumber", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                        html.Th("Wilayah / API", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                        html.Th("Peran di Grafik", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    ])),
                                    html.Tbody([
                                        html.Tr([
                                            html.Td(html.B("BMKG"), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px", "color": "#0284c7"}),
                                            html.Td("Desa Watesjaya, Kec. Cigombong (adm4: 32.01.38.2002)", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("Prioritas utama untuk 3 hari pertama (curah hujan harian, suhu maks, kondisi cuaca).", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        ]),
                                        html.Tr([
                                            html.Td(html.B("Tomorrow.io"), style={"padding": "8px 10px", "fontSize": "12px", "color": "#0d9488"}),
                                            html.Td("Koordinat Danau Lido (-6.7419, 106.8117)", style={"padding": "8px 10px", "fontSize": "12px"}),
                                            html.Td("Melengkapi tanggal di luar cakupan 3 hari BMKG hingga 6–7 hari ke depan.", style={"padding": "8px 10px", "fontSize": "12px"}),
                                        ]),
                                    ]),
                                ], style={"width": "100%", "borderCollapse": "collapse", "marginBottom": "10px"}),

                                html.Div(
                                    "Tips: Arahkan kursor ke batang grafik untuk melihat sumber & kondisi cuaca tiap tanggal.",
                                    style={"fontSize": "11.5px", "color": "#64748b"},
                                ),
                            ], style={
                                "background": "#ffffff", "borderRadius": "16px", "padding": "22px 26px",
                                "maxWidth": "700px", "width": "92%", "boxShadow": "0 20px 50px rgba(15,23,42,0.22)",
                                "border": "1px solid #e2e8f0",
                            }),
                        ], style={
                            "position": "fixed", "inset": "0", "background": "rgba(15, 23, 42, 0.45)",
                            "backdropFilter": "blur(3px)", "zIndex": "2000",
                            "display": "flex", "alignItems": "center", "justifyContent": "center",
                        }),
                    ],
                ),
            ], className="lido-card", style={"flex": "1.3", "minWidth": "380px"}),

            html.Div([
                html.Div([
                    html.Div([
                        html.H3("🌊 Respon Tinggi Muka Air (AWQ-1) vs Curah Hujan", style={"color": "#0f172a", "margin": "0", "fontSize": "15.5px", "fontWeight": "700"}),
                        html.Button(
                            "ⓘ",
                            id="btn-tma-info",
                            n_clicks=0,
                            title="Klik untuk melihat standar ambang TMA & lag respon hujan",
                            style={
                                "marginLeft": "8px", "width": "22px", "height": "22px", "borderRadius": "999px",
                                "border": "1px solid #cbd5e1", "background": "#f8fafc", "color": "#475569",
                                "fontSize": "12px", "fontWeight": "700", "cursor": "pointer", "padding": "0",
                                "display": "inline-flex", "alignItems": "center", "justifyContent": "center",
                            },
                        ),
                    ], style={"display": "flex", "alignItems": "center"}),
                    html.Span("Lag Respon 4–5 Jam & H+1", style={
                        "fontSize": "11px", "color": "#0f766e", "background": "#ccfbf1",
                        "border": "1px solid #99f6e4", "borderRadius": "999px", "padding": "3px 10px", "fontWeight": "600",
                    }),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "12px"}),
                dcc.Graph(id="chart-tma-rain", config={"displayModeBar": False}, style={"height": "250px"}),

                # Pop-up Modal Informasi Respon TMA & Ambang Kritis
                html.Div(
                    id="modal-tma-info",
                    style={"display": "none"},
                    children=[
                        html.Div([
                            html.Div([
                                html.Div([
                                    html.H3("Informasi Tinggi Muka Air (TMA) & Respon Hujan", style={"margin": "0", "fontSize": "16px", "fontWeight": "800", "color": "#0f172a"}),
                                    html.Button("✕", id="btn-close-tma-info", n_clicks=0, style={
                                        "background": "transparent", "border": "none", "fontSize": "18px",
                                        "color": "#64748b", "cursor": "pointer", "padding": "4px 8px",
                                    }),
                                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "10px"}),

                                html.P(
                                    "Grafik ini membandingkan tinggi muka air Danau Lido dari sensor AWQ-LIDO-01 (sumbu kiri, cm) "
                                    "terhadap intensitas hujan dari AWS-LIDO-01 (sumbu kanan, mm/jam). Berdasarkan riset Danau Lido, "
                                    "kenaikan TMA mulai terlihat 4–5 jam setelah hujan lebat dan mencapai puncaknya pada H+1.",
                                    style={"fontSize": "13px", "color": "#475569", "lineHeight": "1.55", "margin": "0 0 12px"},
                                ),

                                html.Table([
                                    html.Thead(html.Tr([
                                        html.Th("Garis / Level", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                        html.Th("Ambang TMA (cm)", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                        html.Th("Keterangan", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    ])),
                                    html.Tbody([
                                        html.Tr([
                                            html.Td(html.B("Normal"), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px", "color": "#15803d"}),
                                            html.Td("< 580 cm", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("Permukaan air danau dalam batas aman.", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        ]),
                                        html.Tr([
                                            html.Td(html.B("Waspada"), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px", "color": "#b45309"}),
                                            html.Td("580 – 599 cm", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("Muka air meningkat; pantau tren 4–5 jam ke depan.", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        ]),
                                        html.Tr([
                                            html.Td(html.B("Siaga (Garis Oranye)"), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px", "color": "#ea580c"}),
                                            html.Td("≥ 600 cm", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                            html.Td("Ambang batas kritis Danau Lido (sesuai grafik riset).", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        ]),
                                        html.Tr([
                                            html.Td(html.B("Awas (Garis Merah)"), style={"padding": "8px 10px", "fontSize": "12px", "color": "#dc2626"}),
                                            html.Td("≥ 620 cm", style={"padding": "8px 10px", "fontSize": "12px"}),
                                            html.Td("Risiko tinggi luapan air ke Kampung Tambakan.", style={"padding": "8px 10px", "fontSize": "12px"}),
                                        ]),
                                    ]),
                                ], style={"width": "100%", "borderCollapse": "collapse", "marginBottom": "10px"}),

                                html.Div(
                                    "Catatan: Jika AWQ-1 sedang offline, grafik tetap menampilkan data terakhir yang tersimpan di Supabase.",
                                    style={"fontSize": "11.5px", "color": "#64748b"},
                                ),
                            ], style={
                                "background": "#ffffff", "borderRadius": "16px", "padding": "22px 26px",
                                "maxWidth": "700px", "width": "92%", "boxShadow": "0 20px 50px rgba(15,23,42,0.22)",
                                "border": "1px solid #e2e8f0",
                            }),
                        ], style={
                            "position": "fixed", "inset": "0", "background": "rgba(15, 23, 42, 0.45)",
                            "backdropFilter": "blur(3px)", "zIndex": "2000",
                            "display": "flex", "alignItems": "center", "justifyContent": "center",
                        }),
                    ],
                ),
            ], className="lido-card", style={"flex": "1.2", "minWidth": "360px"}),
        ], className="responsive-flex-row", style={"display": "flex", "gap": "20px", "marginBottom": "20px", "flexWrap": "wrap"}),

        # ── ROW 3: INDEKS RISIKO BANJIR KAMPUNG TAMBAKAN & PERSENTIL TERBARU ──
        html.Div([
            html.Div([
                html.Div([
                    html.Div([
                        html.Span("⚠️ Indeks Risiko Banjir Kampung Tambakan", style={"fontSize": "16.5px", "fontWeight": "800", "color": "#0f172a"}),
                        html.Button(
                            "ⓘ",
                            id="btn-risiko-info",
                            n_clicks=0,
                            title="Klik untuk melihat standar & rumus Indeks Risiko Banjir",
                            style={
                                "marginLeft": "8px", "width": "22px", "height": "22px", "borderRadius": "999px",
                                "border": "1px solid #cbd5e1", "background": "#f8fafc", "color": "#475569",
                                "fontSize": "12px", "fontWeight": "700", "cursor": "pointer", "padding": "0",
                                "display": "inline-flex", "alignItems": "center", "justifyContent": "center",
                            },
                        ),
                        html.Span(" · Luapan Danau Lido, Cigombong", style={"fontSize": "12.5px", "color": "#64748b", "marginLeft": "6px"}),
                    ], style={"display": "flex", "alignItems": "center", "flexWrap": "wrap"}),
                    html.Div(id="risiko-updated", style={"fontSize": "11px", "color": "#64748b"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "18px", "flexWrap": "wrap", "gap": "8px"}),

                html.Div([
                    html.Div([
                        dcc.Graph(id="risiko-gauge", config={"displayModeBar": False}, style={"height": "195px", "marginBottom": "8px"}),
                        html.Div(id="risiko-level-badge", style={"textAlign": "center"}),
                    ], style={"flex": "1", "minWidth": "210px"}),

                    html.Div([
                        html.Div("📊 Kontribusi Parameter Risiko", style={"fontSize": "11px", "color": "#64748b", "fontWeight": "700", "marginBottom": "12px", "textTransform": "uppercase", "letterSpacing": "0.06em"}),
                        html.Div(id="risiko-bars"),
                    ], style={"flex": "1.6", "minWidth": "260px"}),

                    html.Div([
                        html.Div("📥 Parameter Aktual & Pemicu", style={"fontSize": "11px", "color": "#64748b", "fontWeight": "700", "marginBottom": "12px", "textTransform": "uppercase", "letterSpacing": "0.06em"}),
                        html.Div(id="risiko-params"),
                    ], style={"flex": "1.6", "minWidth": "250px"}),
                ], style={"display": "flex", "gap": "22px", "flexWrap": "wrap", "alignItems": "flex-start"}),

                # Ambang Batas Persentil Terbaru
                html.Div([
                    html.Div("📐 Ambang Batas Persentil Curah Hujan Terbaru (Riset Danau Lido):", style={"fontSize": "11.5px", "fontWeight": "700", "color": "#334155", "marginBottom": "8px"}),
                    html.Div([
                        html.Span(f"P75: {RAINFALL_PERCENTILES['P75']} mm (Pantau)", className="percentile-pill", style={"color": "#0f766e", "borderColor": "#99f6e4", "background": "#f0fdfa"}),
                        html.Span(f"P90: {RAINFALL_PERCENTILES['P90']} mm (Lebat)", className="percentile-pill", style={"color": "#0369a1", "borderColor": "#bae6fd", "background": "#f0f9ff"}),
                        html.Span(f"P95: {RAINFALL_PERCENTILES['P95']} mm (WASPADA)", className="percentile-pill", style={"color": "#b45309", "borderColor": "#fde68a", "background": "#fffbeb"}),
                        html.Span(f"P98: {RAINFALL_PERCENTILES['P98']} mm (SIAGA)", className="percentile-pill", style={"color": "#c2410c", "borderColor": "#fed7aa", "background": "#fff7ed"}),
                        html.Span(f"P99: {RAINFALL_PERCENTILES['P99']} mm (AWAS / Banjir)", className="percentile-pill", style={"color": "#b91c1c", "borderColor": "#fecaca", "background": "#fef2f2"}),
                    ], style={"display": "flex", "gap": "8px", "flexWrap": "wrap"}),
                    html.Div(
                        "Catatan Hidrologi: Kenaikan TMA Danau Lido terdeteksi 4–5 jam setelah hujan lebat dan memuncak pada H+1 (ambang TMA kritis 600 cm).",
                        style={"fontSize": "11px", "color": "#64748b", "marginTop": "8px"},
                    ),
                ], style={"marginTop": "16px", "paddingTop": "14px", "borderTop": "1px solid #e2e8f0"}),
            ], className="lido-card", style={"border": "1.5px solid #cbd5e1"}),

            # Pop-up Modal Informasi Standar Indeks Risiko Banjir
            html.Div(
                id="modal-risiko-info",
                style={"display": "none"},
                children=[
                    html.Div([
                        html.Div([
                            html.Div([
                                html.H3("Informasi Indeks Risiko Banjir Kampung Tambakan", style={"margin": "0", "fontSize": "16px", "fontWeight": "800", "color": "#0f172a"}),
                                html.Button("✕", id="btn-close-risiko-info", n_clicks=0, style={
                                    "background": "transparent", "border": "none", "fontSize": "18px",
                                    "color": "#64748b", "cursor": "pointer", "padding": "4px 8px",
                                }),
                            ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "10px"}),

                            html.P(
                                "Indeks Risiko Banjir (skala 0–100) menggabungkan 5 parameter berbobot: Hujan Aktual vs P99 (maks 35), "
                                "Tinggi Muka Air AWQ-1 (maks 25), Akumulasi Hujan 24 Jam (maks 20), Kenaikan TMA / ΔTMA (maks 10), "
                                "dan Prakiraan Hujan 6 Jam Tomorrow.io (maks 10). Angka 0.4 berarti skor gabungan saat ini sangat rendah (kondisi aman).",
                                style={"fontSize": "13px", "color": "#475569", "lineHeight": "1.55", "margin": "0 0 14px"},
                            ),

                            html.Div("KLASIFIKASI & THRESHOLD KEWASPADAAN", style={
                                "fontSize": "11px", "fontWeight": "700", "color": "#64748b",
                                "letterSpacing": "0.06em", "marginBottom": "8px",
                            }),

                            html.Table([
                                html.Thead(html.Tr([
                                    html.Th("Status", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    html.Th("Skor Indeks", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    html.Th("Curah Hujan (Persentil)", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    html.Th("TMA AWQ-1", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    html.Th("Tindakan", style={"textAlign": "left", "padding": "8px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                ])),
                                html.Tbody([
                                    html.Tr([
                                        html.Td(html.Span("NORMAL", style={"background": "#dcfce7", "color": "#15803d", "padding": "2px 8px", "borderRadius": "999px", "fontWeight": "700", "fontSize": "11px"}), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9"}),
                                        html.Td("0 – 24", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("< 71.9 mm (< P95)", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("< 580 cm", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Pemantauan rutin berkala.", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                    ]),
                                    html.Tr([
                                        html.Td(html.Span("WASPADA", style={"background": "#fef3c7", "color": "#b45309", "padding": "2px 8px", "borderRadius": "999px", "fontWeight": "700", "fontSize": "11px"}), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9"}),
                                        html.Td("25 – 49", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("≥ 71.9 mm (P95)", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("580 – 599 cm", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Pantau kenaikan TMA 4–5 jam pasca hujan.", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                    ]),
                                    html.Tr([
                                        html.Td(html.Span("SIAGA", style={"background": "#ffedd5", "color": "#c2410c", "padding": "2px 8px", "borderRadius": "999px", "fontWeight": "700", "fontSize": "11px"}), style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9"}),
                                        html.Td("50 – 74", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("≥ 90.12 mm (P98)", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("≥ 600 cm / Δ ≥ 30 cm", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Siaga warga Kampung Tambakan, aktifkan alert Telegram.", style={"padding": "8px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                    ]),
                                    html.Tr([
                                        html.Td(html.Span("AWAS", style={"background": "#fee2e2", "color": "#b91c1c", "padding": "2px 8px", "borderRadius": "999px", "fontWeight": "700", "fontSize": "11px"}), style={"padding": "8px 10px"}),
                                        html.Td("75 – 100", style={"padding": "8px 10px", "fontSize": "12px"}),
                                        html.Td("≥ 95.25 mm (P99)", style={"padding": "8px 10px", "fontSize": "12px"}),
                                        html.Td("≥ 620 cm", style={"padding": "8px 10px", "fontSize": "12px"}),
                                        html.Td("Potensi luapan Danau Lido! Evakuasi & koordinasi darurat.", style={"padding": "8px 10px", "fontSize": "12px"}),
                                    ]),
                                ]),
                            ], style={"width": "100%", "borderCollapse": "collapse", "marginBottom": "12px"}),

                            html.Div(
                                "Catatan: Jika AWQ-1 sedang offline, komponen TMA (maks 25) bernilai 0 agar data lama tidak memicu alarm palsu.",
                                style={"fontSize": "11.5px", "color": "#64748b"},
                            ),
                        ], style={
                            "background": "#ffffff", "borderRadius": "16px", "padding": "22px 26px",
                            "maxWidth": "760px", "width": "92%", "boxShadow": "0 20px 50px rgba(15,23,42,0.22)",
                            "border": "1px solid #e2e8f0",
                        }),
                    ], style={
                        "position": "fixed", "inset": "0", "background": "rgba(15, 23, 42, 0.45)",
                        "backdropFilter": "blur(3px)", "zIndex": "2000",
                        "display": "flex", "alignItems": "center", "justifyContent": "center",
                    }),
                ],
            ),
        ], style={"marginBottom": "20px"}),

        # ── ROW 4: DATA CURAH HUJAN HISTORIS (AWS-LIDO-01) ──────────────────
        html.Div([
            html.Div([
                html.Div([
                    html.H3(id="hist-title", children="📊 Data Curah Hujan Historis — AWS-LIDO-01", style={"color": "#0f172a", "margin": "0", "fontSize": "15.5px", "fontWeight": "700"}),
                    html.Div([
                        dcc.Dropdown(
                            id="hist-view",
                            options=[
                                {"label": "Rata-rata Bulanan", "value": "monthly"},
                                {"label": "Total Tahunan", "value": "annual"},
                                {"label": "Tren Harian (Scatter + Persentil)", "value": "scatter"},
                                {"label": "Heatmap Bulan × Tahun", "value": "heatmap"},
                                {"label": "Hari Hujan Ekstrem (> P90 / 46.5mm)", "value": "extreme"},
                            ],
                            value="monthly",
                            clearable=False,
                            style={"width": "250px", "fontSize": "13px"},
                        ),
                        html.Div(
                            dcc.RangeSlider(
                                id="year-range", min=2023, max=2026, step=1, value=[2024, 2026],
                                marks={y: str(y) for y in range(2023, 2027)},
                                tooltip={"always_visible": False},
                            ),
                            style={"minWidth": "220px", "flex": "1"},
                        ),
                    ], style={"display": "flex", "alignItems": "center", "gap": "18px", "flexWrap": "wrap"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "14px", "flexWrap": "wrap", "gap": "12px"}),
                dcc.Graph(id="chart-historical", config={"displayModeBar": True}, style={"height": "300px"}),
            ], className="lido-card", style={"flex": "1"}),
        ], style={"display": "flex", "gap": "20px", "marginBottom": "14px"}),

        # ── ROW 5: STATISTIK RINGKASAN CHIRPS ─────────────────────────────────
        html.Div(id="stat-cards", style={"display": "flex", "gap": "12px", "flexWrap": "wrap", "marginBottom": "20px"}),

        # ── ROW NASA POWER: DATA MIKROMETEOROLOGI HISTORIS ────────────────────
        html.Div([
            html.Div([
                html.Div([
                    html.H3("🛰️ Data Mikrometeorologi Historis — NASA POWER", style={"color": "#0f172a", "margin": "0", "fontSize": "15.5px", "fontWeight": "700"}),
                    html.Div([
                        dcc.Dropdown(
                            id="micromet-param",
                            options=[
                                {"label": "🌡️ Suhu Udara (Maks/Min/Rata)", "value": "temp"},
                                {"label": "💧 Kelembaban Udara", "value": "rh"},
                                {"label": "💨 Kecepatan Angin", "value": "wind"},
                                {"label": "☀️ Radiasi Matahari", "value": "rad"},
                                {"label": "🌿 Evapotranspirasi", "value": "et0"},
                                {"label": "🔵 Tekanan Udara", "value": "pres"},
                                {"label": "🌧️ CH NASA vs CHIRPS", "value": "prec"},
                            ],
                            value="rh",
                            clearable=False,
                            style={"width": "250px", "fontSize": "13px"},
                        ),
                        html.Div(
                            dcc.RangeSlider(
                                id="micromet-year-range", min=1981, max=2026, step=1, value=[2005, 2026],
                                marks={y: str(y) for y in [1981, 1990, 2000, 2010, 2020, 2026]},
                                tooltip={"always_visible": False},
                            ),
                            style={"minWidth": "340px", "flex": "1"},
                        ),
                    ], style={"display": "flex", "alignItems": "center", "gap": "18px", "flexWrap": "wrap"}),
                ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "14px", "flexWrap": "wrap", "gap": "12px"}),
                dcc.Graph(id="chart-micromet", config={"displayModeBar": True}, style={"height": "300px"}),
                html.Div([
                    html.Span("© Sumber: ", style={"fontSize": "11px", "color": "#64748b"}),
                    html.A("NASA POWER – Prediction Of Worldwide Energy Resources", href="https://power.larc.nasa.gov", target="_blank", style={"fontSize": "11px", "color": "#0284c7", "textDecoration": "none", "fontWeight": "600"}),
                    html.Span(f" · Resolusi: Harian · Koordinat: {LAT:.4f}°S, {LON:.4f}°E", style={"fontSize": "11px", "color": "#64748b"}),
                ], style={"marginTop": "10px"}),
            ], className="lido-card", style={"flex": "1"}),
        ], style={"display": "flex", "gap": "20px", "marginBottom": "14px"}),

        html.Div(id="micromet-stat-cards", style={"display": "flex", "gap": "12px", "flexWrap": "wrap", "marginBottom": "20px"}),

        # ── ROW 6: API HEALTH CHECK ───────────────────────────────────────────
        html.Div([
            html.Div([
                html.Div([
                    html.H3("🔍 Status API & Koneksi Sumber Data", style={"color": "#0f172a", "margin": "0", "fontSize": "15.5px", "fontWeight": "700"}),
                    html.Button(
                        "ⓘ",
                        id="btn-health-info",
                        n_clicks=0,
                        title="Klik untuk melihat fungsi masing-masing API & sumber data",
                        style={
                            "marginLeft": "8px", "width": "22px", "height": "22px", "borderRadius": "999px",
                            "border": "1px solid #cbd5e1", "background": "#f8fafc", "color": "#475569",
                            "fontSize": "12px", "fontWeight": "700", "cursor": "pointer", "padding": "0",
                            "display": "inline-flex", "alignItems": "center", "justifyContent": "center",
                        },
                    ),
                ], style={"display": "flex", "alignItems": "center"}),
                html.Div(id="health-overall-badge"),
            ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "14px", "flexWrap": "wrap", "gap": "8px"}),
            html.Div(id="health-cards", style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(170px, 1fr))", "gap": "12px"}),
            html.Div(id="health-checked-at", style={"fontSize": "11px", "color": "#64748b", "marginTop": "12px"}),

            # Pop-up Modal Informasi Fungsi 7 Sumber Data API
            html.Div(
                id="modal-health-info",
                style={"display": "none"},
                children=[
                    html.Div([
                        html.Div([
                            html.Div([
                                html.H3("Informasi Sumber Data & Koneksi API", style={"margin": "0", "fontSize": "16px", "fontWeight": "800", "color": "#0f172a"}),
                                html.Button("✕", id="btn-close-health-info", n_clicks=0, style={"background": "transparent", "border": "none", "fontSize": "18px", "color": "#64748b", "cursor": "pointer"}),
                            ], style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "10px"}),
                            html.P(
                                "Panel ini memantau koneksi ke seluruh layanan data. Angka ms menunjukkan waktu respons, sedangkan HTTP 429 berarti kuota permintaan sementara tercapai (rate limit).",
                                style={"fontSize": "13px", "color": "#475569", "lineHeight": "1.55", "margin": "0 0 12px"},
                            ),
                            html.Table([
                                html.Thead(html.Tr([
                                    html.Th("Sumber", style={"textAlign": "left", "padding": "7px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    html.Th("Data yang Dipanggil", style={"textAlign": "left", "padding": "7px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                    html.Th("Kegunaan di Dashboard", style={"textAlign": "left", "padding": "7px 10px", "borderBottom": "1px solid #e2e8f0", "fontSize": "12px"}),
                                ])),
                                html.Tbody([
                                    html.Tr([
                                        html.Td(html.B("OpenWeatherMap"), style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Suhu, RH, hujan 1 jam, angin, tekanan", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Fusi Cuaca Terpadu & verifikasi silang terhadap AWS-LIDO-01.", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                    ]),
                                    html.Tr([
                                        html.Td(html.B("BMKG Prakiraan"), style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Prakiraan Desa Watesjaya, Cigombong (32.01.38.2002)", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Kondisi cuaca terkini, grafik prakiraan 3 hari, & perintah /prakiraan.", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                    ]),
                                    html.Tr([
                                        html.Td(html.B("Tomorrow.io"), style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Prakiraan hiperlokal 1h & 1d Danau Lido", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Prakiraan hujan 6 jam ke depan (bobot 10% risiko) & pelengkap grafik 6–7 hari.", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                    ]),
                                    html.Tr([
                                        html.Td(html.B("Supabase"), style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Tabel lido_stations, lido_readings, micromet_daily", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Penyimpanan deret waktu sensor 5-menitan dari worker.py.", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                    ]),
                                    html.Tr([
                                        html.Td(html.B("NASA CHIRPS"), style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Tabel rainfall_daily / server CHIRPS", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Pembanding curah hujan historis pada grafik NASA POWER.", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                    ]),
                                    html.Tr([
                                        html.Td(html.B("AWS & AWQ-1 LIDO"), style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("API api.lidobageur.id (AWS-LIDO-01 & AWQ-LIDO-01)", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                        html.Td("Sumber utama hujan lokal, TMA (water_depth), kualitas air, & historis AWS.", style={"padding": "7px 10px", "borderBottom": "1px solid #f1f5f9", "fontSize": "12px"}),
                                    ]),
                                    html.Tr([
                                        html.Td(html.B("Telegram Bot"), style={"padding": "7px 10px", "fontSize": "12px"}),
                                        html.Td("Telegram Bot API (getMe, sendMessage, webhook)", style={"padding": "7px 10px", "fontSize": "12px"}),
                                        html.Td("Alert otomatis WASPADA/SIAGA/AWAS & perintah chat (/status, /tma, /banjir).", style={"padding": "7px 10px", "fontSize": "12px"}),
                                    ]),
                                ]),
                            ], style={"width": "100%", "borderCollapse": "collapse"}),
                        ], style={"background": "#ffffff", "borderRadius": "16px", "padding": "22px 26px", "maxWidth": "780px", "width": "94%", "maxHeight": "88vh", "overflowY": "auto", "boxShadow": "0 20px 50px rgba(15,23,42,0.22)", "border": "1px solid #e2e8f0"}),
                    ], style={"position": "fixed", "inset": "0", "background": "rgba(15, 23, 42, 0.45)", "backdropFilter": "blur(3px)", "zIndex": "2000", "display": "flex", "alignItems": "center", "justifyContent": "center"}),
                ],
            ),
        ], className="lido-card", style={"marginBottom": "20px"}),

        # ── ROW 7: TELEGRAM BOT PANEL ─────────────────────────────────────────
        html.Div([
            html.H3("📨 Integrasi Bot Telegram EWS Banjir", style={"color": "#0f172a", "margin": "0 0 6px", "fontSize": "15.5px", "fontWeight": "700"}),
            html.P(
                "Notifikasi otomatis dikirim ke Telegram ketika curah hujan melewati P95/P98/P99 atau TMA AWQ-1 melewati ambang siaga. Perintah bot: /status, /banjir, /tma, /cuaca, /prakiraan.",
                style={"color": "#64748b", "fontSize": "13px", "margin": "0 0 14px"},
            ),
            html.Div([
                html.Button("✅ Tes Koneksi Bot", id="btn-test-telegram", n_clicks=0, style={
                    "background": "#0284c7", "color": "#ffffff", "border": "none", "borderRadius": "10px",
                    "padding": "10px 18px", "cursor": "pointer", "fontWeight": "700", "fontSize": "13px",
                }),
                html.Button("🚨 Kirim Status Banjir Sekarang", id="btn-send-telegram", n_clicks=0, style={
                    "background": "#0f766e", "color": "#ffffff", "border": "none", "borderRadius": "10px",
                    "padding": "10px 18px", "cursor": "pointer", "fontWeight": "700", "fontSize": "13px",
                }),
                html.Div(id="telegram-status", style={"fontSize": "13px", "color": "#475569"}),
            ], style={"display": "flex", "gap": "12px", "alignItems": "center", "flexWrap": "wrap"}),
        ], className="lido-card", style={"marginBottom": "24px"}),

        # ── FOOTER ────────────────────────────────────────────────────────────
        html.Div([
            html.Div("EWS Banjir Kampung Tambakan — Danau Lido, Cigombong © 2026", style={"color": "#334155", "fontWeight": "600", "marginBottom": "4px"}),
            html.Div("Sumber: AWS-LIDO-01 · AWQ-LIDO-01 · OpenWeatherMap · BMKG · Tomorrow.io · NASA POWER · Supabase · Telegram", style={"color": "#64748b"}),
        ], style={"textAlign": "center", "fontSize": "12px", "padding": "16px 0 24px", "borderTop": "1px solid #cbd5e1"}),

    ], style={"maxWidth": "1600px", "margin": "0 auto", "padding": "20px 24px"}),
], className="lido-canvas")


# ─── CALLBACKS ────────────────────────────────────────────────────────────────

@app.callback(Output("header-datetime", "children"), Input("interval-clock", "n_intervals"))
def update_clock(_):
    now = datetime.now(WIB)
    hari = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"][now.weekday()]
    return f"{hari}, {now.strftime('%d %b %Y · %H:%M:%S WIB')}"


@app.callback(
    Output("store-stations", "data"),
    Output("store-owm", "data"),
    Input("interval-live", "n_intervals"),
)
def update_live_sources(_):
    return get_stations_snapshot(), fetch_openweathermap()


@app.callback(
    Output("store-bmkg", "data"),
    Output("store-tomorrow", "data"),
    Input("interval-forecast", "n_intervals"),
)
def update_forecast_sources(_):
    return fetch_bmkg_prakiraan(), fetch_tomorrow_io()


@app.callback(
    Output("store-fused", "data"),
    Output("store-risiko", "data"),
    Input("store-stations", "data"),
    Input("store-owm", "data"),
    Input("store-bmkg", "data"),
    Input("store-tomorrow", "data"),
)
def update_fusion_and_risk(stations, owm, bmkg, tomorrow):
    fused = fuse_weather_sources(stations, owm, bmkg, tomorrow)
    snap = stations or {}
    awq_online = bool(snap.get("awq1_online", False))
    risiko = hitung_risiko_banjir(
        rain_now=float(fused.get("rain_1h") or 0.0),
        rain_24h=float(snap.get("aws_rain_24h") or 0.0),
        tma_cm=snap.get("tma_cm") if awq_online else None,
        delta_tma_cm=max(float(snap.get("delta_tma_1h") or 0.0), float(snap.get("delta_tma_3h") or 0.0)) if awq_online else 0.0,
        forecast_rain_mm=float(fused.get("tomorrow_6h_rain") or 0.0),
    )
    return fused, risiko


@app.callback(
    Output("fused-temp", "children"),
    Output("fused-humidity", "children"),
    Output("fused-rain", "children"),
    Output("rain-percentile-tag", "children"),
    Output("awq-tma-val", "children"),
    Output("awq-tma-delta", "children"),
    Output("fused-wind", "children"),
    Output("fused-pressure", "children"),
    Output("tmrw-6h-rain", "children"),
    Output("fused-bmkg-desc", "children"),
    Output("fusion-sources-badge", "children"),
    Output("owm-aws-verification", "children"),
    Output("awq-water-quality", "children"),
    Input("store-fused", "data"),
    Input("store-stations", "data"),
    Input("store-risiko", "data"),
)
def render_weather_cards(fused, stations, risiko):
    f = fused or {}
    s = stations or {}
    r = risiko or {}

    def fmt(val, dec=1):
        return f"{val:.{dec}f}" if isinstance(val, (int, float)) else "-"

    p_info = r.get("percentile_info") or {"band": "-", "label": "-", "color": "#64748b"}
    p_tag = html.Span(
        f"{p_info['band']} · {p_info['label']}",
        style={"fontSize": "10.5px", "fontWeight": "700", "color": p_info["color"]},
    )

    tma = s.get("tma_cm")
    d1 = s.get("delta_tma_1h") or 0.0
    d3 = s.get("delta_tma_3h") or 0.0
    if s.get("awq1_online"):
        tma_delta = f"Δ1j: {d1:+.1f} cm · Δ3j: {d3:+.1f} cm"
    elif tma is not None:
        last_wib = s.get("awq1_last_seen_wib") or "lama"
        tma_delta = html.Span(f"⚠️ Offline · data terakhir {last_wib}", style={"color": "#d97706", "fontWeight": "600"})
    else:
        tma_delta = "⚠️ AWQ-1 Offline"

    sources = f.get("sources_active") or []
    src_badge = html.Span(
        f"{len(sources)} Sumber Aktif ({', '.join(sources) if sources else 'Menunggu'})",
        style={"fontSize": "11px", "fontWeight": "600", "color": "#0369a1", "background": "#e0f2fe", "padding": "4px 10px", "borderRadius": "999px"},
    )

    ver = f.get("verification") or {}
    v_status = ver.get("status", "-")
    if "Akurat" in v_status:
        v_col, v_bg = "#15803d", "#dcfce7"
    elif "Wajar" in v_status:
        v_col, v_bg = "#b45309", "#fef3c7"
    elif "Deviasi" in v_status:
        v_col, v_bg = "#c2410c", "#ffedd5"
    else:
        v_col, v_bg = "#475569", "#e2e8f0"

    t_diff = ver.get("temp_diff")
    r_diff = ver.get("rain_diff")
    ver_text = html.Div([
        html.Span(v_status, style={
            "display": "inline-block", "fontSize": "11.5px", "fontWeight": "700",
            "color": v_col, "background": v_bg, "padding": "3px 10px",
            "borderRadius": "999px", "marginBottom": "8px",
        }),
        html.Div([
            html.Div([
                html.Div("Selisih Suhu (ΔT)", style={"fontSize": "10.5px", "color": "#64748b"}),
                html.Div(f"{t_diff:+.1f} °C" if isinstance(t_diff, (int, float)) else "-", style={"fontSize": "13.5px", "fontWeight": "700", "color": "#0f172a", "fontFamily": "'JetBrains Mono', monospace"}),
            ], style={"background": "#ffffff", "border": "1px solid #e2e8f0", "borderRadius": "8px", "padding": "6px 10px"}),
            html.Div([
                html.Div("Selisih Hujan (ΔCH)", style={"fontSize": "10.5px", "color": "#64748b"}),
                html.Div(f"{r_diff:+.1f} mm/jam" if isinstance(r_diff, (int, float)) else "-", style={"fontSize": "13.5px", "fontWeight": "700", "color": "#0f172a", "fontFamily": "'JetBrains Mono', monospace"}),
            ], style={"background": "#ffffff", "border": "1px solid #e2e8f0", "borderRadius": "8px", "padding": "6px 10px"}),
        ], style={"display": "grid", "gridTemplateColumns": "1fr 1fr", "gap": "8px"}),
    ])

    awq_d = (s.get("awq1") or {}).get("data") or {}
    awq_badge = (
        html.Span("● Online", style={"fontSize": "11px", "fontWeight": "700", "color": "#15803d", "background": "#dcfce7", "padding": "2px 9px", "borderRadius": "999px", "marginBottom": "8px", "display": "inline-block"})
        if s.get("awq1_online")
        else html.Span(f"⚠️ Offline ({s.get('awq1_last_seen_wib') or 'data terakhir'})", style={"fontSize": "11px", "fontWeight": "700", "color": "#b45309", "background": "#fef3c7", "padding": "2px 9px", "borderRadius": "999px", "marginBottom": "8px", "display": "inline-block"})
    )
    wq_items = [
        ("Suhu Air", f"{fmt(awq_d.get('water_temperature'))} °C"),
        ("pH", fmt(awq_d.get("ph"), 2)),
        ("DO", f"{fmt(awq_d.get('do'), 2)} mg/L"),
        ("EC", f"{fmt(awq_d.get('ec'))} µS/cm"),
    ]
    wq_text = html.Div([
        awq_badge,
        html.Div([
            html.Div([
                html.Div(lbl, style={"fontSize": "10.5px", "color": "#64748b"}),
                html.Div(val, style={"fontSize": "13px", "fontWeight": "700", "color": "#0f172a", "fontFamily": "'JetBrains Mono', monospace"}),
            ], style={"background": "#ffffff", "border": "1px solid #e2e8f0", "borderRadius": "8px", "padding": "6px 8px"})
            for lbl, val in wq_items
        ], style={"display": "grid", "gridTemplateColumns": "repeat(2, 1fr)", "gap": "6px"}),
    ])

    return (
        fmt(f.get("temp")),
        fmt(f.get("humidity"), 0),
        fmt(f.get("rain_1h")),
        p_tag,
        fmt(tma),
        tma_delta,
        fmt(f.get("wind_speed")),
        fmt(f.get("pressure"), 0),
        fmt(f.get("tomorrow_6h_rain")),
        f.get("bmkg_desc") or "-",
        src_badge,
        ver_text,
        wq_text,
    )


@app.callback(
    Output("header-alert-badge", "children"),
    Output("risiko-gauge", "figure"),
    Output("risiko-level-badge", "children"),
    Output("risiko-bars", "children"),
    Output("risiko-params", "children"),
    Output("risiko-updated", "children"),
    Input("store-risiko", "data"),
)
def render_risiko(risiko):
    r = risiko or hitung_risiko_banjir()
    lvl = r["level"]
    col = r["warna"]
    idx = r["indeks"]

    badge = html.Span(
        f"{r['emoji']} STATUS EWS: {lvl} ({idx}/100)",
        style={
            "fontSize": "11.5px", "fontWeight": "700", "color": col,
            "background": f"{col}18", "border": f"1px solid {col}55",
            "borderRadius": "999px", "padding": "4px 12px", "display": "inline-block",
        },
    )

    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=idx,
        number={"font": {"size": 34, "color": "#0f172a"}},
        gauge={
            "axis": {
                "range": [0, 100],
                "tickmode": "array",
                "tickvals": [0, 25, 50, 75, 100],
                "ticktext": ["0", "25", "50", "75", "100"],
                "tickcolor": "#64748b",
                "tickfont": {"size": 11, "color": "#475569"},
            },
            "bar": {"color": col},
            "bgcolor": "#f1f5f9",
            "steps": [
                {"range": [0, 25], "color": "#dcfce7"},
                {"range": [25, 50], "color": "#fef3c7"},
                {"range": [50, 75], "color": "#ffedd5"},
                {"range": [75, 100], "color": "#fee2e2"},
            ],
        },
    ))
    fig.update_layout(margin={"t": 24, "b": 12, "l": 34, "r": 34}, paper_bgcolor="rgba(0,0,0,0)", font={"family": "Plus Jakarta Sans"})

    lvl_box = html.Div(
        f"{r['emoji']} {lvl}",
        style={
            "display": "inline-block", "padding": "6px 18px", "borderRadius": "999px",
            "fontWeight": "800", "fontSize": "13px", "color": "#ffffff", "background": col,
        },
    )

    skor = r.get("skor", {})
    bar_defs = [
        ("Hujan Aktual vs Persentil (35%)", skor.get("rain_now", 0), 35, "#0284c7"),
        ("Tinggi Muka Air AWQ-1 (25%)", skor.get("tma", 0), 25, "#0d9488"),
        ("Akumulasi Hujan 24 Jam (20%)", skor.get("rain_24h", 0), 20, "#2563eb"),
        ("Laju Kenaikan TMA / ΔTMA (10%)", skor.get("delta_tma", 0), 10, "#d97706"),
        ("Prakiraan Hujan 6 Jam (10%)", skor.get("forecast", 0), 10, "#7c3aed"),
    ]
    bars = []
    for label, val, mx, c in bar_defs:
        pct = min(val / mx * 100, 100) if mx else 0
        bars.append(html.Div([
            html.Div([
                html.Span(label, style={"fontSize": "12px", "color": "#334155", "fontWeight": "600"}),
                html.Span(f"{val:.1f} / {mx}", style={"fontSize": "12px", "color": "#0f172a", "fontWeight": "700"}),
            ], style={"display": "flex", "justifyContent": "space-between", "marginBottom": "4px"}),
            html.Div(
                html.Div(style={"width": f"{pct:.0f}%", "height": "7px", "background": c, "borderRadius": "999px"}),
                style={"width": "100%", "height": "7px", "background": "#e2e8f0", "borderRadius": "999px", "overflow": "hidden"},
            ),
        ], style={"marginBottom": "10px"}))

    inp = r.get("input", {})
    triggers_ui = [html.Li(t, style={"fontSize": "12px", "color": "#334155", "marginBottom": "3px"}) for t in r.get("triggers", [])]
    params_ui = html.Div([
        html.Div(f"• Hujan Aktual: {inp.get('rain_now', 0):.1f} mm/jam", style={"fontSize": "12.5px", "marginBottom": "4px"}),
        html.Div(f"• Hujan 24 Jam (AWS): {inp.get('rain_24h', 0):.1f} mm", style={"fontSize": "12.5px", "marginBottom": "4px"}),
        html.Div(f"• TMA AWQ-1: {inp.get('tma_cm') if inp.get('tma_cm') is not None else '-'} cm (Δ {inp.get('delta_tma_cm', 0):+.1f} cm)", style={"fontSize": "12.5px", "marginBottom": "4px"}),
        html.Div(f"• Prakiraan 6 Jam: {inp.get('forecast_rain_mm', 0):.1f} mm", style={"fontSize": "12.5px", "marginBottom": "8px"}),
        html.Div("Pemicu Status:", style={"fontSize": "11px", "fontWeight": "700", "color": "#64748b", "marginBottom": "4px"}),
        html.Ul(triggers_ui, style={"margin": "0", "paddingLeft": "18px"}),
    ])

    return badge, fig, lvl_box, bars, params_ui, f"Diperbarui: {datetime.now(WIB).strftime('%H:%M:%S WIB')}"


@app.callback(
    Output("modal-risiko-info", "style"),
    Input("btn-risiko-info", "n_clicks"),
    Input("btn-close-risiko-info", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_risiko_modal(n_open, n_close):
    ctx = dash.callback_context
    if ctx.triggered and ctx.triggered[0]["prop_id"].split(".")[0] == "btn-risiko-info":
        return {"display": "block"}
    return {"display": "none"}


@app.callback(
    Output("modal-forecast-info", "style"),
    Input("btn-forecast-info", "n_clicks"),
    Input("btn-close-forecast-info", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_forecast_modal(n_open, n_close):
    ctx = dash.callback_context
    if ctx.triggered and ctx.triggered[0]["prop_id"].split(".")[0] == "btn-forecast-info":
        return {"display": "block"}
    return {"display": "none"}


@app.callback(
    Output("modal-tma-info", "style"),
    Input("btn-tma-info", "n_clicks"),
    Input("btn-close-tma-info", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_tma_modal(n_open, n_close):
    ctx = dash.callback_context
    if ctx.triggered and ctx.triggered[0]["prop_id"].split(".")[0] == "btn-tma-info":
        return {"display": "block"}
    return {"display": "none"}


@app.callback(
    Output("modal-verif-info", "style"),
    Input("btn-verif-info", "n_clicks"),
    Input("btn-close-verif-info", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_verif_modal(n_open, n_close):
    ctx = dash.callback_context
    if ctx.triggered and ctx.triggered[0]["prop_id"].split(".")[0] == "btn-verif-info":
        return {"display": "block"}
    return {"display": "none"}


@app.callback(
    Output("modal-wq-info", "style"),
    Input("btn-wq-info", "n_clicks"),
    Input("btn-close-wq-info", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_wq_modal(n_open, n_close):
    ctx = dash.callback_context
    if ctx.triggered and ctx.triggered[0]["prop_id"].split(".")[0] == "btn-wq-info":
        return {"display": "block"}
    return {"display": "none"}


@app.callback(
    Output("chart-forecast", "figure"),
    Input("store-bmkg", "data"),
    Input("store-tomorrow", "data"),
)
def render_forecast_chart(bmkg, tomorrow):
    fig = go.Figure()
    bmkg_daily = (bmkg or {}).get("daily") or []
    tmrw_daily = (tomorrow or {}).get("daily") or []

    # Gabungkan tanggal dari BMKG (prioritas) dan Tomorrow.io agar rentang prakiraan lebih lengkap
    merged: dict[str, dict[str, Any]] = {}
    for d in tmrw_daily:
        dt = str(d.get("time", ""))[:10]
        vals = d.get("values") or {}
        if dt:
            merged[dt] = {
                "rain": float(vals.get("rainAccumulationSum") or vals.get("rainAccumulationAvg") or 0.0),
                "tmax": vals.get("temperatureMax"),
                "desc": "Tomorrow.io",
            }
    for d in bmkg_daily:
        dt = str(d.get("date", ""))[:10]
        if dt:
            merged[dt] = {
                "rain": float(d.get("rain_sum") or 0.0),
                "tmax": d.get("t_max"),
                "desc": d.get("desc") or "BMKG",
            }

    bulan_id = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
    if merged:
        sorted_dates = sorted(merged.keys())[:7]
        labels = []
        for dt in sorted_dates:
            try:
                p = datetime.strptime(dt, "%Y-%m-%d")
                labels.append(f"{p.day:02d} {bulan_id[p.month]}")
            except ValueError:
                labels.append(dt)
        rains = [round(merged[dt]["rain"], 1) for dt in sorted_dates]
        tmax = [round(float(merged[dt]["tmax"]), 1) if merged[dt]["tmax"] is not None else None for dt in sorted_dates]
        descs = [merged[dt]["desc"] for dt in sorted_dates]

        fig.add_trace(go.Bar(
            x=labels, y=rains, name="Curah Hujan (mm)",
            width=0.45,
            marker={"color": "#0ea5e9", "line": {"color": "#0284c7", "width": 1}},
            opacity=0.88,
            text=[f"{r:.1f}" for r in rains],
            textposition="outside",
            textfont={"size": 11, "color": "#0369a1"},
            customdata=descs,
            hovertemplate="<b>%{x}</b><br>Hujan: %{y:.1f} mm<br>Kondisi: %{customdata}<extra></extra>",
        ))
        fig.add_trace(go.Scatter(
            x=labels, y=tmax, name="Suhu Maks (°C)",
            yaxis="y2", mode="lines+markers+text",
            line={"color": "#f97316", "width": 2.8, "shape": "spline"},
            marker={"size": 7, "color": "#ea580c", "line": {"color": "#ffffff", "width": 1.5}},
            text=[f"{t:.0f}°" if t is not None else "" for t in tmax],
            textposition="top center",
            textfont={"size": 10.5, "color": "#c2410c"},
            hovertemplate="Suhu Maks: %{y:.1f} °C<extra></extra>",
        ))
        max_rain = max(rains) if rains else 10.0
        valid_t = [t for t in tmax if t is not None]
        t_lo = (min(valid_t) - 3) if valid_t else 20
        t_hi = (max(valid_t) + 3) if valid_t else 34
    else:
        max_rain, t_lo, t_hi = 10.0, 20, 34
        fig.add_annotation(text="Menunggu data prakiraan BMKG Cigombong...", showarrow=False, font={"color": "#64748b"})

    fig.update_layout(
        margin={"t": 34, "b": 34, "l": 48, "r": 48},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="#ffffff",
        hovermode="x unified",
        xaxis={"type": "category", "showgrid": False, "tickfont": {"size": 11.5, "color": "#334155"}},
        yaxis={"title": "Hujan (mm)", "gridcolor": "#f1f5f9", "range": [0, max(max_rain * 1.28, 10)], "rangemode": "tozero"},
        yaxis2={"title": "Suhu (°C)", "overlaying": "y", "side": "right", "showgrid": False, "nticks": 5, "tickformat": ".0f", "range": [t_lo, t_hi]},
        legend={"orientation": "h", "y": 1.15, "x": 0, "font": {"size": 11.5}},
        font={"family": "Plus Jakarta Sans", "color": "#334155"},
    )
    return fig


@app.callback(
    Output("chart-tma-rain", "figure"),
    Input("store-stations", "data"),
)
def render_tma_rain_chart(stations):
    snap = stations or {}
    awq_hist = snap.get("awq1_history") or []
    aws_hist = snap.get("aws_history") or []

    fig = go.Figure()
    tma_nums: list[float] = []
    rain_nums: list[float] = []

    if awq_hist:
        ts_awq = [r.get("created_at") for r in awq_hist]
        tma_vals = [(r.get("data") or {}).get("water_depth") for r in awq_hist]
        tma_nums = [float(v) for v in tma_vals if v is not None]
        fig.add_trace(go.Scatter(
            x=ts_awq, y=tma_vals, name="TMA AWQ-1 (cm)",
            mode="lines+markers", line={"color": "#0d9488", "width": 2.5},
            marker={"size": 6, "color": "#0f766e"},
        ))
    if aws_hist:
        ts_aws = [r.get("created_at") for r in aws_hist]
        rain_vals = [(r.get("data") or {}).get("rain_rate") for r in aws_hist]
        rain_nums = [float(v) for v in rain_vals if v is not None]
        fig.add_trace(go.Bar(x=ts_aws, y=rain_vals, name="Hujan AWS (mm/jam)", yaxis="y2", marker_color="#38bdf8", opacity=0.6))

    if awq_hist or aws_hist:
        fig.add_hline(
            y=FLOOD_THRESHOLDS["tma_siaga_cm"],
            line_dash="dash",
            line_color="#ea580c",
            line_width=1.8,
            annotation_text=f"Ambang Kritis {FLOOD_THRESHOLDS['tma_siaga_cm']:.0f} cm (SIAGA)",
            annotation_position="bottom right",
            annotation_font={"size": 10.5, "color": "#c2410c"},
        )
        fig.add_hline(
            y=FLOOD_THRESHOLDS["tma_awas_cm"],
            line_dash="dot",
            line_color="#dc2626",
            line_width=1.5,
            annotation_text=f"Batas AWAS {FLOOD_THRESHOLDS['tma_awas_cm']:.0f} cm",
            annotation_position="top right",
            annotation_font={"size": 10.5, "color": "#b91c1c"},
        )
    else:
        fig.add_annotation(text="Belum ada deret waktu AWQ-1 / AWS di Supabase (jalankan worker.py)", showarrow=False, font={"color": "#64748b"})

    y_min = min(tma_nums + [590.0]) - 5 if tma_nums else 580.0
    y_max = max(tma_nums + [625.0]) + 5 if tma_nums else 630.0
    r_max = max(rain_nums + [10.0]) * 1.25 if rain_nums else 10.0

    fig.update_layout(
        margin={"t": 28, "b": 32, "l": 52, "r": 52},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="#ffffff",
        hovermode="x unified",
        yaxis={"title": "TMA (cm)", "gridcolor": "#f1f5f9", "range": [y_min, y_max]},
        yaxis2={"title": "Hujan (mm/jam)", "overlaying": "y", "side": "right", "showgrid": False, "range": [0, r_max], "rangemode": "tozero"},
        legend={"orientation": "h", "y": 1.14, "x": 0, "font": {"size": 11.5}},
        font={"family": "Plus Jakarta Sans", "color": "#334155"},
    )
    return fig


@app.callback(
    Output("chart-historical", "figure"),
    Output("stat-cards", "children"),
    Input("hist-view", "value"),
    Input("year-range", "value"),
)
def render_historical(view, year_range):
    df, src_label = get_aws_historical_rainfall(year_range[0], year_range[1])
    fig = go.Figure()
    cards = []

    if df.empty:
        fig.add_annotation(text="Data historis AWS-LIDO-01 belum tersedia.", showarrow=False, font={"color": "#64748b"})
        return fig, cards

    dff = df[(df["year"] >= year_range[0]) & (df["year"] <= year_range[1])]
    if dff.empty:
        dff = df

    if view == "monthly":
        m = dff.groupby("month")["rainfall"].mean().reset_index()
        fig.add_trace(go.Bar(x=m["month"], y=m["rainfall"], marker_color="#0284c7", name="Rata-rata (mm/hari)"))
        fig.update_xaxes(title="Bulan (1–12)")
    elif view == "annual":
        a = dff.groupby("year")["rainfall"].sum().reset_index()
        fig.add_trace(go.Bar(x=a["year"], y=a["rainfall"], marker_color="#0d9488", name="Total Tahunan (mm)"))
    elif view == "scatter":
        fig.add_trace(go.Scatter(x=dff["date"], y=dff["rainfall"], mode="markers", marker={"size": 4, "color": "#0284c7", "opacity": 0.65}, name="CH Harian"))
        for pname, pval, col in [("P95", RAINFALL_PERCENTILES["P95"], "#d97706"), ("P98", RAINFALL_PERCENTILES["P98"], "#ea580c"), ("P99", RAINFALL_PERCENTILES["P99"], "#dc2626")]:
            fig.add_hline(y=pval, line_dash="dash", line_color=col, annotation_text=f"{pname} ({pval} mm)")
    elif view == "heatmap":
        piv = dff.pivot_table(index="month", columns="year", values="rainfall", aggfunc="sum")
        fig.add_trace(go.Heatmap(z=piv.values, x=piv.columns, y=piv.index, colorscale="Blues"))
    elif view == "extreme":
        ext = dff[dff["rainfall"] >= RAINFALL_PERCENTILES["P90"]]
        fig.add_trace(go.Bar(x=ext["date"], y=ext["rainfall"], marker_color="#dc2626", name=f"Ekstrem >= P90 ({RAINFALL_PERCENTILES['P90']} mm)"))

    fig.update_layout(
        margin={"t": 20, "b": 35, "l": 50, "r": 25},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="#ffffff",
        yaxis={"gridcolor": "#f1f5f9", "title": "Curah Hujan (mm)"},
        font={"family": "Plus Jakarta Sans", "color": "#334155"},
    )

    stats = [
        ("Sumber Historis", src_label),
        ("Total Hari Data", f"{len(dff):,} hari"),
        ("CH Maksimum Harian", f"{dff['rainfall'].max():.1f} mm"),
        (f"Hari >= P95 ({RAINFALL_PERCENTILES['P95']} mm)", f"{(dff['rainfall'] >= RAINFALL_PERCENTILES['P95']).sum()} hari"),
        (f"Hari >= P99 ({RAINFALL_PERCENTILES['P99']} mm)", f"{(dff['rainfall'] >= RAINFALL_PERCENTILES['P99']).sum()} hari"),
    ]
    cards = [
        html.Div([
            html.Div(lbl, style={"fontSize": "11px", "color": "#64748b", "fontWeight": "600"}),
            html.Div(val, style={"fontSize": "16px", "fontWeight": "800", "color": "#0f172a", "marginTop": "2px"}),
        ], className="lido-card", style={"padding": "12px 18px", "flex": "1", "minWidth": "170px"})
        for lbl, val in stats
    ]
    return fig, cards


@app.callback(
    Output("chart-micromet", "figure"),
    Output("micromet-stat-cards", "children"),
    Input("micromet-param", "value"),
    Input("micromet-year-range", "value"),
)
def render_micromet(param, year_range):
    df, src_label = _get_micromet()
    fig = go.Figure()
    cards = []

    if df.empty:
        fig.add_annotation(text="Data mikrometeorologi NASA POWER belum tersedia.", showarrow=False, font={"color": "#64748b"})
        return fig, cards

    dff = df[(df["year"] >= year_range[0]) & (df["year"] <= year_range[1])]
    if dff.empty:
        dff = df

    m = dff.groupby("ym", as_index=False).mean(numeric_only=True)
    y_title = ""
    stats: list[tuple[str, str]] = [("Sumber Data", src_label)]

    if param == "temp":
        if "t2m_max" in m:
            fig.add_trace(go.Scatter(x=m["ym"], y=m["t2m_max"], name="Suhu Maks (°C)", mode="lines", line={"color": "#ea580c", "width": 1.8}))
        fig.add_trace(go.Scatter(x=m["ym"], y=m["t2m"], name="Suhu Rata (°C)", mode="lines", line={"color": "#0284c7", "width": 2.4}))
        if "t2m_min" in m:
            fig.add_trace(go.Scatter(x=m["ym"], y=m["t2m_min"], name="Suhu Min (°C)", mode="lines", line={"color": "#0d9488", "width": 1.8}))
        y_title = "Suhu (°C)"
        stats += [("Rata-rata", f"{dff['t2m'].mean():.1f} °C"), ("Maksimum", f"{dff['t2m_max'].max():.1f} °C"), ("Minimum", f"{dff['t2m_min'].min():.1f} °C")]
    elif param == "rh":
        fig.add_trace(go.Scatter(x=m["ym"], y=m["rh2m"], name="Kelembaban (%)", mode="lines", fill="tozeroy", fillcolor="rgba(14,165,233,0.12)", line={"color": "#0284c7", "width": 2.2}))
        y_title = "Kelembaban (%)"
        stats += [("Rata-rata RH", f"{dff['rh2m'].mean():.1f} %"), ("Maksimum", f"{dff['rh2m'].max():.1f} %"), ("Minimum", f"{dff['rh2m'].min():.1f} %")]
    elif param == "wind":
        fig.add_trace(go.Scatter(x=m["ym"], y=m["ws2m"], name="Kec. Angin (m/s)", mode="lines", line={"color": "#0d9488", "width": 2.2}))
        y_title = "Kecepatan Angin (m/s)"
        stats += [("Rata-rata", f"{dff['ws2m'].mean():.2f} m/s"), ("Maksimum", f"{dff['ws2m'].max():.2f} m/s")]
    elif param == "rad":
        fig.add_trace(go.Scatter(x=m["ym"], y=m["radiation"], name="Radiasi Matahari", mode="lines", fill="tozeroy", fillcolor="rgba(245,158,11,0.12)", line={"color": "#d97706", "width": 2.2}))
        y_title = "Radiasi (MJ/m²/hari)"
        stats += [("Rata-rata", f"{dff['radiation'].mean():.2f}"), ("Maksimum", f"{dff['radiation'].max():.2f}")]
    elif param == "et0":
        col_et0 = "et0" if "et0" in dff and dff["et0"].notna().any() else None
        if col_et0:
            fig.add_trace(go.Scatter(x=m["ym"], y=m["et0"], name="ET₀ (mm/hari)", mode="lines", line={"color": "#16a34a", "width": 2.2}))
            stats += [("Rata-rata ET₀", f"{dff['et0'].mean():.2f} mm/hr")]
        else:
            fig.add_annotation(text="Kolom ET₀ belum tersedia (isi tabel micromet_daily di Supabase).", showarrow=False, font={"color": "#64748b"})
        y_title = "ET₀ (mm/hari)"
    elif param == "pres":
        fig.add_trace(go.Scatter(x=m["ym"], y=m["pressure"], name="Tekanan Udara", mode="lines", line={"color": "#6366f1", "width": 2.2}))
        y_title = "Tekanan (kPa / hPa)"
        stats += [("Rata-rata", f"{dff['pressure'].mean():.2f}")]
    elif param == "prec":
        fig.add_trace(go.Bar(x=m["ym"], y=m["prec_nasa"], name="CH NASA POWER (mm/hr)", marker_color="#0284c7", opacity=0.75))
        df_c, _ = _get_chirps()
        if not df_c.empty:
            dc = df_c[(df_c["year"] >= year_range[0]) & (df_c["year"] <= year_range[1])].copy()
            if not dc.empty:
                dc["ym"] = dc["date"].dt.to_period("M").dt.to_timestamp()
                mc = dc.groupby("ym", as_index=False)["rainfall"].mean()
                fig.add_trace(go.Scatter(x=mc["ym"], y=mc["rainfall"], name="CHIRPS (mm/hr)", mode="lines", line={"color": "#dc2626", "width": 2.0}))
        y_title = "Curah Hujan (mm/hari)"
        stats += [("Rata-rata NASA", f"{dff['prec_nasa'].mean():.2f} mm/hr"), ("Maks Harian NASA", f"{dff['prec_nasa'].max():.1f} mm")]

    fig.update_layout(
        margin={"t": 20, "b": 35, "l": 50, "r": 25},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="#ffffff",
        yaxis={"gridcolor": "#f1f5f9", "title": y_title},
        xaxis={"gridcolor": "#f8fafc"},
        legend={"orientation": "h", "y": 1.12},
        font={"family": "Plus Jakarta Sans", "color": "#334155"},
    )

    cards = [
        html.Div([
            html.Div(lbl, style={"fontSize": "11px", "color": "#64748b", "fontWeight": "600"}),
            html.Div(val, style={"fontSize": "15px", "fontWeight": "800", "color": "#0f172a", "marginTop": "2px"}),
        ], className="lido-card", style={"padding": "12px 18px", "flex": "1", "minWidth": "170px"})
        for lbl, val in stats
    ]
    return fig, cards


# ── MAP BASEMAP & LAYERS ──────────────────────────────────────────────────────
@app.callback(
    Output("basemap-tile", "url"),
    Output("btn-basemap-sat", "style"),
    Output("btn-basemap-osm", "style"),
    Output("btn-basemap-topo", "style"),
    Input("btn-basemap-sat", "n_clicks"),
    Input("btn-basemap-osm", "n_clicks"),
    Input("btn-basemap-topo", "n_clicks"),
)
def switch_basemap(n_sat, n_osm, n_topo):
    ctx = dash.callback_context
    tid = ctx.triggered[0]["prop_id"].split(".")[0] if ctx.triggered else "btn-basemap-sat"
    urls = {
        "btn-basemap-sat": "https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}",
        "btn-basemap-osm": "https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
        "btn-basemap-topo": "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
    }
    return (
        urls.get(tid, urls["btn-basemap-sat"]),
        _basemap_btn_style(tid == "btn-basemap-sat"),
        _basemap_btn_style(tid == "btn-basemap-osm"),
        _basemap_btn_style(tid == "btn-basemap-topo"),
    )


@app.callback(
    Output("layer-banjir", "children"),
    Output("btn-layer-banjir", "style"),
    Input("btn-layer-banjir", "n_clicks"),
    Input("store-risiko", "data"),
)
def toggle_banjir(n, risiko):
    active = (n or 0) % 2 == 1
    r = risiko or {}
    col = r.get("warna") or "#0284c7"
    lvl = r.get("level") or "NORMAL"
    if not active:
        return [], _layer_btn_style("#0284c7", False)
    gj = get_zona_luapan_geojson()
    layer = dl.GeoJSON(
        data=gj,
        options={"style": {"color": col, "weight": 2, "dashArray": "5 5", "fillColor": col, "fillOpacity": 0.18}},
        children=[dl.Tooltip(f"🌊 Zona Rawan Luapan Danau Lido → Kampung Tambakan (Status: {lvl})")],
    )
    return [layer], _layer_btn_style(col, True)


@app.callback(Output("layer-tambakan", "children"), Output("btn-layer-tambakan", "style"), Input("btn-layer-tambakan", "n_clicks"))
def toggle_tambakan(n):
    active = (n or 0) % 2 == 1
    if not active:
        return [], _layer_btn_style("#dc2626", False)
    circle = dl.Circle(
        center=[STATIONS_META["KAMPUNG-TAMBAKAN"]["lat"], STATIONS_META["KAMPUNG-TAMBAKAN"]["lon"]],
        radius=250,
        color="#dc2626",
        weight=2,
        dashArray="4 4",
        fillColor="#ef4444",
        fillOpacity=0.14,
        children=[dl.Tooltip("🏘️ Kampung Tambakan — Area Terdampak Luapan Danau Lido")],
    )
    return [circle], _layer_btn_style("#dc2626", True)


# ── BMKG CAP & API HEALTH ─────────────────────────────────────────────────────
@app.callback(Output("bmkg-cap-banner", "children"), Input("interval-cap", "n_intervals"))
def update_cap_banner(_):
    alerts = fetch_bmkg_cap()
    if not alerts:
        return html.Div()
    top = alerts[0]
    return html.Div(
        f"{top['emoji']} Peringatan Dini BMKG Kec. Cigombong ({top['level']}): {top['headline'] or top['event']}",
        style={
            "background": "#fef2f2", "border": f"1px solid {top['color']}",
            "color": "#991b1b", "padding": "10px 16px", "borderRadius": "12px",
            "fontSize": "13px", "fontWeight": "600",
        },
    )


@app.callback(
    Output("health-overall-badge", "children"),
    Output("health-cards", "children"),
    Output("health-checked-at", "children"),
    Input("interval-health", "n_intervals"),
)
def update_health(_):
    data = check_all_apis()
    summary = data["summary"]
    overall = html.Span(
        summary["overall_msg"],
        style={
            "fontSize": "11.5px", "fontWeight": "700", "color": summary["overall_color"],
            "background": f"{summary['overall_color']}18", "padding": "4px 12px", "borderRadius": "999px",
        },
    )
    cards = []
    for item in data["results"].values():
        st = item["status"]
        col = "#16a34a" if st == "online" else ("#d97706" if st == "unknown" else "#dc2626")
        cards.append(html.Div([
            html.Div(item["name"], style={"fontSize": "12.5px", "fontWeight": "700", "color": "#0f172a"}),
            html.Div(f"● {item['label']}", style={"fontSize": "12px", "fontWeight": "600", "color": col, "marginTop": "4px"}),
            html.Div(f"{item['response_ms']} ms", style={"fontSize": "11px", "color": "#64748b", "marginTop": "2px"}),
        ], className="metric-tile"))
    return overall, cards, f"Terakhir diperiksa: {summary['checked_at']}"


@app.callback(
    Output("modal-health-info", "style"),
    Input("btn-health-info", "n_clicks"),
    Input("btn-close-health-info", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_health_modal(n_open, n_close):
    ctx = dash.callback_context
    if ctx.triggered and ctx.triggered[0]["prop_id"].split(".")[0] == "btn-health-info":
        return {"display": "block"}
    return {"display": "none"}


# ── TELEGRAM BUTTONS & AUTO ALERT ─────────────────────────────────────────────
@app.callback(
    Output("telegram-status", "children"),
    Input("btn-test-telegram", "n_clicks"),
    Input("btn-send-telegram", "n_clicks"),
    State("store-risiko", "data"),
    State("store-fused", "data"),
    State("store-stations", "data"),
    prevent_initial_call=True,
)
def handle_tg_buttons(n_test, n_send, risiko, fused, stations):
    ctx = dash.callback_context
    if not ctx.triggered:
        return ""
    btn_id = ctx.triggered[0]["prop_id"].split(".")[0]
    if btn_id == "btn-test-telegram":
        ok, msg = test_bot_connection()
        return html.Span(f"{'✅' if ok else '❌'} {msg}", style={"color": "#16a34a" if ok else "#dc2626", "fontWeight": "600"})
    if btn_id == "btn-send-telegram":
        text = format_flood_alert(risiko or hitung_risiko_banjir(), fused or {}, stations or {})
        ok, msg = send_telegram_message(text)
        return html.Span(f"{'📨' if ok else '❌'} {msg}", style={"color": "#0f766e" if ok else "#dc2626", "fontWeight": "600"})
    return ""


@app.callback(
    Output("store-alert-state", "data"),
    Input("store-risiko", "data"),
    State("store-alert-state", "data"),
    State("store-fused", "data"),
    State("store-stations", "data"),
)
def auto_telegram_alert(risiko, state, fused, stations):
    if not risiko or not get_telegram_token():
        return state
    new_lvl = risiko.get("level", "NORMAL")
    prev_lvl = (state or {}).get("last_level", "NORMAL")
    if new_lvl != prev_lvl and new_lvl in ("WASPADA", "SIAGA", "AWAS"):
        send_telegram_message(format_flood_alert(risiko, fused or {}, stations or {}))
    return {"last_level": new_lvl}


# ─── FLASK ROUTES (WEBHOOK TELEGRAM & PING) ───────────────────────────────────
@server.route("/ping")
def ping():
    return jsonify({"status": "ok", "service": "lido-tambakan-ews", "time_wib": datetime.now(WIB).isoformat()})


@server.route("/telegram-webhook", methods=["POST"])
def telegram_webhook():
    payload = request.get_json(silent=True) or {}
    msg = payload.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    text = msg.get("text", "")
    if chat_id and text:
        stations = get_stations_snapshot()
        owm = fetch_openweathermap()
        bmkg = fetch_bmkg_prakiraan()
        tmrw = fetch_tomorrow_io()
        fused = fuse_weather_sources(stations, owm, bmkg, tmrw)
        awq_online = bool(stations.get("awq1_online", False))
        risiko = hitung_risiko_banjir(
            rain_now=float(fused.get("rain_1h") or 0.0),
            rain_24h=float(stations.get("aws_rain_24h") or 0.0),
            tma_cm=stations.get("tma_cm") if awq_online else None,
            delta_tma_cm=max(float(stations.get("delta_tma_1h") or 0.0), float(stations.get("delta_tma_3h") or 0.0)) if awq_online else 0.0,
            forecast_rain_mm=float(fused.get("tomorrow_6h_rain") or 0.0),
        )
        reply = handle_telegram_command(chat_id, text, risiko, fused, stations, bmkg)
        send_telegram_message(reply, chat_id=chat_id)
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=8051)
