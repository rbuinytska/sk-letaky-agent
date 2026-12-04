"""Shared HTTP client with disk caching, polite rate limiting, and store normalization."""

from __future__ import annotations

import hashlib
import time
import warnings
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

import httpx
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

from src.models import Offer

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "sk-SK,sk;q=0.9,en;q=0.8",
}

_STORE_ALIASES: dict[str, str] = {
    "lidl": "lidl",
    "kaufland": "kaufland",
    "tesco": "tesco",
    "billa": "billa",
    "kraj": "kraj",
    "potraviny kraj": "kraj",
    "kraj potravin": "kraj",
}


def canonical_store_id(raw_store: str | None) -> str | None:
    """Map raw store name to canonical StoreId ('lidl', 'kaufland', 'tesco', 'billa', 'kraj') or None."""
    if not raw_store:
        return None
    cleaned = raw_store.strip().lower()
    for alias, store_id in _STORE_ALIASES.items():
        if cleaned == alias or cleaned.startswith(f"{alias} "):
            return store_id
    return None


def make_soup(html: str) -> BeautifulSoup:
    """Create BeautifulSoup with lxml parser."""
    return BeautifulSoup(html, "lxml")


class CachedHttpClient:
    """Polite HTTP client with disk HTML caching."""

    def __init__(
        self,
        cache_dir: str | Path = "data/cache",
        ttl_hours: int = 12,
        use_cache: bool = True,
        min_delay_sec: float = 0.15,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ttl = timedelta(hours=ttl_hours)
        self.use_cache = use_cache
        self.min_delay_sec = min_delay_sec
        self._last_req_ts = 0.0
        self._client = httpx.Client(
            headers=DEFAULT_HEADERS,
            follow_redirects=True,
            timeout=20.0,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> CachedHttpClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _cache_path(self, url: str, ext: str = ".html") -> Path:
        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
        return self.cache_dir / f"{digest}{ext}"

    def get_text(self, url: str, retries: int = 2) -> str | None:
        """Fetch URL text with disk cache and transient retry. Returns None on 404/403."""
        cpath = self._cache_path(url, ".html")
        if self.use_cache and cpath.exists():
            mtime = datetime.fromtimestamp(cpath.stat().st_mtime)
            if datetime.now() - mtime < self.ttl:
                return cpath.read_text(encoding="utf-8", errors="replace")

        for attempt in range(retries + 1):
            elapsed = time.monotonic() - self._last_req_ts
            if elapsed < self.min_delay_sec:
                time.sleep(self.min_delay_sec - elapsed)
            try:
                resp = self._client.get(url)
                self._last_req_ts = time.monotonic()
                if resp.status_code == 200:
                    cpath.write_text(resp.text, encoding="utf-8", errors="replace")
                    return resp.text
                if resp.status_code in (403, 404, 410):
                    return None
            except httpx.HTTPError:
                if attempt >= retries:
                    raise
                time.sleep(0.5 * (attempt + 1))
        return None

    def get_bytes(self, url: str, ext: str = ".bin", retries: int = 2) -> bytes | None:
        """Fetch binary content (e.g. flyer PDF) with disk cache and transient retry."""
        cpath = self._cache_path(url, ext)
        if self.use_cache and cpath.exists():
            mtime = datetime.fromtimestamp(cpath.stat().st_mtime)
            if datetime.now() - mtime < self.ttl:
                return cpath.read_bytes()

        for attempt in range(retries + 1):
            elapsed = time.monotonic() - self._last_req_ts
            if elapsed < self.min_delay_sec:
                time.sleep(self.min_delay_sec - elapsed)
            try:
                resp = self._client.get(url, timeout=60.0)
                self._last_req_ts = time.monotonic()
                if resp.status_code == 200:
                    cpath.write_bytes(resp.content)
                    return resp.content
                if resp.status_code in (403, 404, 410):
                    return None
            except httpx.HTTPError:
                if attempt >= retries:
                    raise
                time.sleep(0.5 * (attempt + 1))
        return None


class SourceAdapter(Protocol):
    name: str

    def fetch_offers(
        self,
        client: CachedHttpClient,
        enabled_stores: set[str],
        owned_loyalty_cards: set[str],
        query_slugs: list[str],
    ) -> tuple[list[Offer], list[str]]:
        """Fetch offers and return (offers, warnings)."""
        ...
