"""A GPU environment must not silently install the CPU build of torch."""

from __future__ import annotations

import pytest

from operonsi import environment_install as env

ALIYUN_PYPI = "https://mirrors.aliyun.com/pypi/simple"
CUDA121 = "https://download.pytorch.org/whl/cu121"
CUDA124 = "https://download.pytorch.org/whl/cu124"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """The installer probes indexes; tests pin the measured results."""
    monkeypatch.setattr(env, "_probe_index", lambda url, timeout=3.0: None)
    monkeypatch.setattr(env, "_probe_cuda", lambda url, timeout=3.0: None)
    monkeypatch.setattr(env, "_PIP_PROBES", {})
    monkeypatch.setattr(env, "_PIP_INDEX_ORDER", None)
    monkeypatch.setattr(env, "_CUDA_PROBES", {})
    monkeypatch.setattr(env, "_CUDA_ORDERS", {})
    monkeypatch.delenv("OPERONSI_PIP_INDEX", raising=False)


def _command():
    return ["python.exe", "-X", "utf8", "-m", "pip", "install", "--prefix", "S"]


def test_cuda_index_mapping_and_detection():
    assert env._cuda_tag_for("2.3.1") == "cu121"
    assert env._cuda_index_for("2.3.1") == CUDA121
    assert env._cuda_index_for("2.6.0") == CUDA124
    assert env._cuda_index_for("2.7.1") == "https://download.pytorch.org/whl/cu126"
    assert env._cuda_index_for("not-a-version") is None
    assert env._serves_cuda(CUDA121) is True
    assert env._serves_cuda("https://mirrors.aliyun.com/pytorch-wheels/cu121") is True
    assert env._serves_cuda(ALIYUN_PYPI) is False
    assert env._serves_cuda("") is False


def test_cpu_only_mirror_is_skipped_for_cuda_torch(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))

    monkeypatch.setattr(env, "_run", fake_run)
    notes = []
    entry = {"torch_cuda": True, "torch_version": "2.3.1", "torch_index_url": ALIYUN_PYPI}
    env._install_torch(entry, _command(), {}, notes.append)
    assert len(calls) == 1
    assert CUDA121 in calls[0]
    assert ALIYUN_PYPI not in calls[0]
    assert any("does not carry CUDA builds" in note for note in notes)


def test_declared_cuda_index_is_used_first(monkeypatch):
    calls = []

    def failing_once(argv, **kwargs):
        calls.append(list(argv))
        if len(calls) == 1:
            raise RuntimeError("Could not find a version that satisfies the requirement torch==2.3.1")

    monkeypatch.setattr(env, "_run", failing_once)
    monkeypatch.setattr(env, "_cuda_index_order", lambda version, log=None: [CUDA124])
    entry = {"torch_cuda": True, "torch_version": "2.3.1", "torch_index_url": CUDA121}
    env._install_torch(entry, _command(), {}, None)
    assert calls[0][-3:] == ["--index-url", CUDA121, "torch==2.3.1"]
    assert calls[1][-3:] == ["--index-url", CUDA124, "torch==2.3.1"]


def test_cuda_failure_never_installs_the_cpu_build(monkeypatch):
    calls = []

    def failing_run(argv, **kwargs):
        calls.append(list(argv))
        raise RuntimeError("Could not find a version that satisfies the requirement torch==2.3.1")

    monkeypatch.setattr(env, "_run", failing_run)
    entry = {"torch_cuda": True, "torch_version": "2.3.1"}
    with pytest.raises(RuntimeError, match="CUDA build of torch 2.3.1"):
        env._install_torch(entry, _command(), {}, None)
    assert calls
    assert all("pypi.org/simple" not in " ".join(call) for call in calls)


def test_cpu_environment_tries_the_declared_index_then_the_measured_order(monkeypatch):
    calls = []

    def failing_once(argv, **kwargs):
        calls.append(list(argv))
        if len(calls) == 1:
            raise RuntimeError("ERROR: Could not find a version that satisfies the requirement torch==2.3.1")

    monkeypatch.setattr(env, "_run", failing_once)
    entry = {"torch_cpu": True, "torch_version": "2.3.1", "torch_index_url": ALIYUN_PYPI}
    env._install_torch(entry, _command(), {}, None)
    assert ALIYUN_PYPI in calls[0]
    assert "https://pypi.org/simple" in calls[-1]
    assert len(calls) == 2
