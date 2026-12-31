import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operonsi import installation


def _app(tmp_path):
    app = tmp_path / "OperonSI Studio"
    version = app / "versions" / "6.0.0-abc"
    version.mkdir(parents=True)
    (app / "data").mkdir()
    return app, version


def test_sibling_workspace_is_accepted(tmp_path):
    app, version = _app(tmp_path)
    sibling = tmp_path / "workspace"
    sibling.mkdir()
    (app / "data" / "installation.json").write_text(
        json.dumps({"workspace": str(sibling)}), encoding="utf-8")
    assert installation.workspace_root(version) == sibling


def test_real_application_root_is_still_accepted(tmp_path):
    app, version = _app(tmp_path)
    inside = app / "workspace"
    inside.mkdir()
    (app / "data" / "installation.json").write_text(
        json.dumps({"workspace": "workspace"}), encoding="utf-8")
    assert installation.workspace_root(version) == inside


def test_arbitrary_outside_workspace_is_rejected(tmp_path):
    app, version = _app(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (app / "data" / "installation.json").write_text(
        json.dumps({"workspace": str(outside)}), encoding="utf-8")
    try:
        installation.workspace_root(version)
    except ValueError:
        pass
    else:
        raise AssertionError("outside workspace accepted")


def test_default_is_the_sibling(tmp_path):
    app, version = _app(tmp_path)
    assert installation.workspace_root(version) == tmp_path / "workspace"
