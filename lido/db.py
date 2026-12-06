"""Akses Supabase lewat REST API (PostgREST) memakai service_role key.

Hanya untuk dipakai di server/worker. Jangan pernah memakai service_role key
di kode yang dikirim ke browser.
"""
from __future__ import annotations

import logging
from typing import Any

import requests

log = logging.getLogger(__name__)


class SupabaseError(RuntimeError):
    """Permintaan ke Supabase gagal."""


class SupabaseDB:
    def __init__(self, url: str, service_key: str, *, timeout: float = 30.0) -> None:
        self._base = f"{url.rstrip('/')}/rest/v1"
        self._timeout = timeout
        self._session = requests.Session()
        self._session.headers.update(
            {
                "apikey": service_key,
                "Authorization": f"Bearer {service_key}",
                "Content-Type": "application/json",
            }
        )

    def upsert(
        self,
        table: str,
        rows: list[dict[str, Any]],
        *,
        on_conflict: str,
        ignore_duplicates: bool = False,
        return_rows: bool = False,
    ) -> list[dict[str, Any]]:
        """Insert banyak baris sekaligus.

        ignore_duplicates=False -> baris yang sudah ada DIPERBARUI (hanya kolom yang dikirim).
        ignore_duplicates=True  -> baris yang sudah ada dibiarkan; dengan return_rows=True
                                   yang dikembalikan hanya baris yang benar-benar baru.
        Semua baris dalam satu panggilan harus punya kunci (kolom) yang sama.
        """
        if not rows:
            return []
        prefer = ",".join(
            [
                "resolution=ignore-duplicates" if ignore_duplicates else "resolution=merge-duplicates",
                "return=representation" if return_rows else "return=minimal",
            ]
        )
        resp = self._send(
            "POST",
            table,
            params={"on_conflict": on_conflict},
            json=rows,
            headers={"Prefer": prefer},
        )
        self._check(resp, f"upsert ke {table}")
        if return_rows and resp.content:
            data = resp.json()
            return data if isinstance(data, list) else []
        return []

    def select(self, table: str, **params: str) -> list[dict[str, Any]]:
        """GET baris. Contoh: select("lido_stations", select="code,status", code="eq.AWS-LIDO-01")."""
        resp = self._send("GET", table, params=params)
        self._check(resp, f"select dari {table}")
        data = resp.json()
        return data if isinstance(data, list) else []

    def close(self) -> None:
        self._session.close()

    def __enter__(self) -> "SupabaseDB":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ---- internal ---------------------------------------------------

    def _send(self, method: str, table: str, **kwargs: Any) -> requests.Response:
        try:
            return self._session.request(
                method, f"{self._base}/{table}", timeout=self._timeout, **kwargs
            )
        except requests.RequestException as exc:
            raise SupabaseError(
                f"Tidak bisa menghubungi Supabase ({type(exc).__name__}). Cek SUPABASE_URL dan koneksi."
            ) from None

    @staticmethod
    def _check(resp: requests.Response, action: str) -> None:
        if resp.ok:
            return
        hint = ""
        if resp.status_code in (401, 403):
            hint = " Cek SUPABASE_SERVICE_KEY (harus service_role key, bukan anon key)."
        elif resp.status_code == 404:
            hint = " Tabel tidak ditemukan: sudah menjalankan schema.sql di project Supabase ini?"
        raise SupabaseError(f"{action} gagal: HTTP {resp.status_code} {resp.text[:300]}{hint}")
