"""Pembacaan konfigurasi dari environment variable / file .env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

# Nilai yang diawali ini dianggap "belum diisi" (placeholder dari .env.example).
PLACEHOLDER_PREFIX = "GANTI_"
MIN_POLL_INTERVAL = 60


class SettingsError(RuntimeError):
    """Konfigurasi tidak lengkap atau tidak valid."""


@dataclass(frozen=True)
class Settings:
    # Kunci rahasia: repr=False supaya tidak ikut tercetak di log/traceback.
    lido_api_key: str = field(repr=False)
    lido_base_url: str
    supabase_url: str
    supabase_service_key: str = field(repr=False)
    telegram_bot_token: str = field(default="", repr=False)
    telegram_ops_chat_id: str = ""
    poll_interval_seconds: int = 300


def _get(name: str, *, required: bool) -> str:
    value = os.getenv(name, "").strip()
    if value.startswith(PLACEHOLDER_PREFIX):
        value = ""
    if required and not value:
        raise SettingsError(f"Variabel {name} belum diisi (cek file .env)")
    return value


def load_settings(*, need_db: bool = True, load_env_file: bool = True) -> Settings:
    """Baca konfigurasi.

    need_db=False dipakai untuk --dry-run: hanya LIDO_API_KEY yang wajib.
    Variabel yang sudah ada di environment (mis. di Render) tidak ditimpa .env.
    """
    if load_env_file:
        load_dotenv()

    supabase_url = _get("SUPABASE_URL", required=need_db).rstrip("/")
    if supabase_url and not supabase_url.startswith(("https://", "http://")):
        raise SettingsError("SUPABASE_URL harus diawali https://")

    raw_interval = _get("POLL_INTERVAL_SECONDS", required=False) or "300"
    try:
        interval = int(raw_interval)
    except ValueError:
        raise SettingsError("POLL_INTERVAL_SECONDS harus berupa angka") from None
    if interval < MIN_POLL_INTERVAL:
        raise SettingsError(
            f"POLL_INTERVAL_SECONDS minimal {MIN_POLL_INTERVAL} detik "
            "(batas API: 60 request per 60 detik)"
        )

    return Settings(
        lido_api_key=_get("LIDO_API_KEY", required=True),
        lido_base_url=(_get("LIDO_BASE_URL", required=False) or "https://api.lidobageur.id").rstrip("/"),
        supabase_url=supabase_url,
        supabase_service_key=_get("SUPABASE_SERVICE_KEY", required=need_db),
        telegram_bot_token=_get("TELEGRAM_BOT_TOKEN", required=False),
        telegram_ops_chat_id=_get("TELEGRAM_OPS_CHAT_ID", required=False),
        poll_interval_seconds=interval,
    )
