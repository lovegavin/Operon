"""Installed launchers must honour an explicit ``--root`` over install state."""

from __future__ import annotations

import json
import os

import pytest

from scripts import host_entry


def _install(tmp_path):
    install = tmp_path / "install"
    (install / "releases").mkdir(parents=True)
    (install / "current.json").write_text(json.dumps({"build": 1}), encoding="utf-8")
    (install / "installation.json").write_text(
        json.dumps(
            {
                "root_dir": str(tmp_path / "installed-root"),
                "data_root": str(tmp_path / "installed-root" / "data"),
                "secrets_root": str(tmp_path / "installed-root" / "secrets"),
            }
        ),
        encoding="utf-8",
    )
    return install


def _call(monkeypatch, install, argv):
    # host_entry writes os.environ directly; isolate the launcher environment
    # so it cannot leak into later tests in the same process.
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr(host_entry, "_install_root", lambda: install)
    monkeypatch.setattr(host_entry, "current_release", lambda _install: None)
    for name in ("OPERONSI_ROOT", "OPERONSI_DATA", "OPERONSI_SECRETS"):
        monkeypatch.delenv(name, raising=False)
    import operonsi.entry

    seen = {}
    monkeypatch.setattr(
        operonsi.entry,
        "main",
        lambda value: seen.update(argv=list(value), env=dict(os.environ)) or 0,
    )
    assert host_entry.main(argv) == 0
    return seen


def test_installed_launcher_uses_installation_root_by_default(tmp_path, monkeypatch):
    install = _install(tmp_path)
    seen = _call(monkeypatch, install, ["root", "status", "--json"])
    assert seen["argv"] == ["root", "status", "--json"]
    assert seen["env"]["OPERONSI_ROOT"] == str(tmp_path / "installed-root")
    assert seen["env"]["OPERONSI_DATA"] == str(tmp_path / "installed-root" / "data")
    assert seen["env"]["OPERONSI_SECRETS"] == str(tmp_path / "installed-root" / "secrets")


@pytest.mark.parametrize("form", ["separate", "equals"])
def test_explicit_root_is_not_redirected_by_installation_env(tmp_path, monkeypatch, form):
    install = _install(tmp_path)
    other = tmp_path / "other-root"
    if form == "separate":
        argv = ["--root", str(other), "root", "status", "--json"]
    else:
        argv = ["--root=" + str(other), "root", "status", "--json"]
    seen = _call(monkeypatch, install, argv)
    assert seen["argv"] == argv
    assert "OPERONSI_DATA" not in seen["env"]
    assert "OPERONSI_SECRETS" not in seen["env"]
    assert "OPERONSI_ROOT" not in seen["env"]
