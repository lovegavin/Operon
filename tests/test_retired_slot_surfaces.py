"""Retired slot commands and bookmarks under docs/protocol/README.md."""

import json
import os
import subprocess
import sys

import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_workspace_contract_review import site


RETIRED = [
    "slot install", "slot-build build", "slot-installer install", "slot-installer list",
    "slot-installer uninstall", "slot-build.build", "slot-installer.install",
    "slot-installer.list", "slot-installer.uninstall",
]


@pytest.mark.parametrize("command", RETIRED)
def test_retired_commands_never_reach_installers(tmp_path, command):
    root = tmp_path / "旧安装"
    root.mkdir()
    env = {**os.environ, "OPERONSI_ROOT": str(root), "OPERONSI_DATA": str(root / "data"),
           "OPERONSI_SECRETS": str(root / "secrets"), "PYTHONUTF8": "1"}
    for key in ("OPERONSI_URL", "OPERONSI_SESSION", "OPERONSI_CA_FILE"):
        env.pop(key, None)
    reply = subprocess.run(
        [sys.executable, "-B", "-m", "operonsi.entry", *command.split(), "--json"],
        env=env, capture_output=True, encoding="utf-8", timeout=20,
    )
    error = json.loads(reply.stderr)["error"]
    assert reply.returncode == 2 and error["code"] == "client_error" and "--url" in error["message"]
    assert not reply.stdout
    assert not list(root.rglob("*.json"))
    assert not any((root / name).exists() for name in ("slots", "trees", "staging"))


def test_slots_are_unavailable_to_the_owner_even_with_the_service_url(site):
    catalog = {row["id"] for row in site.cli("catalog", owner=True)["commands"]}
    tools = site.mcp(owner=True)
    assert "workspace.list" in catalog and "workspace__list" in tools
    assert not any(name.startswith("slot") for name in catalog | tools)
    api = site.headers(site.call("api-token.issue", auth=site.owner, scope="@all")["key"])
    for command in RETIRED:
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-m", "operonsi.entry", "--url", str(site.client.base_url),
             "--ca-file", str(site.root / "data/OperonSI-Trust.cer"), "--user", "owner", "--password-stdin",
             *command.split()], input=site.password + "\n", capture_output=True, encoding="utf-8", timeout=30,
        )
        assert result.returncode == 3 and not result.stdout
        assert json.loads(result.stderr)["error"]["code"] == "unknown_command"
        for auth in (site.owner, api):
            reply = site.request(command.replace(" ", "."), auth=auth)
            assert reply.status_code == 404 and reply.json()["error"]["code"] == "unknown_command"
    assert not any((site.accounts.data_root / name).exists() for name in ("slots", "staging"))


BOOKMARK = r"""
  const nav = doc.querySelector('#nav');
  const win = doc.defaultView;
  await workspacePage('operators');
  win.location.hash = '#/slots';
  await wait('canvas fallback', () => win.location.hash === '#/canvas'
    && !doc.querySelector('#page-canvas').hidden && doc.querySelector('#page-operators').hidden
    && nav.querySelector('a.active')?.getAttribute('href') === '#/canvas');
  await observe({
    links:nav.querySelectorAll('[href="#/slots"]').length,
    controls:doc.querySelectorAll('#page-slots, [accept*=".opslot"]').length,
    visible:doc.querySelector('#page-canvas').innerText
  });
"""


@pytest.mark.parametrize("live_studio", [BOOKMARK], indirect=True, ids=["old-bookmark"])
def test_old_studio_bookmark_opens_canvas_without_install_controls(live_studio):
    seen = live_studio[0].get(timeout=35)
    assert "error" not in seen, seen
    assert seen["links"] == seen["controls"] == 0
    assert "槽位" not in seen["visible"] and "slots" not in seen["visible"].lower()
