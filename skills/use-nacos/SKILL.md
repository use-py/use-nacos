---
name: use-nacos
description: "当需要用 use-nacos 读写 Nacos 配置、注册或发现服务实例、在 FastAPI 中接入异步客户端，或排查配置缓存、命名空间、订阅回调不生效问题时使用；覆盖 NacosClient/NacosAsyncClient、Config/Instance/Service/Namespace endpoint 的真实 API 与常见坑。"
---

<!-- 可复用模板：保留下面 10 个二级标题，替换包名、版本、API 事实与示例即可。 -->

# use-nacos

基准版本：**use-nacos 0.1.7**（tag `0.1.7`；当前 `main` 为 commit `540a345`，2026-12-10）。当前 `main` 的 `pyproject.toml` 要求 Python **>=3.11**。
本文件以仓库 `src/`、`pyproject.toml`、README 和 `tests/` 为准；`docs/` 下部分示例仍在用旧的 `server=` / `server_addresses=` 参数，不要照抄。

## When to use / When not to use

**适合使用：**

- 在同步或 async Python 服务里，通过 Nacos Open API v1 读写配置（`dataId` / `group` / `tenant`）。
- 注册或注销服务实例、维持临时实例心跳、按权重挑一个健康实例。
- 用 `config.subscribe(callback=...)` 接收配置变更通知，或自己实现 `config.subscriber()` 长轮询（回调修复见 PR #32）。
- FastAPI 等 async 应用在 lifespan 里创建 `NacosAsyncClient`、注册实例、启动心跳。
- 配置中心暂时不可用时，用 `MemoryCache` / `FileCache` 回退到上一次读到的配置。
- 调 service / namespace 管理接口（`/nacos/v1/ns/service`、`/nacos/v1/console/namespaces`）。

**不适合使用：**

- 需要 Nacos 2.x gRPC 长连接、服务端推送、实例变更订阅：本库只发 HTTP Open API v1 请求。
- 需要 `accessToken` 登录 / 刷新：本库只把 `username` / `password` 作为 query 参数附加到每个请求。
- 需要构造器里的 `namespace_id` / `NACOS_NAMESPACE` 自动作用到所有请求：当前实现只保存，不注入 endpoint。
- 已经安装 0.1.7 且不打算升级：该版本同步和异步 `subscribe()` 回调路径都会抛异常（修复在 PR #32，见 Subscription 节）。
- 需要实例代理走 HTTPS：`instance.request()` 固定拼 `http://{ip}:{port}`。
- 需要完整 Nacos OpenAPI 覆盖、重连退避、限流或指标：库只做薄封装。

## Install & prerequisites

```bash
# shell：安装发布版
pip install use-nacos

# shell：从当前 main 做开发安装并跑测试
uv sync --locked --group test
uv run pytest tests/ -q
```

预期：

- `pip show use-nacos` 显示 `Version: 0.1.7`。PyPI 上 0.1.7 的元数据仍是 `Requires-Python >=3.8`，并带 `tomli`（Python <3.11）；当前 `main` 已抬到 `>=3.11` 且不再依赖 `tomli`。
- `python -c "import use_nacos; print(use_nacos.NacosClient)"` 能正常导入并打印类对象。
- 不需要真实 Nacos 服务即可完成导入、对象构造和 `httpx.MockTransport` 验证；真实请求才需要服务端。

| 依赖 | 版本 | 用途 |
| --- | --- | --- |
| `httpx` | `>=0.27.0,<1.0.0` | 同步 / 异步 HTTP 客户端 |
| `PyYAML` | `>=6.0` | `YamlSerializer` |
| `tomli` | 仅 PyPI 0.1.7 且 Python <3.11 | `TomlSerializer` 的旧版回退；main 用标准库 `tomllib` |
| `fastapi` / `uvicorn` | 不随包安装 | 只有 FastAPI 集成示例需要 |

前置条件：

