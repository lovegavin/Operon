"""FIX-090: every index is catalogued, probed, and the fastest one is used.

The user asked for the official index as the authoritative path plus every
mirror, each carrying a probe so the install picks whatever answers fastest on
this host.  Unreachable entries stay in the catalogue with a failed probe.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi import environment_install as install  # noqa: E402

OFFICIAL = install.PIP_FALLBACK_INDEX
TUNA = "https://pypi.tuna.tsinghua.edu.cn/simple"
TENCENT = "https://mirrors.cloud.tencent.com/pypi/simple"
MISS = ("ERROR: Could not find a version that satisfies the requirement torch==2.3.1 "
        "(from versions: none)")


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setattr(install, "_PIP_PROBES", {})
    monkeypatch.setattr(install, "_PIP_INDEX_ORDER", None)
    monkeypatch.delenv("OPERONSI_PIP_INDEX", raising=False)


def _latencies(monkeypatch, values):
    calls = []

    def fake_probe(url, timeout=install.PIP_PROBE_SECONDS):
        calls.append(url)
        return values.get(url)

    monkeypatch.setattr(install, "_probe_index", fake_probe)
    return calls


def test_catalogue_lists_the_official_index_and_every_mirror():
    names = [name for name, _ in install.PIP_INDEX_CATALOG]
    urls = [url for _, url in install.PIP_INDEX_CATALOG]

    assert names[0] == "pypi"
    assert urls[0] == OFFICIAL
    assert len(names) >= 10
    assert len(set(names)) == len(names)
    assert all(url.startswith("https://") for url in urls)
    assert all(install._probe_url(url).endswith("/pip/") for url in urls)


def test_order_is_the_measured_latency(monkeypatch):
    _latencies(monkeypatch, {OFFICIAL: 0.40, TUNA: 0.10, TENCENT: 0.25})

    attempts = install._pip_index_attempts()

    assert [attempt[-1] for attempt in attempts] == [TUNA, TENCENT, OFFICIAL]


def test_official_index_survives_a_failed_probe(monkeypatch):
    _latencies(monkeypatch, {OFFICIAL: None, TUNA: 0.10})

    attempts = install._pip_index_attempts()

    assert [attempt[-1] for attempt in attempts] == [TUNA, OFFICIAL]


def test_catalogue_keeps_unreachable_entries_with_a_failed_probe(monkeypatch):
    _latencies(monkeypatch, {OFFICIAL: 0.40, TUNA: 0.10})

    rows = install.pip_index_catalog()

    assert len(rows) == len(install.PIP_INDEX_CATALOG)
    assert rows[0]["name"] == "tuna" and rows[0]["latency_ms"] == 100
    failed = [row for row in rows if not row["reachable"]]
    assert failed and all(row["latency_ms"] is None for row in failed)
    assert any(row["index_url"] == OFFICIAL and row["reachable"] for row in rows)


def test_product_override_skips_probing(monkeypatch):
    def boom(*args, **kwargs):  # pragma: no cover - must not be reached
        raise AssertionError("OPERONSI_PIP_INDEX must not be probed")

    monkeypatch.setenv("OPERONSI_PIP_INDEX", "https://mirror.internal/simple")
    monkeypatch.setattr(install, "_probe_index", boom)

    attempts = install._pip_index_attempts()

    assert attempts == [["--index-url", "https://mirror.internal/simple"],
                        ["--index-url", OFFICIAL]]


def test_probes_are_measured_once_per_process(monkeypatch):
    calls = _latencies(monkeypatch, {OFFICIAL: 0.30, TUNA: 0.10})

    install._pip_index_attempts()
    install._pip_index_attempts()

    assert len(calls) == len(install.PIP_INDEX_CATALOG)


def test_pip_run_falls_through_to_the_next_fastest_index(monkeypatch):
    _latencies(monkeypatch, {OFFICIAL: 0.30, TUNA: 0.10})
    seen = []

    def fake_run(argv, **kwargs):
        seen.append([str(item) for item in argv])
        if len(seen) == 1:
            raise RuntimeError(f"python -m pip exited with 1: {MISS}")
        return "ok"

    monkeypatch.setattr(install, "_run", fake_run)
    command = ["C:/env/python.exe", "-X", "utf8", "-m", "pip", "install"]

    assert install._pip_run(command, ["torch==2.3.1"], log=lambda line: None,
                            env={}, timeout=60) == "ok"
    assert TUNA in seen[0]
    assert seen[1][-3:] == ["--index-url", OFFICIAL, "torch==2.3.1"]


def test_cuda_catalogue_is_probed_per_tag(monkeypatch):
    probed = []

    def fake_cuda_probe(url, timeout=install.PIP_PROBE_SECONDS):
        probed.append(url)
        return 0.2 if "download.pytorch.org" in url else None

    monkeypatch.setattr(install, "_probe_cuda", fake_cuda_probe)
    monkeypatch.setattr(install, "_CUDA_PROBES", {})
    monkeypatch.setattr(install, "_CUDA_ORDERS", {})

    order = install._cuda_index_order("2.3.1")

    assert order == ["https://download.pytorch.org/whl/cu121"]
    assert all(url.endswith("/cu121") for url in probed)
    assert len(probed) == len(install.CUDA_INDEX_CATALOG)
