import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operonsi.library_install import restore_library


class FakePlugins:
    """Stand-in for PluginManager: state() republishes a bundled catalog."""

    def __init__(self, directory):
        self.directory = directory
        self.registry = directory / "registry.json"
        self.published = 0

    def state(self):
        if not self.registry.exists():
            self.registry.write_text(json.dumps({
                "protocol_version": "3.0",
                "package_protocol_version": "3.0",
                "packages": [{"name": "base"}],
                "descriptors": [],
            }), encoding="utf-8")
            self.published += 1
        return json.loads(self.registry.read_text(encoding="utf-8"))


def test_restore_rebuilds_a_missing_registry(tmp_path):
    plugins = FakePlugins(tmp_path / "library")
    plugins.directory.mkdir()
    result = restore_library(plugins)
    assert result["restored"] is True
    assert result["registry_exists"] is True
    assert result["packages"] == 1
    assert plugins.published == 1


def test_restore_is_idempotent(tmp_path):
    plugins = FakePlugins(tmp_path / "library")
    plugins.directory.mkdir()
    restore_library(plugins)
    result = restore_library(plugins)
    assert result["restored"] is False
    assert result["registry_exists"] is True
    assert plugins.published == 1
