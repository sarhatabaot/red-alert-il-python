"""
red_alert_il.client
-------------------
The main entry point for red-alert-il.

Quick start::

    import asyncio
    from red_alert_il import OrefClient

    async def main():
        async with OrefClient() as client:

            # One-shot
            alerts = await client.get_alerts()
            print(alerts)

            # Event-driven polling
            @client.on("alert_start")
            async def on_start(event):
                print("🚨", event.alert.type, event.alert.cities_he)

            @client.on("alert_end")
            async def on_end(event):
                print("✅ All clear. Duration:", event.duration_seconds, "s")

            await client.start_polling()

    asyncio.run(main())
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Literal, TypeVar

import httpx

from .cities import CityStore
from .models import Alert
from .poller import AlertHandler, ErrorHandler, Poller

__all__ = ["OrefClient"]

HandlerT = TypeVar("HandlerT", AlertHandler, ErrorHandler)


class OrefClient:
    """
    Async client for the Pikud Haoref (Home Front Command) alert API.

    Parameters
    ----------
    city_translations : dict[str, str], optional
        Mapping of Hebrew city names to English, e.g.::

            {"תל אביב - מזרח": "Tel Aviv East", "פתח תקווה": "Petah Tikva"}

        Translations are applied to all City objects in every alert.
        Any city without an entry will have ``name_en=None``.

    coord_overrides : dict[str, tuple[float, float]], optional
        Precise GPS coordinates for specific cities, e.g.::

            {"פתח תקווה": (32.084, 34.888)}

        Overrides the coordinates resolved from the oref city data.
        Useful for GPS-based filtering on cities whose coordinates
        are missing or inaccurate in the upstream data.

    poll_interval : int
        Seconds between each poll when using ``start_polling()`` (default 5).

    cache_ttl : int
        Seconds before the city data disk cache is considered stale (default 7 days).
    """

    def __init__(
        self,
        city_translations: dict[str, str] | None = None,
        coord_overrides: dict[str, tuple[float, float]] | None = None,
        poll_interval: int = 5,
        cache_ttl: int = 7 * 24 * 60 * 60,
    ) -> None:
        self._translations = city_translations or {}
        self._coord_overrides = coord_overrides or {}
        self._poll_interval = poll_interval

        self._http: httpx.AsyncClient | None = None
        self._city_store = CityStore(cache_ttl=cache_ttl)
        self._poller: Poller | None = None

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    async def __aenter__(self) -> OrefClient:
        self._http = httpx.AsyncClient()
        self._poller = Poller(
            client=self._http,
            city_store=self._city_store,
            city_translations=self._translations,
            coord_overrides=self._coord_overrides,
            interval=self._poll_interval,
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._poller:
            await self._poller.stop()
        if self._http:
            await self._http.aclose()

    # ------------------------------------------------------------------
    # One-shot query
    # ------------------------------------------------------------------

    async def get_alerts(
        self,
        cities: list[str] | None = None,
        region: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
        radius_km: float = 30.0,
    ) -> list[Alert]:
        """
        Fetch currently active alerts once.

        Parameters
        ----------
        cities : list[str], optional
            Filter results to alerts affecting these cities.
            Accepts Hebrew names or English names (if you supplied translations).
        region : str, optional
            Filter to alerts affecting this region (Hebrew region name).
        lat, lon : float, optional
            Filter to alerts affecting cities within *radius_km* of this GPS point.
        radius_km : float
            Search radius for GPS-based filtering (default 30 km).

        Returns
        -------
        list[Alert]
            Active alerts matching all supplied filters. Empty list if none.
        """
        self._ensure_ready()
        return await self._poller.fetch_once(  # type: ignore[union-attr]
            cities_filter=cities,
            region_filter=region,
            lat=lat,
            lon=lon,
            radius_km=radius_km,
        )

    # ------------------------------------------------------------------
    # Event-driven polling
    # ------------------------------------------------------------------

    def on(
        self,
        event: Literal["alert_start", "alert_end", "alert_update", "error"],
    ) -> Callable[[HandlerT], HandlerT]:
        """
        Decorator to register an async handler for a polling event.

        Supported events:
          - ``alert_start``  — new alert detected
          - ``alert_end``    — alert is no longer active
          - ``alert_update`` — same alert, city list changed
          - ``error``        — a polling error occurred (handler receives the exception)

        Example::

            @client.on("alert_start")
            async def handler(event: AlertEvent):
                print(event.alert.type)
        """
        self._ensure_ready()

        def decorator(func: HandlerT) -> HandlerT:
            if event == "error":
                self._poller.on("error", func)  # type: ignore[union-attr]
            else:
                self._poller.on(event, func)  # type: ignore[union-attr]
            return func

        return decorator

    async def start_polling(self) -> None:
        """
        Start the polling loop and block until cancelled.

        Runs indefinitely — call from your main coroutine or wrap with
        ``asyncio.create_task()`` to run concurrently with other work.
        """
        self._ensure_ready()
        self._poller.start()  # type: ignore[union-attr]
        try:
            # Block forever; let callers cancel us
            await asyncio.get_running_loop().create_future()
        except asyncio.CancelledError:
            pass
        finally:
            await self._poller.stop()  # type: ignore[union-attr]

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _ensure_ready(self) -> None:
        if self._http is None or self._poller is None:
            raise RuntimeError(
                "OrefClient must be used as an async context manager.\n"
                "Use: async with OrefClient() as client: ..."
            )
