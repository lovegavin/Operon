"""FIX-085: a CPU torch install falls back to the public index.

``esm2`` originally declared ``torch_cuda`` with ``torch_version 2.3.1`` and no
``torch_index_url``.  ``_install_torch`` then made a single attempt against the
interpreter's configured index (a regional mirror that did not carry the wheel)
and failed with ``ERROR: Could not find a version that satisfies the requirement
torch==2.3.1 (from versions: none)`` while ``https://pypi.org/simple`` served
it.  FIX-085 added the public-index fallback; FIX-089/FIX-090 made the public
index authoritative and the mirrors probed, so the CPU path now tries the
declared index first and then the indexes ordered by measured latency, always
ending with ``https://pypi.org/simple``.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi import environment_install as install  # noqa: E402

MISS = ("ERROR: Could not find a version that satisfies the requirement torch==2.3.1 "
        "(from versions: none)")
PYPI = "https://pypi.org/simple"
TUNA = "https://pypi.tuna.tsinghua.edu.cn/simple"
ALIYUN = "https://mirrors.aliyun.com/pypi/simple"


@pytest.fixture(autouse=True)
def no_network_probes(monkeypatch):
    """No probe leaves the test process; every cache starts empty."""
    monkeypatch.setattr(install, "_probe_index", lambda url, timeout=3.0: None)
    install._PIP_PROBES.clear()
    install._PIP_INDEX_ORDER = None
    install._CUDA_PROBES.clear()
    install._CUDA_ORDERS.clear()
    yield
    install._PIP_PROBES.clear()
    install._PIP_INDEX_ORDER = None
    install._CUDA_PROBES.clear()
    install._CUDA_ORDERS.clear()


def _indexes(calls):
    return [command[command.index("--index-url") + 1] if "--index-url" in command else None
            for command in calls]


def test_cpu_torch_falls_back_to_the_public_index(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        if len(calls) == 1:
            raise RuntimeError(MISS)
        return "ok"

    logs = []
    monkeypatch.setattr(install, "_run", fake_run)

    install._install_torch({"torch_cuda": False, "torch_version": "2.3.1",
                            "torch_index_url": TUNA}, ["python"], {}, logs.append)

    indexes = _indexes(calls)
    assert len(calls) == 2
    assert indexes[0] == TUNA
    assert "torch==2.3.1" in calls[0]
    assert calls[1][-3:] == ["--index-url", PYPI, "torch==2.3.1"]
    assert any("torch install through" in line and "failed" in line for line in logs)


def test_declared_index_is_first_and_probes_order_the_rest(monkeypatch):
    monkeypatch.setattr(install, "_probe_index",
                        lambda url, timeout=3.0: 0.5 if url == TUNA else None)
    calls = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        raise RuntimeError(MISS)

    monkeypatch.setattr(install, "_run", fake_run)

    with pytest.raises(RuntimeError, match="Could not find a version"):
        install._install_torch({"torch_cuda": False, "torch_version": "2.3.1",
                                "torch_index_url": ALIYUN}, ["python"], {}, None)

    indexes = _indexes(calls)
    assert indexes[0] == ALIYUN
    assert indexes[-1] == PYPI
    assert indexes.count(PYPI) == 1
    assert TUNA in indexes


def test_a_declared_public_index_is_never_repeated(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        raise RuntimeError(MISS)

    monkeypatch.setattr(install, "_run", fake_run)

    with pytest.raises(RuntimeError):
        install._install_torch({"torch_cuda": False, "torch_version": "2.3.1",
                                "torch_index_url": PYPI}, ["python"], {}, None)

    assert _indexes(calls).count(PYPI) == 1
