"""
red_alert_il.rest.app
---------------------
Optional FastAPI server exposing the alert API over HTTP and WebSockets.

Install the extra dependencies::

    pip install red-alert-il[rest]

Run the server::

    python -m red_alert_il.rest         # default: 0.0.0.0:8000
    python -m red_alert_il.rest --host 127.0.0.1 --port 9000

Endpoints
---------
GET  /alerts                     → current alerts (JSON)
GET  /alerts?lat=&lon=&radius_km= → GPS-filtered alerts
GET  /alerts?city=               → city-filtered alerts (repeatable)
GET  /alerts?region=             → region-filtered alerts
GET  /health                     → {"status": "ok"}
WS   /alerts/stream              → live push of AlertEvent objects
"""

# mypy: disable-error-code=untyped-decorator

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from ..client import OrefClient
from ..models import Alert, AlertEvent

try:
    from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
    from fastapi.responses import JSONResponse
except ImportError as exc:
    raise ImportError(
        "FastAPI is required for the REST server.\n"
        "Install it with:  pip install red-alert-il[rest]"
    ) from exc

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Shared state
# ---------------------------------------------------------------------------

_client: OrefClient | None = None
_polling_task: asyncio.Task[None] | None = None
_subscribers: list[asyncio.Queue[dict[str, object]]] = []
CITY_QUERY = Query(default_factory=list)
OPTIONAL_STR_QUERY = Query(default=None)
OPTIONAL_FLOAT_QUERY = Query(default=None)
RADIUS_QUERY = Query(default=30.0)


# ---------------------------------------------------------------------------
# App lifecycle
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global _client, _polling_task
    _client = OrefClient()
    await _client.__aenter__()

    @_client.on("alert_start")
    async def _push_start(event: AlertEvent) -> None:
        await _broadcast({"event": "alert_start", **_serialise_event(event)})

    @_client.on("alert_end")
    async def _push_end(event: AlertEvent) -> None:
        await _broadcast({"event": "alert_end", **_serialise_event(event)})

    @_client.on("alert_update")
    async def _push_update(event: AlertEvent) -> None:
        await _broadcast({"event": "alert_update", **_serialise_event(event)})

    # Start polling in the background
    _polling_task = asyncio.create_task(_client.start_polling())

    yield

    if _polling_task is not None:
        _polling_task.cancel()
        with suppress(asyncio.CancelledError):
            await _polling_task
        _polling_task = None
    await _client.__aexit__(None, None, None)
    _client = None


app = FastAPI(
    title="red-alert-il REST API",
    description="Live Pikud Haoref (Home Front Command) alert data",
    version="0.1.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/alerts")
async def get_alerts(
    city: list[str] = CITY_QUERY,
    region: str | None = OPTIONAL_STR_QUERY,
    lat: float | None = OPTIONAL_FLOAT_QUERY,
    lon: float | None = OPTIONAL_FLOAT_QUERY,
    radius_km: float = RADIUS_QUERY,
) -> JSONResponse:
    assert _client is not None
    alerts = await _client.get_alerts(
        cities=city or None,
        region=region,
        lat=lat,
        lon=lon,
        radius_km=radius_km,
    )
    return JSONResponse(content=[_serialise_alert(a) for a in alerts])


@app.websocket("/alerts/stream")
async def alerts_stream(ws: WebSocket) -> None:
    await ws.accept()
    queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()
    _subscribers.append(queue)
    try:
        while True:
            payload = await queue.get()
            await ws.send_text(json.dumps(payload, default=str))
    except WebSocketDisconnect:
        pass
    finally:
        _subscribers.remove(queue)


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------

def _serialise_alert(alert: Alert) -> dict[str, object]:
    return {
        "id": alert.id,
        "type": alert.type.value,
        "cities_he": alert.cities_he,
        "cities_en": alert.cities_en,
        "instructions_he": alert.instructions_he,
        "received_at": alert.received_at.isoformat(),
        "cities": [
            {
                "name_he": c.name_he,
                "name_en": c.name_en,
                "region_he": c.region_he,
                "lat": c.lat,
                "lon": c.lon,
                "countdown": c.countdown,
            }
            for c in alert.cities
        ],
    }


def _serialise_event(event: AlertEvent) -> dict[str, object]:
    return {
        "alert": _serialise_alert(event.alert),
        "started_at": event.started_at.isoformat(),
        "ended_at": event.ended_at.isoformat() if event.ended_at else None,
        "duration_seconds": event.duration_seconds,
        "previous_cities_he": event.previous_cities_he,
    }


async def _broadcast(payload: dict[str, object]) -> None:
    for q in list(_subscribers):
        await q.put(payload)
