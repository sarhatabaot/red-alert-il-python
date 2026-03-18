"""Tests for the Poller change-detection logic using respx to mock httpx."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest
import respx

from red_alert_il.cities import CityStore
from red_alert_il.models import Alert, AlertEvent, AlertType
from red_alert_il.poller import ALERTS_URL, Poller


def _make_raw(
    alert_id: str = "1",
    cat: int = 1,
    cities: list[str] | None = None,
    desc: str = "היכנסו למרחב המוגן",
) -> dict[str, object]:
    return {
        "id": alert_id,
        "cat": cat,
        "data": cities or ["תל אביב - מזרח"],
        "desc": desc,
    }


def _make_poller(http_client: httpx.AsyncClient) -> Poller:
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
async def http_client() -> httpx.AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


@respx.mock
@pytest.mark.asyncio
async def test_alert_start_emitted(http_client: httpx.AsyncClient) -> None:
    respx.get(ALERTS_URL).mock(
        return_value=httpx.Response(200, content=json.dumps([_make_raw()]).encode("utf-8"))
    )

    poller = _make_poller(http_client)
    received: list[AlertEvent] = []

    async def handler(event: AlertEvent) -> None:
        received.append(event)

    poller.on("alert_start", handler)
    await poller.fetch_once()

    await poller._process([_make_raw()])

    assert len(received) == 1
    assert received[0].alert.type == AlertType.missiles


@respx.mock
@pytest.mark.asyncio
async def test_alert_end_emitted(http_client: httpx.AsyncClient) -> None:
    poller = _make_poller(http_client)
    ended: list[AlertEvent] = []

    async def end_handler(event: AlertEvent) -> None:
        ended.append(event)

    poller.on("alert_end", end_handler)

    now = datetime.now(UTC)
    alert = Alert(id="99", type=AlertType.missiles, cities_he=["חיפה"], received_at=now)
    poller._active["99"] = (alert, now)

    await poller._process([])

    assert len(ended) == 1
    assert ended[0].alert.id == "99"
    assert ended[0].ended_at is not None


@respx.mock
@pytest.mark.asyncio
async def test_alert_update_emitted(http_client: httpx.AsyncClient) -> None:
    poller = _make_poller(http_client)
    updated: list[AlertEvent] = []

    async def update_handler(event: AlertEvent) -> None:
        updated.append(event)

    poller.on("alert_update", update_handler)

    now = datetime.now(UTC)
    original = Alert(id="5", type=AlertType.missiles, cities_he=["תל אביב"], received_at=now)
    poller._active["5"] = (original, now)

    await poller._process([_make_raw(alert_id="5", cities=["תל אביב", "חיפה"])])

    assert len(updated) == 1
    assert "חיפה" in updated[0].alert.cities_he
    assert updated[0].previous_cities_he == ["תל אביב"]


@respx.mock
@pytest.mark.asyncio
async def test_no_alert_204(http_client: httpx.AsyncClient) -> None:
    respx.get(ALERTS_URL).mock(return_value=httpx.Response(204))
    poller = _make_poller(http_client)
    result = await poller._fetch()
    assert result == []


@respx.mock
@pytest.mark.asyncio
async def test_fetch_handles_utf8_bom(http_client: httpx.AsyncClient) -> None:
    payload = json.dumps([_make_raw()]).encode("utf-8")
    respx.get(ALERTS_URL).mock(return_value=httpx.Response(200, content=b"\xef\xbb\xbf" + payload))

    poller = _make_poller(http_client)
    result = await poller._fetch()

    assert result[0]["id"] == "1"


@pytest.mark.asyncio
async def test_error_handler_receives_exception(http_client: httpx.AsyncClient) -> None:
    poller = _make_poller(http_client)
    received: list[Exception] = []

    async def error_handler(exc: Exception) -> None:
        received.append(exc)

    poller.on("error", error_handler)
    await poller._emit_error(RuntimeError("boom"))

    assert [str(exc) for exc in received] == ["boom"]
