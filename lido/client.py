"""Klien untuk API LIDO (https://api.lidobageur.id).

Aturan penanganan error mengikuti dokumen API bagian 9.3:
  - 4xx = masalah di sisi klien -> JANGAN retry buta, langsung error.
  - 429 -> tunggu sesuai header Retry-After, lalu coba lagi.
  - 5xx -> retry dengan exponential back-off.
  - Cabang logika berdasarkan error_code, bukan teks message.
"""
from __future__ import annotations

import logging
import random
import time
from typing import Any, Callable, Iterable

import requests

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.lidobageur.id"

# Error 5xx yang percuma di-retry: masalah konfigurasi di sisi server.
NON_RETRYABLE_CODES = frozenset({"CONFIG_ERROR"})

# Jendela rate limit API adalah 60 detik.
DEFAULT_RATE_WINDOW = 60.0


class LidoAPIError(Exception):
    """Error dari API LIDO atau dari jaringan menuju API LIDO."""

    def __init__(
        self,
        http_status: int | None,
        error_code: str,
        message: str,
        retry_after: float | None = None,
    ) -> None:
        prefix = f"HTTP {http_status} " if http_status is not None else ""
        super().__init__(f"{prefix}{error_code}: {message}")
        self.http_status = http_status  # None = kegagalan jaringan (belum ada respons)
        self.error_code = error_code
        self.message = message
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        if self.error_code in NON_RETRYABLE_CODES:
            return False
        if self.http_status is None:
            return True
        return self.http_status == 429 or self.http_status >= 500


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


class LidoClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout: float = 30.0,
        max_retries: int = 3,
        max_retry_after: float = 65.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ValueError("api_key kosong")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries  # jumlah percobaan ulang (total percobaan = 1 + ini)
        self.max_retry_after = max_retry_after
        self._sleep = sleep
        self._session = requests.Session()
        # Kunci dikirim lewat header, BUKAN query string (URL masuk access log).
        self._session.headers.update(
            {
                "X-API-KEY": api_key,
                "Accept": "application/json",
                "User-Agent": "lido-ews/0.1",
            }
        )

    # ---- API publik -------------------------------------------------

    def get_current(self, types: Iterable[str] | None = None) -> dict[str, Any]:
        """GET /v1/current. types: mis. ["AWS", "AWQ"]; None = semua stasiun."""
        params = {"type": ",".join(types)} if types else None
        payload = self._get("/v1/current", params)
        self._require_list(payload, "data")
        return payload

    def get_history(
        self, code: str, date_start: str, date_end: str, interval: str
    ) -> dict[str, Any]:
        """GET /v1/history. Tanggal YYYY-MM-DD (WIB); interval: 5min|hourly|daily|monthly.

        Batas rentang: 5min 31 hari, hourly 92, daily 366, monthly 1096.
        """
        params = {
            "code": code,
            "date_start": date_start,
            "date_end": date_end,
            "interval": interval,
        }
        payload = self._get("/v1/history", params)
        self._require_list(payload, "data")
        return payload

    def close(self) -> None:
        self._session.close()

    def __enter__(self) -> "LidoClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ---- internal ---------------------------------------------------

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        attempt = 0
        while True:
            attempt += 1
            try:
                resp = self._session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                err = LidoAPIError(None, "NETWORK_ERROR", type(exc).__name__)
            else:
                self._log_rate_limit(resp)
                if resp.status_code == 200:
                    return self._parse_success(resp)
                err = self._error_from_response(resp)

            if not err.retryable or attempt > self.max_retries:
                raise err
            delay = self._delay_for(err, attempt)
            if delay is None:
                raise err
            log.warning(
                "API LIDO gagal (%s). Percobaan %d dari %d, tunggu %.1f detik.",
                err,
                attempt,
                self.max_retries + 1,
                delay,
            )
            self._sleep(delay)

    def _delay_for(self, err: LidoAPIError, attempt: int) -> float | None:
        """Lama tunggu sebelum percobaan berikutnya; None = jangan menunggu, langsung gagal."""
        if err.http_status == 429:
            wait = err.retry_after if err.retry_after is not None else DEFAULT_RATE_WINDOW
            if wait > self.max_retry_after:
                return None
            return wait + 0.5  # margin kecil
        # exponential back-off: 1, 2, 4, ... detik (maks 30) + jitter
        return min(2 ** (attempt - 1), 30) + random.uniform(0, 0.5)

    @staticmethod
    def _error_from_response(resp: requests.Response) -> LidoAPIError:
        try:
            body = resp.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            body = {}
        return LidoAPIError(
            resp.status_code,
            str(body.get("error_code") or f"HTTP_{resp.status_code}"),
            str(body.get("message") or resp.reason or "tanpa pesan"),
            _parse_retry_after(resp.headers.get("Retry-After")),
        )

    @staticmethod
    def _parse_success(resp: requests.Response) -> dict[str, Any]:
        try:
            body = resp.json()
        except ValueError:
            raise LidoAPIError(200, "INVALID_RESPONSE", "Respons bukan JSON") from None
        if not isinstance(body, dict):
            raise LidoAPIError(200, "INVALID_RESPONSE", "Respons bukan objek JSON")
        return body

    @staticmethod
    def _require_list(payload: dict[str, Any], key: str) -> None:
        if not isinstance(payload.get(key), list):
            raise LidoAPIError(200, "INVALID_RESPONSE", f"Field '{key}' tidak ada atau bukan array")

    @staticmethod
    def _log_rate_limit(resp: requests.Response) -> None:
        remaining = resp.headers.get("X-RateLimit-Remaining")
        try:
            if remaining is not None and int(remaining) <= 5:
                log.warning("Sisa kuota rate limit API LIDO tinggal %s request.", remaining)
        except ValueError:
            pass