- 一个开启 Open API v1 的 Nacos 服务；默认地址 `http://localhost:8848/`。
- 若要鉴权，显式传 `username` / `password` 或设置 `NACOS_USERNAME` / `NACOS_PASSWORD`。
- namespace ID 是字符串；public namespace 用空字符串 `""`。
- `NacosClient` 和 `NacosAsyncClient` 没有 extras；FastAPI 支持只是 async 客户端用法，不是独立集成包。

## Quick start

下面用 `httpx.MockTransport` 模拟 Nacos 响应，因此完全离线可运行；接真实服务时删掉 `client=` 参数即可。

```python
# file: quickstart.py
import httpx

from use_nacos import NacosClient


def handler(request: httpx.Request) -> httpx.Response:
    if request.method == "POST" and request.url.path.endswith("/cs/configs"):
        return httpx.Response(200, text="true")
    if request.url.path.endswith("/cs/configs"):
        return httpx.Response(200, text="server:\n  port: 8080")
    return httpx.Response(200, text="ok")


with NacosClient(
    server_addr="http://nacos.local:8848",
    client=httpx.Client(transport=httpx.MockTransport(handler)),
) as client:
    print(
        client.config.publish(
            "app.yaml", "DEFAULT_GROUP", "server:\n  port: 8080", type="yaml"
        )
    )
    print(client.config.get("app.yaml", "DEFAULT_GROUP", serializer=True))
```

预期输出：

```text
True
{'server': {'port': 8080}}
```

- `publish` 返回 `True`：服务端返回文本 `true`，默认 `serialized=True` 会把它 JSON 解析成布尔值。
- `get(..., serializer=True)` 使用 `AutoSerializer`，按 JSON → TOML → YAML → 文本的顺序尝试解析。
- 真实服务只需删掉 `client=...`；`NacosClient` 会自动建 `httpx.Client`，并把 `base_url` 指向 `server_addr`。

同步注册实例：

```python
from use_nacos import NacosClient

with NacosClient(server_addr="http://127.0.0.1:8848") as client:
    print(client.instance.register("my-service", "10.0.0.1", 8000, weight=1.0))
```

预期输出：`ok`（实例接口返回文本 `ok`，不是布尔值）。

## Subscription/callback registration

**已发布的 0.1.7 中 `config.subscribe(callback=...)` 不会调用回调。** 这是 0.1.7 的实现缺陷，已在 PR #32 修复（`main` 尚未包含）：

- 同步路径：`ConfigOperationMixin._config_callback()` 少了 `self` / `@staticmethod`，检测到变更后抛 `TypeError: ... takes 3 positional arguments but 4 were given`。
- 异步路径：把 `asyncio.iscoroutinefunction` 写成了 `asyncio.iscoroutine_function`，检测到变更后抛 `AttributeError: module 'asyncio' has no attribute 'iscoroutine_function'`。
- 两个异常都会被订阅循环的 `except Exception` 捕获，只写一条 `Subscription error...` 日志；后台循环继续跑，缓存也会更新，但你的 callback 永远不会执行。

文档中的 API 形状如下，便于确认返回对象和停止方式：

```python
# 同步：返回 threading.Event，用 .cancel() 停止
stop = client.config.subscribe(
    "app.yaml", "DEFAULT_GROUP", callback=on_change, serializer=True
)
stop.cancel()

# 异步：返回 asyncio.Event，同样用 .cancel() 停止
stop = await async_client.config.subscribe(
    "app.yaml", "DEFAULT_GROUP", callback=on_change, serializer=True
)
stop.cancel()
```

0.1.7 下需要变更通知时，用公开的 `subscriber()` 长轮询配合 `get()`；升级到包含 PR #32 的版本后可以直接用上面的 `subscribe(callback=...)`：

