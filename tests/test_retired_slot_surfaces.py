"""Program entry and stale Studio bookmarks, per docs/protocol/README.md."""

import os
import subprocess
import sys

import pytest

from test_studio_analysis_live import live_studio, studio_chrome


@pytest.mark.parametrize("command", [
    "slot install", "slot-build build", "slot-installer install", "slot-installer list",
    "slot-installer uninstall", "slot-build.build", "slot-installer.install",
    "slot-installer.list", "slot-installer.uninstall",
])
def test_retired_commands_never_reach_installers(tmp_path, command):
    root = tmp_path / "旧安装"
    root.mkdir()
    env = {**os.environ, "OPERON_ROOT": str(root), "OPERON_DATA": str(root / "data"),
           "OPERON_SECRETS": str(root / "secrets"), "PYTHONUTF8": "1"}
    reply = subprocess.run(
        [sys.executable, "-B", "-m", "operon.entry", *command.split(), "--json"],
        env=env, capture_output=True, encoding="utf-8", timeout=20,
    )
    assert reply.returncode == 4 and "unknown_command" in reply.stderr, reply
    assert not reply.stdout
    assert not list(root.rglob("*.json"))
    assert not any((root / name).exists() for name in ("slots", "trees", "staging"))


BOOKMARK = r"""
  const nav = doc.querySelector('#nav');
  const win = doc.defaultView;
  nav.querySelector('a[href="#/operators"]').click();
  await wait('open catalog', () => !doc.querySelector('#page-operators').hidden);
  win.location.hash = '#/slots';
  await wait('overview fallback', () => !doc.querySelector('#page-overview').hidden
    && nav.querySelector('a.active').getAttribute('href') === '#/overview');
  await observe({
    links:nav.querySelectorAll('[href="#/slots"]').length,
    controls:doc.querySelectorAll('#page-slots, [accept*=".opslot"]').length,
    visible:doc.querySelector('#overview-cards').innerText
  });
"""


@pytest.mark.parametrize("live_studio", [BOOKMARK], indirect=True, ids=["old-bookmark"])
def test_old_studio_bookmark_opens_overview_without_install_controls(live_studio):
    seen = live_studio[0].get(timeout=35)
    assert "error" not in seen, seen
    assert seen["links"] == seen["controls"] == 0
    assert "槽位" not in seen["visible"] and "slots" not in seen["visible"].lower()
