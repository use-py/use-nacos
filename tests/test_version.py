import importlib.metadata

import use_nacos


def test_version_matches_installed_metadata():
    assert use_nacos.__version__ == importlib.metadata.version("use-nacos")
