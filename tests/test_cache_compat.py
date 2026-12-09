"""Regression tests for cache backward compatibility with use-nacos 0.1.6."""

import json

import httpx
import pytest

from use_nacos.cache import BaseCache, FileCache, cache_set
from use_nacos.endpoints import ConfigAsyncEndpoint, ConfigEndpoint


class LegacyCache(BaseCache):
    """A cache subclass written against the 0.1.6 ``set(self, key, value)`` API."""

    def __init__(self):
        self.storage = {}

    def set(self, key, value):
        self.storage[key] = value

    def get(self, key):
        return self.storage.get(key)

    def exists(self, key):
        return key in self.storage

    def delete(self, key):
        return self.storage.pop(key, None) is not None

    def clear(self):
        self.storage.clear()

    def cleanup_expired(self):
        return 0


@pytest.fixture
def legacy_cache():
    return LegacyCache()


@pytest.fixture
def config():
    from use_nacos.client import NacosClient

    return ConfigEndpoint(NacosClient())


@pytest.fixture
def async_config():
    from use_nacos.client import NacosAsyncClient

    return ConfigAsyncEndpoint(NacosAsyncClient())


def test_legacy_cache_set_without_ttl_keyword(legacy_cache):
    """``cache_set`` must not pass ``ttl`` to a 0.1.6-style ``set``."""
    cache_set(legacy_cache, "key", "value", ttl=300)

    assert legacy_cache.get("key") == "value"


def test_legacy_cache_still_accepts_ttl_keyword(legacy_cache):
    """A legacy subclass that does accept ``ttl`` keeps working too."""

    class TtlAwareLegacyCache(LegacyCache):
        def set(self, key, value, **kwargs):
            self.storage[key] = (value, kwargs.get("ttl"))

    cache = TtlAwareLegacyCache()
    cache_set(cache, "key", "value", ttl=300)

    assert cache.get("key") == ("value", 300)


def test_config_get_works_with_legacy_cache(config, legacy_cache, mocker):
    """``ConfigEndpoint.get`` must not raise TypeError for legacy caches."""
    mocker.patch.object(ConfigEndpoint, "_get", return_value="server-value")

    assert config.get("data_id", "DEFAULT_GROUP", cache=legacy_cache) == "server-value"
    assert legacy_cache.get("data_id#DEFAULT_GROUP#") == "server-value"


def test_config_get_cache_fallback_with_legacy_cache(config, legacy_cache, mocker):
    """Cache fallback on network errors works with legacy caches."""
    legacy_cache.set("data_id#DEFAULT_GROUP#", "cached-value")
    mocker.patch.object(ConfigEndpoint, "_get", side_effect=httpx.ConnectError(""))

    assert config.get("data_id", "DEFAULT_GROUP", cache=legacy_cache) == "cached-value"


@pytest.mark.asyncio
async def test_async_config_get_works_with_legacy_cache(
    async_config, legacy_cache, mocker
):
    """The async endpoint must tolerate legacy caches as well."""

    async def fake_get(*args, **kwargs):
        return "server-value"

    mocker.patch.object(ConfigAsyncEndpoint, "_get", side_effect=fake_get)

    assert (
        await async_config.get("data_id", "DEFAULT_GROUP", cache=legacy_cache)
        == "server-value"
    )
    assert legacy_cache.get("data_id#DEFAULT_GROUP#") == "server-value"


@pytest.fixture
def legacy_cache_file(tmp_path):
    """Write a cache file in the use-nacos 0.1.6 ``{key: value}`` layout."""
    path = tmp_path / "legacy_cache.json"
    path.write_text(
        json.dumps(
            {
                "app.yaml#DEFAULT_GROUP#": "server:\n  port: 8080",
                "plain#DEFAULT_GROUP#": 1234,
            }
        ),
        encoding="utf-8",
    )
    return path


def test_file_cache_reads_legacy_plain_value_entries(legacy_cache_file):
    """Legacy ``{key: value}`` entries are read back unchanged and never expire."""
    cache = FileCache(file_path=str(legacy_cache_file))

    assert cache.get("app.yaml#DEFAULT_GROUP#") == "server:\n  port: 8080"
    assert cache.get("plain#DEFAULT_GROUP#") == 1234
    assert cache.exists("app.yaml#DEFAULT_GROUP#") is True
    assert cache.get("missing") is None


def test_file_cache_legacy_entry_survives_cleanup(legacy_cache_file):
    """Legacy entries have no expiry, so cleanup must not remove them."""
    cache = FileCache(file_path=str(legacy_cache_file))

    assert cache.cleanup_expired() == 0
    assert cache.get("app.yaml#DEFAULT_GROUP#") == "server:\n  port: 8080"


def test_file_cache_mixes_legacy_and_new_entries(tmp_path):
    """New writes keep the new layout while legacy entries stay readable."""
    path = tmp_path / "mixed_cache.json"
    path.write_text(json.dumps({"old#g#": "old-value"}), encoding="utf-8")

    cache = FileCache(file_path=str(path))
    cache.set("new#g#", "new-value", ttl=0.5)

    assert cache.get("old#g#") == "old-value"
    assert cache.get("new#g#") == "new-value"

    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["new#g#"]["value"] == "new-value"
    assert stored["new#g#"]["expires"] is not None


def test_file_cache_legacy_entry_is_normalized_on_write(tmp_path):
    """Reading a legacy file and writing it back normalizes the entries."""
    path = tmp_path / "legacy_rewrite.json"
    path.write_text(json.dumps({"old#g#": "old-value"}), encoding="utf-8")

    cache = FileCache(file_path=str(path))
    cache.set("other#g#", "other-value")

    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["old#g#"] == {"value": "old-value", "expires": None}
    assert cache.get("old#g#") == "old-value"
