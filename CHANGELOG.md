# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.8] - 2026-12-12

### Fixed

- `namespace_id` / `NACOS_NAMESPACE` now participates in config and naming
  requests. Omitted `tenant` / `namespace_id` arguments inherit the client's
  default namespace, while explicitly passed values (including `""` and
  `None`) are sent unchanged.
- Injected `httpx.Client` / `httpx.AsyncClient` instances now retain their
  timeout and headers. An existing non-empty `base_url` is also retained;
  library-created clients are still configured from `server_addr`, use a
  60-second timeout, and set the project User-Agent.
- `config.subscribe(callback=...)` now actually invokes the callback. The sync
  path called `_config_callback()` without `self` (raising `TypeError`), and
  the async path referenced the non-existent
  `asyncio.iscoroutine_function` (raising `AttributeError`). Both errors were
  swallowed by the subscription loop and logged only, so callbacks never ran.
  Sync callbacks now work, and async subscriptions accept both sync and async
  callbacks.

### Changed

- Explicit `namespace_id=""` passed to a client constructor is no longer
  replaced by `NACOS_NAMESPACE`. Explicit `None` also disables namespace
  fallback instead of being indistinguishable from omitting the argument.
- **Minimum Python is now 3.11** (was 3.8). The `tomli` fallback dependency is
- **Minimum Python is now 3.11** (was 3.8). The `tomli` fallback dependency is
  gone; TOML parsing uses the standard-library `tomllib`.
- CI now tests Python 3.11 and 3.12 only, runs `uv sync --locked`, and uses
  `astral-sh/setup-uv@v7` with its built-in cache instead of a hand-rolled
  `.venv` cache.

## [0.1.7] - 2026-12-09

### Added

- `NacosClient.close()` and `NacosAsyncClient.close()` to release the underlying
  httpx client explicitly.
- `BaseCache` TTL support: `set(key, value, ttl=None)`, plus `delete()`,
  `clear()`, and `cleanup_expired()` on `MemoryCache` and `FileCache`.
- `DEFAULT_CACHE_TTL` (300 seconds); configurations fetched through
  `config.get()` are now cached with that TTL.
- Thread safety for `MemoryCache` and `FileCache` via `threading.Lock`.
- Documentation site (VitePress) covering the client, config, discovery,
  instance, service, namespace, serializer, cache, auth, exception, and
  chooser APIs, plus a getting-started guide.
- Comprehensive docstrings and type annotations across all public modules.

### Changed

- **Build backend moved from Poetry to uv + hatchling.** The project metadata is
  now PEP 621 (`[project]`), and test tooling lives in a `[dependency-groups]`
  `test` group, so `uv sync --group test` is required to install it.
- **Supported Python range is 3.8–3.12** and CI now runs the full matrix
  instead of a single version.
- `config.subscribe()` and `config.get()` now share the same default cache
  instance, so a subscription's fetched config is visible to `get()` and the
  other way around. Previously `subscribe()` created a private `MemoryCache()`
  per call.
- Async `config.subscribe()` returns an `asyncio.Event` whose `cancel()` stops
  the polling task, matching the sync API's `threading.Event` shape. It
  previously returned the bare `asyncio.Task`.
- Instance requests reuse one `httpx.Client` / `httpx.AsyncClient` per
  `(ip, port)` instead of creating a new client per request, so connections are
  pooled and no longer leak.
- `Chooser.refresh()` normalizes weights defensively: `NaN` becomes `1.0`,
  `inf` becomes `10000.0`, non-numeric weights become `1.0`, and non-positive
  weights are dropped. Previously a `NaN` weight poisoned the weight sum and
  raised `ValueError` from the cumulative-weight sanity check, and `inf`
  produced `inf`/`NaN` probabilities.
- `FileCache` writes entries as `{"value": ..., "expires": ...}` so TTLs
  survive a restart.
- `ServiceEndpoint.get()` renamed its misspelled `group_ame` keyword argument
  to `group_name`; it was also being sent as `groupName` from a typo'd local.
  Callers using `group_ame=` must switch to `group_name=`.

### Fixed

- **`with` / `async with` now actually work.** `NacosClient` gained
  `__enter__`/`__exit__` and `NacosAsyncClient` gained `__aenter__`/`__aexit__`;
  the documented context-manager usage previously raised `TypeError`. Exiting
  the block closes the httpx client, so connections are no longer leaked.
- **Long-polling timeout unit.** `config.subscriber()` and `config.subscribe()`
  accept `timeout` in milliseconds (default `30_000`), but the value was passed
  to httpx unchanged, i.e. as 30000 **seconds**. It is now divided by 1000, so
  the client-side timeout matches the `Long-Pulling-Timeout` header.
- **No more empty credentials in requests.** When no username/password is
  configured, `NacosAPIAuth` no longer appends `username=&password=` to every
  request URL. Only non-empty values are sent.
- **Backwards compatibility for custom caches.** Custom `BaseCache` subclasses
  written against 0.1.6 (`def set(self, key, value)`) no longer raise
  `TypeError: set() got an unexpected keyword argument 'ttl'`; the `ttl`
  keyword is only passed when the implementation accepts it.
- **Backwards compatibility for existing cache files.** `FileCache` reads cache
  files written by 0.1.6 (`{key: value}`) instead of raising
  `AttributeError: 'str' object has no attribute 'get'`. Legacy entries are
  treated as never expiring and are rewritten in the new layout on the next
  write.
- Network errors during `config.get()` fall back to the cache instead of
  raising, and log the `data_id`/`group`/`tenant` that failed.

[Unreleased]: https://github.com/use-py/use-nacos/compare/0.1.8...HEAD
[0.1.8]: https://github.com/use-py/use-nacos/compare/0.1.7...0.1.8
[0.1.7]: https://github.com/use-py/use-nacos/compare/0.1.6...0.1.7
