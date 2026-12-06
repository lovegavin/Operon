"""Tests for environment-install network behaviour (FIX-095).

Two real defects found while installing 13 Windows environments into a fresh
5.12.29 installation (r3):

* the desktop proxy environment leaked into every pip/conda child, and the
  local release proxy answers ``403 Forbidden`` for ``download.pytorch.org``,
  so the CUDA torch wheels could never be downloaded;
* ``jax`` 0.4.23 no longer depends on ``jaxlib`` (it moved to the ``cpu`` and
  ``cuda12`` extras), and the only wheel the spec declared was the Linux CUDA
  one, which is filtered on Windows -- the environment failed its readiness
  probe with ``ModuleNotFoundError: jax requires jaxlib to be installed``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from operon import environment_install as ei

ROOT = Path(__file__).resolve().parents[1]


class TestPackageHostsBypassTheProxy:
    def test_the_public_indexes_are_added_to_no_proxy(self):
        env = {'HTTP_PROXY': 'http://proxy:1', 'HTTPS_PROXY': 'http://proxy:1'}
        ei._package_no_proxy(env)
        entries = env['NO_PROXY'].split(',')
        for host in ('pypi.org', 'files.pythonhosted.org', 'download.pytorch.org',
                     'mirrors.aliyun.com', 'pypi.tuna.tsinghua.edu.cn'):
            assert host in entries
        assert env['no_proxy'] == env['NO_PROXY']

    def test_an_explicit_environment_proxy_replaces_the_inherited_one(self, monkeypatch):
        monkeypatch.setenv('OPERON_ENV_PROXY', 'http://internal:8080')
        env = {'HTTPS_PROXY': 'http://desktop-proxy:99', 'NO_PROXY': 'localhost'}
        ei._package_no_proxy(env)
        assert env['HTTPS_PROXY'] == 'http://internal:8080'
        assert env['HTTP_PROXY'] == 'http://internal:8080'
        assert env['NO_PROXY'] == 'localhost'

    def test_no_proxy_is_left_alone_without_a_proxy_setting(self):
        env = {'NO_PROXY': 'localhost'}
        ei._package_no_proxy(env)
        assert env == {'NO_PROXY': 'localhost'}


class TestTheJaxEnvironmentsDeclareAWindowsJaxlib:
    @pytest.mark.parametrize('name', ('alphafold2', 'colabfold'))
    def test_the_windows_wheel_is_declared(self, name):
        spec = json.loads((ROOT / 'library' / 'seed' / 'operon' / 'environments.json')
                          .read_text(encoding='utf-8'))
        environments = spec.get('environments') or spec
        requirements = environments[name]['requirements']
        windows = [r for r in requirements
                   if r.startswith('jaxlib==') and "sys_platform == 'win32'" in r]
        assert windows, requirements

def test_the_cuda_redirect_host_bypasses_the_proxy():
    """pip follows torch's 302 to download-r2.pytorch.org; that host needs the bypass too."""
    env = {"HTTP_PROXY": "http://127.0.0.1:18080", "HTTPS_PROXY": "http://127.0.0.1:18080"}
    ei._package_no_proxy(env)
    entries = env["NO_PROXY"].split(",")
    assert "download-r2.pytorch.org" in entries
    assert ".pytorch.org" in entries
    assert ".googleapis.com" in entries

def test_pyg_wheel_host_is_reachable_without_the_proxy():
    """torch-scatter/torch-sparse wheels come from data.pyg.org (B24)."""
    from operon.environment_install import _package_no_proxy

    env = {'HTTP_PROXY': 'http://127.0.0.1:18080', 'HTTPS_PROXY': 'http://127.0.0.1:18080'}
    _package_no_proxy(env)
    entries = {item.strip().lower() for item in env['NO_PROXY'].split(',')}
    assert '.pyg.org' in entries or 'data.pyg.org' in entries
