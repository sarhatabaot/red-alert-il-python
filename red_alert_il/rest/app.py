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

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

log = logging.getLogger(__name__)

try:
    from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
    from fastapi.responses import JSONResponse
except ImportError as exc:
    raise ImportError(
        "FastAPI is required for the REST server.\n"
        "Install it with:  pip install red-alert-il[rest]"
    ) from exc

from ..client import OrefClient
from ..models import AlertEvent

# ---------------------------------------------------------------------------
# Shared state
# ---------------------------------------------------------------------------

_client: OrefClient | None = None
_subscribers: list[asyncio.Queue] = []


# ---------------------------------------------------------------------------
# App lifecycle
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[type-arg]
    global _client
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
    asyncio.create_task(_client.start_polling())

    yield

    await _client.__aexit__(None, None, None)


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
    city: list[str] = Query(default=[]),
    region: str | None = Query(default=None),
    lat: float | None = Query(default=None),
    lon: float | None = Query(default=None),
    radius_km: float = Query(default=30.0),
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
    queue: asyncio.Queue = asyncio.Queue()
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

def _serialise_alert(alert: Any) -> dict:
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


def _serialise_event(event: AlertEvent) -> dict:
    return {
        "alert": _serialise_alert(event.alert),
        "started_at": event.started_at.isoformat(),
        "ended_at": event.ended_at.isoformat() if event.ended_at else None,
        "duration_seconds": event.duration_seconds,
        "previous_cities_he": event.previous_cities_he,
    }


async def _broadcast(payload: dict) -> None:
    for q in list(_subscribers):
        await q.put(payload)


# ---------------------------------------------------------------------------
# __main__ entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse

    try:
        import uvicorn
    except ImportError:
        raise ImportError("uvicorn is required. Install with: pip install red-alert-il[rest]")

    parser = argparse.ArgumentParser(description="red-alert-il REST server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    uvicorn.run(
        "red_alert_il.rest.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
