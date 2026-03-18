"""Tests for the Poller change-detection logic using respx to mock httpx."""
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import respx
import httpx

from red_alert_il.poller import Poller, ALERTS_URL
from red_alert_il.cities import CityStore
from red_alert_il.models import AlertEvent, AlertType


def _make_raw(alert_id="1", cat=1, cities=None, desc="היכנסו למרחב המוגן"):
    return {
        "id": alert_id,
        "cat": cat,
        "data": cities or ["תל אביב - מזרח"],
        "desc": desc,
    }


def _make_poller(http_client):
    store = CityStore()
    store._loaded = True  # skip network fetch for city data
    return Poller(
        client=http_client,
        city_store=store,
        city_translations={},
        coord_overrides={},
        interval=5,
    )


@pytest.fixture
def http_client():
    return httpx.AsyncClient()


@respx.mock
@pytest.mark.asyncio
async def test_alert_start_emitted(http_client):
    respx.get(ALERTS_URL).mock(
        return_value=httpx.Response(200, content=json.dumps([_make_raw()]).encode("utf-8"))
    )

    poller = _make_poller(http_client)
    received: list[AlertEvent] = []

    async def handler(event: AlertEvent):
        received.append(event)

    poller.on("alert_start", handler)
    await poller.fetch_once()  # populates internal state via _process

    # Manually drive _process
    raw = [_make_raw()]
    await poller._process(raw)

    assert len(received) == 1
    assert received[0].alert.type == AlertType.missiles


@respx.mock
@pytest.mark.asyncio
async def test_alert_end_emitted(http_client):
    poller = _make_poller(http_client)
    ended: list[AlertEvent] = []

    async def end_handler(event: AlertEvent):
        ended.append(event)

    poller.on("alert_end", end_handler)

    # Seed active state directly
    from datetime import timezone
    from red_alert_il.models import Alert
    now = datetime.now(timezone.utc)
    alert = Alert(id="99", type=AlertType.missiles, cities_he=["חיפה"], received_at=now)
    poller._active["99"] = (alert, now)

    # Next poll returns empty → alert ended
    await poller._process([])

    assert len(ended) == 1
    assert ended[0].alert.id == "99"
    assert ended[0].ended_at is not None


@respx.mock
@pytest.mark.asyncio
async def test_alert_update_emitted(http_client):
    poller = _make_poller(http_client)
    updated: list[AlertEvent] = []

    async def update_handler(event: AlertEvent):
        updated.append(event)

    poller.on("alert_update", update_handler)

    from red_alert_il.models import Alert
    now = datetime.now(timezone.utc)
    original = Alert(id="5", type=AlertType.missiles, cities_he=["תל אביב"], received_at=now)
    poller._active["5"] = (original, now)

    # Same id, different cities
    raw = [_make_raw(alert_id="5", cities=["תל אביב", "חיפה"])]
    await poller._process(raw)

    assert len(updated) == 1
    assert "חיפה" in updated[0].alert.cities_he
    assert updated[0].previous_cities_he == ["תל אביב"]


@respx.mock
@pytest.mark.asyncio
async def test_no_alert_204(http_client):
    respx.get(ALERTS_URL).mock(return_value=httpx.Response(204))
    poller = _make_poller(http_client)
    result = await poller._fetch()
    assert result == []
