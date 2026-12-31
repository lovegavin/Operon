"""FIX-091A: OPERONSI_CUDA_INDEX pins one CUDA wheel root ahead of the probes.

The measured order still decides between mirrors, but an operator can name the
root that serves this host best (a root gains the CUDA tag, a tagged directory
is used as-is, and a directory that serves no CUDA builds is ignored).
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi import environment_install as install  # noqa: E402

ALIYUN_CUDA = dict(install.CUDA_INDEX_CATALOG)["aliyun"]
OFFICIAL_CUDA = f"{install.CUDA_INDEX_BASE}/cu121"


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setattr(install, "_CUDA_PROBES", {})
    monkeypatch.setattr(install, "_CUDA_ORDERS", {})
    monkeypatch.delenv("OPERONSI_CUDA_INDEX", raising=False)
    monkeypatch.setattr(
        install, "_probe_cuda",
        lambda url, timeout=install.PIP_PROBE_SECONDS:
        {f"{ALIYUN_CUDA}/cu121": 0.4, OFFICIAL_CUDA: 0.05}.get(url))


def test_a_root_gains_the_cuda_tag_and_goes_first(monkeypatch):
    monkeypatch.setenv("OPERONSI_CUDA_INDEX", ALIYUN_CUDA)
    monkeypatch.setattr(install, "_serves_cuda", lambda url: True)
    ordered = install._cuda_index_order("2.3.1")
    assert ordered[0] == f"{ALIYUN_CUDA}/cu121"
    assert "cu121/cu121" not in " ".join(ordered)


def test_a_tagged_directory_is_used_as_is(monkeypatch):
    monkeypatch.setenv("OPERONSI_CUDA_INDEX", f"{ALIYUN_CUDA}/cu121")
    monkeypatch.setattr(install, "_serves_cuda", lambda url: True)
    assert install._cuda_index_order("2.3.1")[0] == f"{ALIYUN_CUDA}/cu121"


def test_a_root_without_cuda_wheels_is_ignored(monkeypatch):
    monkeypatch.setenv("OPERONSI_CUDA_INDEX", ALIYUN_CUDA)
    monkeypatch.setattr(install, "_serves_cuda", lambda url: False)
    monkeypatch.setattr(
        install, "_probe_cuda",
        lambda url, timeout=install.PIP_PROBE_SECONDS:
        0.05 if url == OFFICIAL_CUDA else None)
    ordered = install._cuda_index_order("2.3.1")
    assert ordered == [OFFICIAL_CUDA]


def test_no_pin_keeps_the_measured_order(monkeypatch):
    assert install._cuda_index_order("2.3.1")[0] == OFFICIAL_CUDA
