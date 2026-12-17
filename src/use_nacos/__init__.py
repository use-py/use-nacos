from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version

try:
    __version__ = _version("use-nacos")
except PackageNotFoundError:
    __version__ = "0.0.0"

from use_nacos.client import NacosAsyncClient, NacosClient

__all__ = ["NacosClient", "NacosAsyncClient"]