```python
# file: watch_config.py
import hashlib

from use_nacos import NacosClient

client = NacosClient()
try:
    content = client.config.get("app.yaml", "DEFAULT_GROUP")
    content_md5 = hashlib.md5(content.encode("utf-8")).hexdigest()

    while True:
        changed = client.config.subscriber(
            "app.yaml", "DEFAULT_GROUP", content_md5, timeout=30_000
        )
        if not changed:
            continue
        content = client.config.get("app.yaml", "DEFAULT_GROUP")
        content_md5 = hashlib.md5(content.encode("utf-8")).hexdigest()
        print("changed:", content)
finally:
    client.close()
```

预期行为：`subscriber()` 最多阻塞 `timeout` 毫秒；超时返回 `""`（循环继续），有变更时返回变化的 `dataId`；随后 `get()` 拉到新内容并重算 MD5。异步版本把 `subscriber()` 和 `get()` 都加上 `await`。

补充边界：

- `subscribe()` 不会先用当前值调一次 callback，只在检测到变更后触发。
- 同步 `stop.cancel()` 是协作式的，最多要等当前 30 秒长轮询返回；同步订阅线程和心跳线程都是非 daemon 线程，忘记 cancel 会阻止解释器退出。
- `subscribe()` 的循环（以及你自己基于 `subscriber()` 的循环）收到立即返回的空响应时会立刻重试，不会 sleep；本地 mock 若一直返回空字符串，会把事件循环或线程占满。
- 默认 `cache` 是进程级全局 `memory_cache`；要隔离请显式传 `cache=MemoryCache()`。

## FastAPI

FastAPI 集成就是「lifespan 里建 async client，shutdown 时 cancel 后台任务并 close」；没有额外的 `FastAPI` 中间件或依赖注入包。

```python
# file: fastapi_app.py
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from use_nacos import NacosAsyncClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    nacos = NacosAsyncClient()
    app.state.nacos = nacos
    await nacos.instance.register(
        service_name="python-api-1",
        ip="10.10.10.1",
        port=8000,
        weight=1,
    )
    heartbeat = await nacos.instance.heartbeat(
        service_name="python-api-1",
        ip="10.10.10.1",
        port=8000,
    )
    try:
        yield
    finally:
        heartbeat.cancel()
        await nacos.close()


app = FastAPI(lifespan=lifespan)


@app.get("/config/{data_id}")
async def read_config(data_id: str, request: Request):
    content = await request.app.state.nacos.config.get(data_id, "DEFAULT_GROUP")
    return {"content": content}
```

要点：

- 一个应用只建一个 `NacosAsyncClient`，放在 `app.state`；不要每个请求新建，否则会泄漏 `httpx.AsyncClient` 和后台 task。
- `register()` 是启动路径上的直接请求；Nacos 不可达时应用启动会失败。
- `heartbeat()` 要 `await` 才拿到 `asyncio.Task`，shutdown 时必须 `cancel()`。
- 先 cancel 后台任务，再 `await nacos.close()`；`close()` 不会替你停心跳或订阅。
- 配置订阅也可以放进同一个 lifespan；0.1.7 的 callback 不触发，需要通知时用上一节的 `subscriber()` 轮询，或升级到包含 PR #32 的版本。
- `NacosAsyncClient` 的 `config` / `instance` 是异步 endpoint；`service` / `namespace` 仍是同步 endpoint 类，方法返回 `NacosAsyncClient.request()` 的协程，所以要 `await async_client.service.list(...)`。

## Config/service endpoints

| `client.<attr>` | 同步 client 的类型 | 异步 client 的类型 | 主要方法 |
| --- | --- | --- | --- |
| `config` | `ConfigEndpoint` | `ConfigAsyncEndpoint` | `get` / `publish` / `delete` / `subscribe` / `subscriber` |
| `instance` | `InstanceEndpoint` | `InstanceAsyncEndpoint` | `register` / `delete` / `list` / `get` / `update` / `beat` / `heartbeat` / `get_one_healthy` / `update_health` / `batch_update_metadata` / `batch_delete_metadata` / `request` |
| `service` | `ServiceEndpoint` | `ServiceEndpoint`（绑定 async client） | `create` / `delete` / `list` / `update` / `get` |
| `namespace` | `NamespaceEndpoint` | `NamespaceEndpoint`（绑定 async client） | `create` / `delete` / `list` / `update` |

