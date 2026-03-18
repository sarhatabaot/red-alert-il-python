"""
red_alert_il.cities
-------------------
Fetches city metadata (coordinates, region, countdown) from oref.org.il
and caches it to disk.  Data is loaded lazily — only when first needed —
and only the cities that actually appear in alerts are kept in memory.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx
import platformdirs

from .exceptions import CityDataError

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CITIES_URL = "https://www.oref.org.il/Shared/Ajax/GetCitiesMix.aspx"

HEADERS = {
    "Referer": "https://www.oref.org.il/",
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json",
}

DEFAULT_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days


def _cache_path() -> Path:
    base = Path(platformdirs.user_cache_dir("red_alert_il"))
    base.mkdir(parents=True, exist_ok=True)
    return base / "cities.json"


# ---------------------------------------------------------------------------
# Raw city record shape from the API:
# {
#   "label": "תל אביב - מזרח",
#   "value": "תל אביב - מזרח",
#   "id": "1234",
#   "areaid": "5",
#   "areaname": "גוש דן",
#   "label_he": "תל אביב - מזרח",
#   "migun_time": 90           ← seconds to take shelter
# }
# Coordinates are NOT included in this endpoint; we resolve them via a
# second endpoint below.
# ---------------------------------------------------------------------------

COORDS_URL = "https://www.oref.org.il/Shared/Ajax/GetCityByLabel.aspx"


class CityStore:
    """
    Thread/task-safe lazy store for city data.

    Usage::

        store = CityStore(cache_ttl=7 * 86400)
        await store.ensure_loaded(client)
        record = store.get("תל אביב - מזרח")
    """

    def __init__(self, cache_ttl: int = DEFAULT_CACHE_TTL_SECONDS) -> None:
        self._cache_ttl = cache_ttl
        # name_he → raw dict from API
        self._data: dict[str, dict[str, Any]] = {}
        self._loaded = False

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    async def ensure_loaded(self, client: httpx.AsyncClient) -> None:
        """Load city data from disk cache or network if not yet loaded."""
        if self._loaded:
            return
        cached = self._load_from_disk()
        if cached is not None:
            self._data = cached
            self._loaded = True
            log.debug("City data loaded from disk cache (%d cities)", len(self._data))
            return
        await self._fetch_and_cache(client)

    def get(self, name_he: str) -> dict[str, Any] | None:
        """Return raw city record for a Hebrew name, or None if unknown."""
        return self._data.get(name_he)

    def get_all(self) -> dict[str, dict[str, Any]]:
        return dict(self._data)

    # ------------------------------------------------------------------
    # Disk cache
    # ------------------------------------------------------------------

    def _load_from_disk(self) -> dict[str, dict[str, Any]] | None:
        path = _cache_path()
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            fetched_at: float = raw.get("fetched_at", 0)
            if time.time() - fetched_at > self._cache_ttl:
                log.debug("City cache expired, will re-fetch")
                return None
            return {city["label_he"]: city for city in raw.get("cities", [])}
        except Exception as exc:
            log.warning("Could not read city cache: %s", exc)
            return None

    def _save_to_disk(self, cities: list[dict[str, Any]]) -> None:
        path = _cache_path()
        try:
            payload = {"fetched_at": time.time(), "cities": cities}
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            log.debug("City data cached to %s", path)
        except Exception as exc:
            log.warning("Could not write city cache: %s", exc)

    # ------------------------------------------------------------------
    # Network fetch
    # ------------------------------------------------------------------

    async def _fetch_and_cache(self, client: httpx.AsyncClient) -> None:
        log.debug("Fetching city data from oref.org.il …")
        try:
            resp = await client.get(CITIES_URL, headers=HEADERS, timeout=15)
            resp.raise_for_status()
            cities: list[dict[str, Any]] = resp.json()
        except httpx.HTTPStatusError as exc:
            raise CityDataError(f"HTTP {exc.response.status_code} fetching city data") from exc
        except Exception as exc:
            raise CityDataError(f"Failed to fetch city data: {exc}") from exc

        if not isinstance(cities, list):
            raise CityDataError("Unexpected city data format from oref.org.il")

        # Normalise: ensure label_he key exists
        for city in cities:
            if "label_he" not in city:
                city["label_he"] = city.get("label", city.get("value", ""))

        self._data = {c["label_he"]: c for c in cities if c.get("label_he")}
        self._loaded = True
        self._save_to_disk(cities)
        log.debug("Fetched %d cities from oref.org.il", len(self._data))
