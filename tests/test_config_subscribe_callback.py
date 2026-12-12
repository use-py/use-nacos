"""Regression tests for config.subscribe callback dispatch.

Both sync and async subscriptions used to detect a change, fetch the new
content, and then fail while invoking the callback, so the callback never ran.
These tests drive the real subscription loop through ``httpx.MockTransport``.
"""

import asyncio
import threading

import httpx
import pytest

from use_nacos import NacosAsyncClient, NacosClient
from use_nacos.cache import MemoryCache

CHANGED = "demo.yaml\x02DEFAULT_GROUP\x02\x01"


def _sync_transport(callback_started: threading.Event) -> httpx.MockTransport:
    listener_calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/listener"):
            listener_calls["count"] += 1
            if listener_calls["count"] == 1:
                return httpx.Response(200, text=CHANGED)
            callback_started.wait(1)
            return httpx.Response(200, text="")
        if request.url.path.endswith("/cs/configs"):
            return httpx.Response(200, text="server:\n  port: 9090")
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_sync_subscribe_invokes_callback():
    callback_started = threading.Event()
    received = []

    def on_change(config):
        received.append(config)
        callback_started.set()

    client = NacosClient(
        client=httpx.Client(transport=_sync_transport(callback_started))
    )
    cache = MemoryCache()
    stop_event = client.config.subscribe(
        "demo.yaml",
        "DEFAULT_GROUP",
        cache=cache,
        timeout=100,
        callback=on_change,
    )
    try:
        assert callback_started.wait(2), "sync subscribe callback was not invoked"
    finally:
        stop_event.cancel()

    assert received == ["server:\n  port: 9090"]
    assert cache.get("demo.yaml#DEFAULT_GROUP#") == "server:\n  port: 9090"


def test_sync_subscribe_serializes_before_callback():
    callback_started = threading.Event()
    received = []

    def on_change(config):
        received.append(config)
        callback_started.set()

    client = NacosClient(
        client=httpx.Client(transport=_sync_transport(callback_started))
    )
    stop_event = client.config.subscribe(
        "demo.yaml",
        "DEFAULT_GROUP",
        cache=MemoryCache(),
        timeout=100,
        serializer=True,
        callback=on_change,
    )
    try:
        assert callback_started.wait(2), "sync subscribe callback was not invoked"
    finally:
        stop_event.cancel()

    assert received == [{"server": {"port": 9090}}]


@pytest.mark.asyncio
async def test_async_subscribe_invokes_async_callback():
    listener_calls = {"count": 0}
    callback_done = asyncio.Event()
    received = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/listener"):
            listener_calls["count"] += 1
            if listener_calls["count"] == 1:
                return httpx.Response(200, text=CHANGED)
            await asyncio.sleep(0.05)
            return httpx.Response(200, text="")
        if request.url.path.endswith("/cs/configs"):
            return httpx.Response(200, text="v2")
        return httpx.Response(404)

    async def on_change(config):
        received.append(config)
        callback_done.set()

    client = NacosAsyncClient(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    stop_event = await client.config.subscribe(
        "demo.yaml",
        "DEFAULT_GROUP",
        cache=MemoryCache(),
        timeout=100,
        callback=on_change,
    )
    try:
        await asyncio.wait_for(callback_done.wait(), timeout=2)
    finally:
        stop_event.cancel()
        await asyncio.sleep(0.1)

    assert received == ["v2"]


@pytest.mark.asyncio
async def test_async_subscribe_invokes_sync_callback():
    listener_calls = {"count": 0}
    callback_done = asyncio.Event()
    received = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/listener"):
            listener_calls["count"] += 1
            if listener_calls["count"] == 1:
                return httpx.Response(200, text=CHANGED)
            await asyncio.sleep(0.05)
            return httpx.Response(200, text="")
        if request.url.path.endswith("/cs/configs"):
            return httpx.Response(200, text="v3")
        return httpx.Response(404)

    def on_change(config):
        received.append(config)
        callback_done.set()

    client = NacosAsyncClient(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    stop_event = await client.config.subscribe(
        "demo.yaml",
        "DEFAULT_GROUP",
        cache=MemoryCache(),
        timeout=100,
        callback=on_change,
    )
    try:
        await asyncio.wait_for(callback_done.wait(), timeout=2)
    finally:
        stop_event.cancel()
        await asyncio.sleep(0.1)

    assert received == ["v3"]