底层逃生口：`client.request(path, method="GET", query=..., body=..., headers=..., serialized=True)`。非 2xx 统一抛 `HTTPResponseError`；`serialized=False` 时直接返回响应文本。

```python
from use_nacos import NacosAsyncClient

async def main() -> None:
    client = NacosAsyncClient()
    try:
        services = await client.service.list(namespace_id="dev", page_size=50)
        print(services["count"], services["doms"])
        raw = await client.request("/nacos/v1/ns/service/list", serialized=False)
        print(raw)
    finally:
        await client.close()
```

实例代理有两种写法：

```python
from use_nacos import NacosClient

with NacosClient() as client:
    response = client.instance.request("GET", "/health", service_name="my-service")
    print(response.status_code)

    # __getattr__ 会把未知属性变成 partial(request, service_name=...)
    response = client.instance.my_service("GET", "/health")
    print(response.status_code)
```

注意：`instance.request()` 在未传 `instance=` 时先调 `get_one_healthy()`，再向选中的 `http://ip:port/path` 发请求；`my_service` 是服务名，不是方法名。拼错属性名不会抛 `AttributeError`，而是静默变成另一个服务名。

service / namespace 管理接口示例：

```python
client.service.create("my-service", namespace_id="dev", metadata='{"version":"1.0"}')
client.service.list(namespace_id="dev")
client.namespace.create("dev", "Development")
client.namespace.list()
```

## Configuration matrix

客户端构造参数与环境变量：

| 参数 | 默认 / 回退顺序 | 说明 |
| --- | --- | --- |
| `server_addr` | `NACOS_SERVER_ADDR` → `"http://localhost:8848/"` | 作为 `httpx` 的 `base_url` |
| `username` | `NACOS_USERNAME` → 无 | 有值时作为 query 参数附加到每个请求 |
| `password` | `NACOS_PASSWORD` → 无 | 有值时作为 query 参数附加到每个请求 |
| `namespace_id` | `NACOS_NAMESPACE` → `""` | **只保存，不注入 endpoint**；配置调用要传 `tenant=`，实例/服务调用要传 `namespace_id=` |
| `client` | 自动新建 `httpx.Client` / `httpx.AsyncClient` | 传入后 base_url、timeout、headers 会被覆盖 |
| `http_retries` | `3`（keyword-only） | 只在未传 `client` 时用于默认 transport |

固定行为：超时被设为 **60 秒**；`User-Agent` 被设为 `use-py/use-nacos`；注入 client 上的自定义 headers 会被整体替换，自定义 timeout 也会被覆盖。

常用方法参数与默认值：

| 调用 | 关键参数 |
| --- | --- |
| `config.get(data_id, group, ...)` | `tenant=""`、`serializer=None`、`cache=memory_cache`、`default=None` |
| `config.publish(data_id, group, content, ...)` | `tenant=""`、`type=None`；`content` 是字符串 |
| `config.delete(data_id, group, ...)` | `tenant=""` |
| `config.subscribe(...)` | `tenant=""`、`timeout=30_000` 毫秒、`serializer=None`、`cache=None`、`callback=None` |
| `config.subscriber(...)` | `content_md5=None`、`tenant=""`、`timeout=30_000` 毫秒 |
| `instance.register(...)` | `namespace_id=""`、`weight=1.0`、`enabled=True`、`healthy=True`、`metadata=None`（JSON 字符串）、`cluster_name=None`、`group_name=None`、`ephemeral=None` |
| `instance.list(...)` | `namespace_id=None`、`group_name=None`、`clusters=None`、`healthy_only=False` |
| `instance.heartbeat(...)` | `weight=1.0`、`interval=1_000` 毫秒、`skip_exception=True` |
| `service.*` | `namespace_id=None`（`get` 默认是 `""`） |

