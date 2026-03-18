"""Tests for the optional REST server integration points."""

from __future__ import annotations

import asyncio
import importlib
import runpy
import sys
import types
from collections.abc import Callable, Iterator

import pytest


def _install_fake_fastapi(monkeypatch: pytest.MonkeyPatch) -> None:
    fastapi_module = types.ModuleType("fastapi")
    responses_module = types.ModuleType("fastapi.responses")

    class FastAPI:
        def __init__(self, **_: object) -> None:
            self.routes: dict[str, object] = {}

        def get(self, path: str) -> Callable[[object], object]:
            def decorator(func: object) -> object:
                self.routes[path] = func
                return func

            return decorator

        def websocket(self, path: str) -> Callable[[object], object]:
            def decorator(func: object) -> object:
                self.routes[path] = func
                return func

            return decorator

    def Query(*, default: object = None, default_factory: Callable[[], object] | None = None) -> object:
        if default_factory is not None:
            return default_factory()
        return default

    class WebSocket:
        async def accept(self) -> None:
            return None

        async def send_text(self, _: str) -> None:
            return None

    class WebSocketDisconnect(Exception):
        """Fake disconnect exception for testing."""

    class JSONResponse:
        def __init__(self, content: object) -> None:
            self.content = content

    fastapi_module.FastAPI = FastAPI
    fastapi_module.Query = Query
    fastapi_module.WebSocket = WebSocket
    fastapi_module.WebSocketDisconnect = WebSocketDisconnect
    responses_module.JSONResponse = JSONResponse

    monkeypatch.setitem(sys.modules, "fastapi", fastapi_module)
    monkeypatch.setitem(sys.modules, "fastapi.responses", responses_module)


def _clear_modules(names: Iterator[str]) -> None:
    for name in names:
        sys.modules.pop(name, None)


def _reload_rest_app(monkeypatch: pytest.MonkeyPatch):
    _install_fake_fastapi(monkeypatch)
    _clear_modules(iter(["red_alert_il.rest.app"]))
    return importlib.import_module("red_alert_il.rest.app")


def test_rest_module_forwards_cli_args(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    fake_uvicorn = types.SimpleNamespace(
        run=lambda *args, **kwargs: calls.append({"args": args, "kwargs": kwargs})
    )

    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)
    monkeypatch.setattr(
        sys,
        "argv",
        ["red_alert_il.rest", "--host", "127.0.0.1", "--port", "9000", "--reload"],
    )
    _clear_modules(iter(["red_alert_il.rest.__main__"]))

    runpy.run_module("red_alert_il.rest", run_name="__main__")

    assert calls == [{
        "args": ("red_alert_il.rest.app:app",),
        "kwargs": {"host": "127.0.0.1", "port": 9000, "reload": True},
    }]


@pytest.mark.asyncio
async def test_lifespan_cancels_polling_task(monkeypatch: pytest.MonkeyPatch) -> None:
    rest_app = _reload_rest_app(monkeypatch)
    created_clients: list[FakeClient] = []

    class FakeClient:
        def __init__(self) -> None:
            self.handlers: dict[str, object] = {}
            self.entered = False
            self.exited = False
            self.polling_finished = asyncio.Event()
            created_clients.append(self)

        async def __aenter__(self) -> FakeClient:
            self.entered = True
            return self

        async def __aexit__(self, *_: object) -> None:
            self.exited = True

        def on(self, event: str) -> Callable[[object], object]:
            def decorator(func: object) -> object:
                self.handlers[event] = func
                return func

            return decorator

        async def start_polling(self) -> None:
            try:
                await asyncio.Future()
            finally:
                self.polling_finished.set()

    monkeypatch.setattr(rest_app, "OrefClient", FakeClient)

    async with rest_app.lifespan(rest_app.app):
        await asyncio.sleep(0)
        assert created_clients[0].entered
        assert rest_app._polling_task is not None

    fake_client = created_clients[0]
    assert fake_client.exited
    assert fake_client.polling_finished.is_set()
    assert rest_app._polling_task is None
    assert rest_app._client is None
