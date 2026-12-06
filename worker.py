#!/usr/bin/env python
"""Entry point worker: ambil data terbaru API LIDO lalu simpan ke Supabase.

Contoh:
    python worker.py --dry-run -v   # tes API saja, tanpa database
    python worker.py                # sekali jalan (untuk cron)
    python worker.py --loop         # terus-menerus tiap POLL_INTERVAL_SECONDS (untuk pengembangan lokal)

Kode keluar: 0 = sukses, 1 = gagal saat polling, 2 = konfigurasi salah.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time

from lido.client import LidoAPIError, LidoClient
from lido.db import SupabaseDB, SupabaseError
from lido.poller import poll_once
from lido.settings import SettingsError, load_settings

log = logging.getLogger("worker")


def run_cycle(client: LidoClient, db: SupabaseDB | None) -> bool:
    """Satu siklus polling. Mengembalikan True bila sukses."""
    try:
        s = poll_once(client, db)
    except (LidoAPIError, SupabaseError) as exc:
        log.error("Siklus gagal: %s", exc)
        return False

    if db is not None:
        log.info(
            "Selesai: %d stasiun, %d pembacaan baru dari %d di respons.",
            s.stations,
            s.new_readings,
            s.readings_found,
        )
    if s.stale_stations:
        log.warning("Data lebih tua dari 60 menit: %s", ", ".join(s.stale_stations))
    if s.stations_without_reading:
        log.warning("Tanpa pembacaan: %s", ", ".join(s.stations_without_reading))
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Worker polling API LIDO")
    parser.add_argument("--dry-run", action="store_true", help="ambil dan tampilkan data, tanpa menulis ke database")
    parser.add_argument("--loop", action="store_true", help="ulangi terus tiap POLL_INTERVAL_SECONDS")
    parser.add_argument("-v", "--verbose", action="store_true", help="tampilkan nilai tiap parameter (DEBUG)")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    try:
        settings = load_settings(need_db=not args.dry_run)
    except SettingsError as exc:
        log.error("%s", exc)
        return 2

    db = None
    if not args.dry_run:
        db = SupabaseDB(settings.supabase_url, settings.supabase_service_key)

    with LidoClient(settings.lido_api_key, settings.lido_base_url) as client:
        if not args.loop:
            return 0 if run_cycle(client, db) else 1
        try:
            while True:
                run_cycle(client, db)  # gagal tidak menghentikan loop; coba lagi siklus berikutnya
                time.sleep(settings.poll_interval_seconds)
        except KeyboardInterrupt:
            log.info("Dihentikan.")
            return 0


if __name__ == "__main__":
    sys.exit(main())