配置缓存行为：

| 场景 | 行为 |
| --- | --- |
| `config.get()` 成功 | 写入默认 `memory_cache`，TTL `DEFAULT_CACHE_TTL=300` 秒 |
| `httpx.ConnectError` / `httpx.TimeoutException` | 从 cache 回退；miss 返回 `None` |
| 网络失败 + cache miss + `serializer` | 可能抛 `TypeError`（序列化器拿到 `None`），不是返回 `None` |
| HTTP 404 且传了 `default` | 返回 `default`，其余非 2xx 抛 `HTTPResponseError` |
| `FileCache(file_path=...)` | 把值与过期时间写成 JSON；默认文件名 `_nacos_config_cache.json` |
| `cache_set(...)` | 兼容 0.1.6 的 `set(key, value)` 旧签名，不会硬塞 `ttl=` |

返回与错误约定：

| 方法 | 返回 |
| --- | --- |
| `config.publish` / `config.delete` | 通常是 `True`（服务端文本 `true` 被 JSON 解析） |
| `instance.register` / `delete` / `update` / `beat` | 服务端文本，常见是 `"ok"` / `"true"` |
| `config.get` | 默认原始文本；传 `serializer` 后是解析后的对象 |
| `config.subscriber` | 变更时返回 `dataId`，超时返回 `""` |
| 非 2xx | `HTTPResponseError`，带 `.status`、`.headers`、`.body`、`.code` |

## Common pitfalls

1. **`subscribe(callback=...)` 在 0.1.7 完全不触发**：同步缺 `self` / `@staticmethod`，异步拼错 `asyncio.iscoroutine_function`；异常被吞成日志。PR #32 已修复（同步回调可用，异步回调支持 sync/async 两种），升级前需要通知时用 `subscriber()` 自己轮询（见 Subscription 节）。
2. **`namespace_id` / `NACOS_NAMESPACE` 不会自动生效**：构造器只保存 `self.namespace_id`，所有 endpoint 都用自己的参数默认值。配置调用传 `tenant=`，实例/服务调用传 `namespace_id=`，否则一直落在 public namespace。
3. **客户端环境变量是 `NACOS_SERVER_ADDR`**：`SERVER_ADDR` 只被 `tests/test_instance.py` 读取；跑真实服务测试时建议两个都设成同一个地址。
4. **注入的 `httpx.Client` 会被改造**：`base_url`、`timeout=60s`、`headers` 都被覆盖，自定义 header 和 timeout 丢失；`http_retries` 只在库自己建 client 时生效。
5. **默认缓存是所有 client 共享的**：`config.get()` / `subscribe()` 默认写全局 `memory_cache`，不同 client、不同测试之间会串数据。隔离用 `MemoryCache()` 或先 `memory_cache.clear()`。
6. **`get()` 的 fallback 只认网络错误**：只捕获 `ConnectError` / `TimeoutException`；401/403/500 直接抛 `HTTPResponseError`。另外 cache miss 且带 serializer 时，`None` 会被喂给 JSON 解析器而抛 `TypeError`。
7. **异步 client 只替换了 config / instance**：`service` / `namespace` 仍是同步 endpoint 类；它们返回协程，`await` 后可用，但不要按同步返回值直接使用。
8. **`instance.<name>` 是动态服务代理**：拼错方法名不会报错，会变成 `partial(request, service_name="拼错的名字")`。实例代理的 `httpx.Client` 缓存在类级字典里，按 `(ip, port)` 共享，`client.close()` 不会关闭它们。
9. **心跳和订阅都要手动 cancel**：同步线程是非 daemon，异步返回 `Task`；`client.close()` 不会停它们。把 `cancel()` 放进 `finally`，再关 client。
10. **同步 `cancel()` 不是立即生效**：订阅线程要等当前长轮询（默认最多 30 秒）返回；空响应会立即重试，服务端或 mock 若一直秒回空串会形成忙循环。
11. **`metadata` 类型不统一**：`instance.register(metadata=...)` 要 JSON 字符串，`instance.update(metadata=...)` 要 dict；给 register 传 dict 会得到 Python repr，不是合法 JSON。
12. **`ephemeral` 默认会以空值发送**：`register()` 的 `ephemeral=None` 在请求里是 `ephemeral=`，通常由服务端按默认临时实例处理；临时实例靠 `heartbeat()` 保活，持久实例改用 `update_health()`。
13. **鉴权没有 token 流程**：`username` / `password` 只作为 query 参数附加；不会调 `/nacos/v1/auth/login`，也不会刷新 `accessToken`。
14. **`get_one_healthy()` 可能空手而归**：服务没有健康实例时抛 `EmptyHealthyInstanceError`；权重 `<=0` 的实例会被 `Chooser` 丢弃，`NaN` / `inf` 会被归一化。
15. **`docs/` 里有旧参数**：`NacosClient(server="...")`、`NacosClient(server_addresses="...")` 都不是当前签名；以 `src/use_nacos/client.py` 为准。

