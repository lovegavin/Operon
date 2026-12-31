"""FIX-086: pip_wheels lists one wheel per platform; the installer keeps its own.

esm2 declared a Linux-only ``torch_scatter`` link, so on Windows pip rejected the
whole command ("torch_scatter-...-linux_x86_64.whl is not a supported wheel on
this platform") and the environment failed even though every other requirement
was installable.  The installer now drops wheels built for another operating
system and says so in the log.
"""

from __future__ import annotations

import pytest

from operonsi import environment_install as install


LINUX = 'https://data.pyg.org/whl/torch-2.3.0%2Bcpu/torch_scatter-2.1.2%2Bpt23cpu-cp311-cp311-linux_x86_64.whl'
WINDOWS = 'https://data.pyg.org/whl/torch-2.3.0%2Bcpu/torch_scatter-2.1.2%2Bpt23cpu-cp311-cp311-win_amd64.whl'
MACOS = 'https://example.invalid/thing-1.0-cp311-cp311-macosx_11_0_arm64.whl'
CUDA_LINUX = 'jaxlib @ https://storage.googleapis.com/jax-releases/cuda12/jaxlib-0.4.23+cuda12.cudnn89-cp311-cp311-manylinux2014_x86_64.whl'


def _staging(tmp_path):
    staging = tmp_path / 'env'
    (staging / 'Scripts').mkdir(parents=True)
    (staging / 'Scripts' / 'python.exe').write_bytes(b'')
    return staging


def test_family_reads_the_platform_tag():
    assert install._wheel_family(LINUX) == 'linux'
    assert install._wheel_family(WINDOWS) == 'windows'
    assert install._wheel_family(MACOS) == 'darwin'
    assert install._wheel_family(CUDA_LINUX) == 'linux'
    assert install._wheel_family('torch==2.3.1') is None
    assert install._wheel_family('pydantic==2.14.3') is None
    assert install._wheel_family('https://example.invalid/numpy-2.0-cp311-cp311-any.whl') is None


def test_requirements_keep_the_host_wheel(monkeypatch):
    monkeypatch.setattr(install, '_host_wheel_family', lambda: 'windows')
    lines = []
    kept = install._wheel_requirements(['pydantic==2.14.3', LINUX, WINDOWS], lines.append)
    assert kept == ['pydantic==2.14.3', WINDOWS]
    assert any('skipping wheel built for linux' in line for line in lines)


def test_install_never_hands_pip_a_foreign_wheel(monkeypatch, tmp_path):
    monkeypatch.setattr(install, '_host_wheel_family', lambda: 'windows')
    calls = []

    def fake_pip_run(command, specs, **kwargs):
        calls.append(list(specs))

    monkeypatch.setattr(install, '_pip_run', fake_pip_run)
    lines = []
    entry = {'pip_wheels': ['pydantic==2.14.3', LINUX, WINDOWS, CUDA_LINUX]}
    install._install(entry, _staging(tmp_path), lines.append)

    wheel_call = calls[-1]
    assert wheel_call == ['pydantic==2.14.3', WINDOWS]
    assert any('skipping wheel built for linux: ' + LINUX in line for line in lines)


def test_only_foreign_wheels_skips_the_pip_step(monkeypatch, tmp_path):
    monkeypatch.setattr(install, '_host_wheel_family', lambda: 'windows')
    calls = []
    monkeypatch.setattr(install, '_pip_run', lambda command, specs, **kwargs: calls.append(list(specs)))
    install._install({'pip_wheels': [LINUX, CUDA_LINUX]}, _staging(tmp_path), [].append)
    # Only the build-tooling bootstrap may run; no wheel file is handed to pip.
    assert [spec for spec in calls for spec in spec if spec.endswith('.whl')] == []
