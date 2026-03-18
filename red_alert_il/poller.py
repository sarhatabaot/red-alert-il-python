"""
red_alert_il.poller
-------------------
Internal polling loop and alert change-detection engine.

Emits three event types to registered async handlers:
  - alert_start  : a new alert ID appeared that was not in the previous poll
  - alert_end    : a previously-seen alert ID is no longer present
  - alert_update : an alert with the same ID now has a different city list
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine

import httpx

from .cities import CityStore
from .exceptions import NetworkError, OutsideIsraelError, ParseError
from .geo import cities_within_radius
from .models import (
    CATEGORY_TO_TYPE,
    Alert,
    AlertEvent,
    AlertType,
    City,
)

log = logging.getLogger(__name__)

ALERTS_URL = "https://www.oref.org.il/WarningMessages/alert/alerts.json"

HEADERS = {
    "Referer": "https://www.oref.org.il/",
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json",
}

EventHandler = Callable[[AlertEvent], Coroutine[Any, Any, None]]


class Poller:
    """
    Manages the async polling loop and alert state.

    Not intended for direct use — interact via OrefClient.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        city_store: CityStore,
        city_translations: dict[str, str],
        coord_overrides: dict[str, tuple[float, float]],
        interval: int,
    ) -> None:
        self._http = client
        self._city_store = city_store
        self._translations = city_translations
        self._coord_overrides = coord_overrides
        self._interval = interval

        # alert_id → (Alert, started_at)
        self._active: dict[str, tuple[Alert, datetime]] = {}

        # event name → list of handlers
        self._handlers: dict[str, list[EventHandler]] = {
            "alert_start":  [],
            "alert_end":    [],
            "alert_update": [],
            "error":        [],
        }

        self._task: asyncio.Task | None = None
        self._running = False

    # ------------------------------------------------------------------
    # Handler registration
    # ------------------------------------------------------------------

    def on(self, event: str, handler: EventHandler) -> None:
        if event not in self._handlers:
            raise ValueError(f"Unknown event '{event}'. Valid: {list(self._handlers)}")
        self._handlers[event].append(handler)

    # ------------------------------------------------------------------
    # Start / stop
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.ensure_future(self._loop())

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    async def _loop(self) -> None:
        while self._running:
            try:
                raw_alerts = await self._fetch()
                await self._city_store.ensure_loaded(self._http)
                await self._process(raw_alerts)
            except Exception as exc:
                await self._emit_error(exc)
            await asyncio.sleep(self._interval)

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------

    async def _fetch(self) -> list[dict[str, Any]]:
        try:
            resp = await self._http.get(ALERTS_URL, headers=HEADERS, timeout=10)
        except httpx.ConnectError as exc:
            raise NetworkError("Could not connect to oref.org.il. Are you in Israel?", exc) from exc
        except httpx.TimeoutException as exc:
            raise NetworkError("Request to oref.org.il timed out", exc) from exc
        except httpx.RequestError as exc:
            raise NetworkError(f"Network error: {exc}", exc) from exc

        if resp.status_code == 403:
            raise OutsideIsraelError(
                "oref.org.il returned 403 Forbidden. "
                "The API is only accessible from Israeli IP addresses."
            )

        # 204 = no active alerts
        if resp.status_code == 204 or not resp.content.strip():
            return []

        if resp.status_code != 200:
            raise NetworkError(f"Unexpected HTTP {resp.status_code} from oref.org.il")

        try:
            text = resp.content.decode("utf-8-sig").strip()
            if not text:
                return []
            data = resp.json()
        except Exception as exc:
            raise ParseError("Failed to parse oref.org.il response", resp.content) from exc

        return data if isinstance(data, list) else [data]

    # ------------------------------------------------------------------
    # Change detection
    # ------------------------------------------------------------------

    async def _process(self, raw_alerts: list[dict[str, Any]]) -> None:
        now = datetime.now(timezone.utc)
        current_ids: set[str] = set()

        for raw in raw_alerts:
            if not raw:
                continue
            alert = self._parse_alert(raw, now)
            current_ids.add(alert.id)

            if alert.id not in self._active:
                # Brand-new alert
                self._active[alert.id] = (alert, now)
                await self._emit("alert_start", AlertEvent(alert=alert, started_at=now))

            else:
                prev_alert, started_at = self._active[alert.id]
                prev_cities = set(prev_alert.cities_he)
                curr_cities = set(alert.cities_he)

                if prev_cities != curr_cities:
                    # Same alert, different city list
                    self._active[alert.id] = (alert, started_at)
                    await self._emit(
                        "alert_update",
                        AlertEvent(
                            alert=alert,
                            started_at=started_at,
                            previous_cities_he=list(prev_cities),
                        ),
                    )

        # Alerts that disappeared since last poll → ended
        for gone_id in set(self._active) - current_ids:
            prev_alert, started_at = self._active.pop(gone_id)
            await self._emit(
                "alert_end",
                AlertEvent(alert=prev_alert, started_at=started_at, ended_at=now),
            )

    # ------------------------------------------------------------------
    # Alert parsing + city enrichment
    # ------------------------------------------------------------------

    def _parse_alert(self, raw: dict[str, Any], received_at: datetime) -> Alert:
        category = raw.get("cat") or raw.get("category")
        alert_type = (
            CATEGORY_TO_TYPE.get(int(category), AlertType.unknown)
            if category is not None
            else AlertType.unknown
        )

        cities_he: list[str] = raw.get("data", [])
        cities = self._enrich_cities(cities_he)

        return Alert(
            id=str(raw.get("id", "")),
            type=alert_type,
            cities_he=cities_he,
            cities=cities,
            instructions_he=raw.get("desc", ""),
            received_at=received_at,
        )

    def _enrich_cities(self, names_he: list[str]) -> list[City]:
        cities: list[City] = []
        all_city_data = self._city_store.get_all()

        for name_he in names_he:
            record = all_city_data.get(name_he, {})
            name_en = self._translations.get(name_he)

            # Resolve coordinates
            lat = lon = None
            if name_he in self._coord_overrides:
                lat, lon = self._coord_overrides[name_he]
            elif record.get("lat") and record.get("lon"):
                try:
                    lat, lon = float(record["lat"]), float(record["lon"])
                except (TypeError, ValueError):
                    pass

            cities.append(City(
                name_he=name_he,
                name_en=name_en,
                region_he=record.get("areaname"),
                lat=lat,
                lon=lon,
                countdown=record.get("migun_time"),
            ))

        return cities

    # ------------------------------------------------------------------
    # Event emission
    # ------------------------------------------------------------------

    async def _emit(self, event: str, payload: AlertEvent) -> None:
        for handler in self._handlers[event]:
            try:
                await handler(payload)
            except Exception as exc:
                log.exception("Handler for '%s' raised an exception: %s", event, exc)

    async def _emit_error(self, exc: Exception) -> None:
        log.error("Poller error: %s", exc)
        # Re-use AlertEvent shape isn't appropriate for errors, so we call
        # error handlers directly with the raw exception.
        for handler in self._handlers["error"]:
            try:
                await handler(exc)  # type: ignore[arg-type]
            except Exception:
                pass

    # ------------------------------------------------------------------
    # One-shot fetch (used by OrefClient.get_alert)
    # ------------------------------------------------------------------

    async def fetch_once(
        self,
        cities_filter: list[str] | None = None,
        region_filter: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
        radius_km: float = 30.0,
    ) -> list[Alert]:
        """Fetch current alerts once without starting the polling loop."""
        await self._city_store.ensure_loaded(self._http)
        raw_alerts = await self._fetch()
        now = datetime.now(timezone.utc)

        alerts: list[Alert] = []
        for raw in raw_alerts:
            if not raw:
                continue
            alert = self._parse_alert(raw, now)

            if not self._matches_filter(alert, cities_filter, region_filter, lat, lon, radius_km):
                continue

            alerts.append(alert)

        return alerts

    def _matches_filter(
        self,
        alert: Alert,
        cities_filter: list[str] | None,
        region_filter: str | None,
        lat: float | None,
        lon: float | None,
        radius_km: float,
    ) -> bool:
        """Return True if the alert passes all active filters."""
        # GPS filter
        if lat is not None and lon is not None:
            nearby = set(
                cities_within_radius(lat, lon, radius_km, self._city_store.get_all(), self._coord_overrides)
            )
            if not any(c in nearby for c in alert.cities_he):
                return False

        # City name filter (Hebrew or English)
        if cities_filter:
            # Expand English names to Hebrew via reverse translation map
            rev = {v: k for k, v in self._translations.items()}
            normalised = {rev.get(c, c) for c in cities_filter}
            if not any(c in normalised for c in alert.cities_he):
                return False

        # Region filter
        if region_filter:
            city_data = self._city_store.get_all()
            in_region = {
                name for name, rec in city_data.items()
                if rec.get("areaname") == region_filter
            }
            if not any(c in in_region for c in alert.cities_he):
                return False

        return True