## Validation

仓库自身基线（无 Nacos 服务）：

```bash
# shell：在仓库根目录执行
uv sync --locked --group test
uv run pytest tests/ -q
```

预期：不含 PR #32 时 `32 passed, 17 skipped`，包含该修复时 `36 passed, 17 skipped`（新增 4 个 `httpx.MockTransport` 订阅回调用例）。跳过来自 `tests/conftest.py`：没有 `SERVER_ADDR` / `NACOS_SERVER_ADDR` 时，带 `nacos` marker 的用例以及名字里含 `register` / `beat` / `publish` 的用例都会 skip；这包括 `test_config_subscriber`，所以 0.1.7 的 subscribe 回调 bug 不会被无服务基线发现。

隔离环境验证（不要复用仓库 `.venv`）：

```bash
# shell：源码安装 + FastAPI 段依赖
uv venv /tmp/use-nacos-skill-venv --python 3.12
uv pip install --python /tmp/use-nacos-skill-venv/bin/python -e .
uv pip install --python /tmp/use-nacos-skill-venv/bin/python fastapi
/tmp/use-nacos-skill-venv/bin/python check_public_api.py
```

如果验证的是已发布包，把 `-e .` 换成 `"use-nacos==0.1.7"`。预期输出 `public API OK: 23 names`。

```python
# file: check_public_api.py
import importlib

REQUIRED = {
    "use_nacos": ["NacosClient", "NacosAsyncClient"],
    "use_nacos.endpoints": [
        "ConfigEndpoint",
        "ConfigAsyncEndpoint",
        "InstanceEndpoint",
        "InstanceAsyncEndpoint",
        "ServiceEndpoint",
        "NamespaceEndpoint",
    ],
    "use_nacos.serializer": [
        "Serializer",
        "TextSerializer",
        "JsonSerializer",
        "YamlSerializer",
        "TomlSerializer",
        "AutoSerializer",
        "SerializerException",
    ],
    "use_nacos.cache": [
        "BaseCache",
        "MemoryCache",
        "FileCache",
        "DEFAULT_CACHE_TTL",
        "memory_cache",
        "cache_set",
    ],
    "use_nacos.exception": ["HTTPResponseError", "EmptyHealthyInstanceError"],
}

missing = []
total = 0
for module_name, names in REQUIRED.items():
    module = importlib.import_module(module_name)
    for name in names:
        total += 1
        if not hasattr(module, name):
            missing.append(f"{module_name}.{name}")

assert not missing, f"missing: {missing}"
print(f"public API OK: {total} names")
```

离线行为检查（无需真实 Nacos）：

