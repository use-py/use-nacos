"""Regression tests for namespace defaults, injected clients, and HTTPS."""

import asyncio
from urllib.parse import parse_qs

import httpx
import pytest

from use_nacos import NacosAsyncClient, NacosClient


def _sync_client(handler):
    return NacosClient(client=httpx.Client(transport=httpx.MockTransport(handler)))


def _async_client(handler):
    return NacosAsyncClient(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


@pytest.mark.parametrize(
    ("invoke", "expected_path"),
    [
        (
            lambda client: client.config.get("app.yaml", "DEFAULT_GROUP"),
            "/nacos/v1/cs/configs",
        ),
        (
            lambda client: client.config.publish("app.yaml", "DEFAULT_GROUP", "value"),
            "/nacos/v1/cs/configs",
        ),
        (
            lambda client: client.config.delete("app.yaml", "DEFAULT_GROUP"),
            "/nacos/v1/cs/configs",
        ),
        (
            lambda client: client.instance.list("my-service"),
            "/nacos/v1/ns/instance/list",
        ),
        (
            lambda client: client.instance.register("my-service", "127.0.0.1", 8000),
            "/nacos/v1/ns/instance",
        ),
        (lambda client: client.service.list(), "/nacos/v1/ns/service/list"),
    ],
)
def test_constructor_namespace_is_injected(invoke, expected_path):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="ok")

    client = _sync_client(handler)
    client.namespace_id = "dev"

    invoke(client)

    request = requests[-1]
    assert request.url.path == expected_path
    parameter_name = (
        "tenant" if request.url.path.startswith("/nacos/v1/cs/") else "namespaceId"
    )
    if request.method == "POST" and request.url.path.endswith("/configs"):
        parameters = parse_qs(request.content.decode())
        assert parameters[parameter_name] == ["dev"]
    else:
        assert request.url.params[parameter_name] == "dev"


def test_explicit_namespace_beats_constructor_default():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="ok")

    client = _sync_client(handler)
    client.namespace_id = "dev"

    client.config.get("app.yaml", "DEFAULT_GROUP", tenant="prod")
    client.instance.list("my-service", namespace_id="prod")
    client.service.list(namespace_id="prod")

    assert requests[0].url.params["tenant"] == "prod"
    assert requests[1].url.params["namespaceId"] == "prod"
    assert requests[2].url.params["namespaceId"] == "prod"


def test_explicit_public_namespace_beats_constructor_default():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="ok")

    client = _sync_client(handler)
    client.namespace_id = "dev"

    client.config.get("app.yaml", "DEFAULT_GROUP", tenant="")
    client.instance.list("my-service", namespace_id="")
    client.service.list(namespace_id="")

    assert requests[0].url.params["tenant"] == ""
    assert requests[1].url.params["namespaceId"] == ""
    assert requests[2].url.params["namespaceId"] == ""


def test_constructor_namespace_precedence(monkeypatch):
    monkeypatch.setenv("NACOS_NAMESPACE", "from-env")

    assert NacosClient().namespace_id == "from-env"
    assert NacosClient(namespace_id="explicit").namespace_id == "explicit"
    assert NacosClient(namespace_id="").namespace_id == ""
    assert NacosClient(namespace_id=None).namespace_id is None


def test_async_constructor_namespace_is_injected_and_explicit_wins():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="ok")

    async def main() -> None:
        client = _async_client(handler)
        client.namespace_id = "dev"
        try:
            await client.config.get("app.yaml", "DEFAULT_GROUP")
            await client.instance.list("my-service", namespace_id="prod")
        finally:
            await client.close()

    asyncio.run(main())

    assert requests[0].url.params["tenant"] == "dev"
    assert requests[1].url.params["namespaceId"] == "prod"


@pytest.mark.parametrize("client_class", [NacosClient, NacosAsyncClient])
def test_injected_client_settings_are_preserved(client_class):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="ok")

    timeout = httpx.Timeout(3)
    client_factory = httpx.Client if client_class is NacosClient else httpx.AsyncClient
    injected = client_factory(
        transport=httpx.MockTransport(handler),
        base_url="http://my-proxy",
        timeout=timeout,
        headers={"X-Custom": "kept"},
    )

    client = client_class(server_addr="http://nacos.local", client=injected)

    assert str(client.client.base_url) == "http://my-proxy"
    assert client.client.timeout == timeout
    assert client.client.headers["X-Custom"] == "kept"


@pytest.mark.parametrize("client_class", [NacosClient, NacosAsyncClient])
def test_library_created_client_keeps_default_configuration(client_class):
    client = client_class(server_addr="http://nacos.local")

    assert str(client.client.base_url) == "http://nacos.local"
    assert client.client.timeout == httpx.Timeout(60)
    assert client.client.headers["User-Agent"] == "use-py/use-nacos"


@pytest.mark.parametrize("async_client", [False, True])
def test_https_instance_request_path(async_client):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="ok")

    instance = {"ip": "192.168.1.10", "port": 8443}

    if async_client:

        async def main() -> None:
            client = _async_client(handler)
            client.instance._client_cache[("192.168.1.10", 8443)] = httpx.AsyncClient(
                transport=httpx.MockTransport(handler)
            )
            try:
                await client.instance.request(
                    "GET", "/health", instance=instance, scheme="https"
                )
            finally:
                await client.close()

        asyncio.run(main())
    else:
        client = _sync_client(handler)
        client.instance._client_cache[("192.168.1.10", 8443)] = httpx.Client(
            transport=httpx.MockTransport(handler)
        )
        client.instance.request("GET", "/health", instance=instance, scheme="https")
        client.close()

    assert str(requests[0].url) == "https://192.168.1.10:8443/health"


def test_invalid_instance_scheme_is_rejected():
    client = _sync_client(lambda request: httpx.Response(200))
    try:
        with pytest.raises(ValueError, match="scheme must be 'http' or 'https'"):
            client.instance.request(
                "GET",
                "/health",
                instance={"ip": "192.168.1.10", "port": 8000},
                scheme="ftp",
            )
    finally:
        client.close()


def test_http_instance_request_path_is_unchanged():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="ok")

    client = _sync_client(handler)
    instance = {"ip": "192.168.1.10", "port": 8000}
    cache_key = ("192.168.1.10", 8000)
    client.instance._client_cache[cache_key] = httpx.Client(
        transport=httpx.MockTransport(handler)
    )
    client.instance.request("GET", "/health", instance=instance)
    client.close()

    assert str(requests[0].url) == "http://192.168.1.10:8000/health"
