"""Tests for environment-install network behaviour (FIX-095).

Two real defects found while installing 13 Windows environments into a fresh
5.12.29 installation (r3):

* the desktop proxy environment leaked into every pip/conda child, and the
  local release proxy answers ``403 Forbidden`` for ``download.pytorch.org``,
  so the CUDA torch wheels could never be downloaded;
* ``jax`` 0.4.23 no longer depends on ``jaxlib`` at its base (it is declared
  through extras). The original Windows fix pinned the CPU wheel separately
  because the only wheel then declared was the Linux CUDA one. These two
  environments are now Linux-only: a Windows-only pin is inactive while
  requirements are installed before the CUDA wheel, and chex 0.1.86 requires
  an unbounded ``jaxlib>=0.1.37``, so pip backtracks through newer jaxlibs.
  The CPU pin must therefore be active on Linux; pip_wheels still replaces it
  with the matching CUDA 12 build afterwards.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from packaging.requirements import Requirement

from operonsi import environment_install as ei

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
        monkeypatch.setenv('OPERONSI_ENV_PROXY', 'http://internal:8080')
        env = {'HTTPS_PROXY': 'http://desktop-proxy:99', 'NO_PROXY': 'localhost'}
        ei._package_no_proxy(env)
        assert env['HTTPS_PROXY'] == 'http://internal:8080'
        assert env['HTTP_PROXY'] == 'http://internal:8080'
        assert env['NO_PROXY'] == 'localhost'

    def test_no_proxy_is_left_alone_without_a_proxy_setting(self):
        env = {'NO_PROXY': 'localhost'}
        ei._package_no_proxy(env)
        assert env == {'NO_PROXY': 'localhost'}


class TestTheJaxEnvironmentsDeclareALinuxJaxlib:
    CUDA_WHEEL = 'jaxlib-0.4.23+cuda12.cudnn89-cp311-cp311-manylinux2014_x86_64.whl'

    @pytest.mark.parametrize('name', ('alphafold2', 'colabfold'))
    def test_linux_requirements_pin_jaxlib_before_the_cuda_wheel(self, name):
        spec = json.loads((ROOT / 'library' / 'seed' / 'operonsi' / 'environments.json')
                          .read_text(encoding='utf-8'))
        environments = spec.get('environments') or spec
        entry = environments[name]
        assert entry['platforms'] == ['linux']

        requirements = [Requirement(text) for text in entry['requirements']]
        pins = [req for req in requirements
                if req.name.lower() == 'jaxlib' and req.marker is not None]
        assert len(pins) == 1, entry['requirements']
        pin = pins[0]
        assert str(pin.specifier) == '==0.4.23'
        assert pin.marker.evaluate({'sys_platform': 'linux'}) is True
        assert pin.marker.evaluate({'sys_platform': 'win32'}) is False

        wheels = [Requirement(text) for text in entry['pip_wheels']]
        assert any(req.name.lower() == 'jaxlib'
                   and req.url.endswith(self.CUDA_WHEEL) for req in wheels)
        if name == 'colabfold':
            assert 'cuda-nvcc-tools=12.2.140' in entry['conda_packages']
            scipy_requirements = [req for req in requirements if req.name.lower() == 'scipy']
            assert len(scipy_requirements) == 1, entry['requirements']
            assert str(scipy_requirements[0].specifier) == '==1.12.0'
            assert scipy_requirements[0].marker is None
        else:
            assert not any(package.startswith('cuda-nvcc-tools=')
                           for package in entry['conda_packages'])
            # Keep alphafold2's pre-existing unpinned SciPy requirement unchanged.
            assert [str(req) for req in requirements if req.name.lower() == 'scipy'] == ['scipy']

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
    from operonsi.environment_install import _package_no_proxy

    env = {'HTTP_PROXY': 'http://127.0.0.1:18080', 'HTTPS_PROXY': 'http://127.0.0.1:18080'}
    _package_no_proxy(env)
    entries = {item.strip().lower() for item in env['NO_PROXY'].split(',')}
    assert '.pyg.org' in entries or 'data.pyg.org' in entries