```python
# file: check_offline.py
import asyncio

import httpx

from use_nacos import NacosAsyncClient, NacosClient


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/cs/configs") and request.method == "POST":
        return httpx.Response(200, text="true")
    if request.url.path.endswith("/cs/configs"):
        return httpx.Response(200, text="server:\n  port: 8080")
    if request.url.path.endswith("/beat"):
        return httpx.Response(200, text='{"clientBeatInterval":1000}')
    return httpx.Response(200, text="ok")


with NacosClient(
    server_addr="http://nacos.local:8848",
    client=httpx.Client(transport=httpx.MockTransport(handler)),
) as client:
    assert (
        client.config.publish("app.yaml", "DEFAULT_GROUP", "server:\n  port: 8080")
        is True
    )
    assert client.config.get("app.yaml", "DEFAULT_GROUP", serializer=True) == {
        "server": {"port": 8080}
    }


async def main() -> None:
    client = NacosAsyncClient(
        server_addr="http://nacos.local:8848",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    assert await client.config.get("app.yaml", "DEFAULT_GROUP") == "server:\n  port: 8080"
    task = await client.instance.heartbeat("svc", "10.0.0.1", 8000, interval=10_000)
    task.cancel()
    await asyncio.sleep(0)
    await client.close()


asyncio.run(main())
print("offline checks OK")
```

预期输出：`offline checks OK`。

接入后的行为验收：

- 连续两次 `config.get()` 都返回相同内容；断网（`httpx.ConnectError`）时传 `cache=MemoryCache()` 能读到上一次的值。
- `instance.register()` 返回 `"ok"`；`instance.list(healthy_only=True)` 的 `hosts` 为空时，`get_one_healthy()` 抛 `EmptyHealthyInstanceError`。
- `heartbeat()` 同步拿到 `threading.Event`、异步拿到 `asyncio.Task`，`cancel()` 后不再发 `/beat` 请求。
- FastAPI 的 lifespan 能启动和关闭；用真实 client 时 register 失败会阻止启动。
- 真实 Nacos 服务未在本次验证中使用；鉴权、namespace 隔离、真实长轮询时长和订阅回调修复后的行为都没有服务端证据。

## Version & compatibility

- **基准**：`use-nacos 0.1.7`（tag `0.1.7`，2026-12-09；当前 `main` commit `540a345`，2026-12-10）。
- **Python 边界**：当前 `main` 要求 `>=3.11`，CI 覆盖 3.11 / 3.12；PyPI 上已发布的 0.1.7 元数据仍是 `>=3.8`，并用 `tomli` 给 3.8–3.10 提供 TOML 解析。main 与 tag 的 `src/` 差异只有 `serializer.py` 的 `tomli` → `tomllib` 回退，公开 API 相同。
- **依赖**：`httpx>=0.27.0,<1.0.0`、`pyyaml>=6.0`；FastAPI 不是运行时依赖。
- **没有 `__version__`**：`use_nacos.__version__` 不存在；判断安装版本用 `importlib.metadata.version("use-nacos")`。
- **Nacos 兼容性**：只覆盖 HTTP Open API v1（`/nacos/v1/...`）；没有 gRPC、服务端推送、`accessToken` 登录刷新。仓库 docker compose 使用 `nacos/nacos-server`，暴露 8848 / 9848。
- **回调风险**：0.1.7 的 `config.subscribe(callback=...)` 同步/异步都不可用；升级到修复版本前不要把回调当作可靠通知。
- **版本策略**：项目仍是 0.x，minor 版本可能承载 breaking change；建议约束 `use-nacos>=0.1.7,<0.2`。
- **发布边界**：`skills/use-nacos/SKILL.md` 只存在于仓库，不会进入 wheel；wheel 只包含 `src/use_nacos`。
- **验证版本**：本文件在隔离 venv（Python 3.12.13、httpx 0.29.0、PyYAML 6.0.4、FastAPI 0.167.0 / starlette 1.10.0）上逐段验证；真实 Nacos 服务未接入。
