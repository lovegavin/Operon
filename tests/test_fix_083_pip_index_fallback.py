"""FIX-083/FIX-089: pip always resolves through the official index.

``core`` preparation reported ``ERROR: Could not find a version that satisfies
the requirement torch==2.3.1 (from versions: none)`` because the machine's pip
configuration pointed at a regional mirror that did not carry the wheel, while
``https://pypi.org/simple`` served it immediately.  The same mirrors also serve
CPU builds where a CUDA wheel was declared, so the installer names the official
index explicitly and ignores the machine-wide configuration; a single transient
miss is retried once before a dependency is reported unavailable.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi import environment_install as install  # noqa: E402

MISS = ("ERROR: Could not find a version that satisfies the requirement torch==2.3.1 "
        "(from versions: none)")
TSUNA = "https://pypi.tuna.tsinghua.edu.cn/simple"
PYPI = "https://pypi.org/simple"


def _official_only(monkeypatch):
    """Pin the measured order so the test never touches the network."""
    monkeypatch.setattr(install, "_index_order", lambda log=None: [PYPI])


def test_user_mirror_is_ignored_in_favour_of_the_official_index(monkeypatch):
    monkeypatch.delenv("OPERONSI_PIP_INDEX", raising=False)
    monkeypatch.setenv("PIP_INDEX_URL", TSUNA)
    _official_only(monkeypatch)

    attempts = install._pip_index_attempts()

    assert attempts == [["--index-url", PYPI]]
    assert all(TSUNA not in " ".join(attempt) for attempt in attempts)


def test_product_override_precedes_the_official_index(monkeypatch):
    monkeypatch.setenv("OPERONSI_PIP_INDEX", "https://mirror.internal/simple")
    monkeypatch.setenv("PIP_INDEX_URL", TSUNA)

    attempts = install._pip_index_attempts()

    assert attempts[0] == ["--index-url", "https://mirror.internal/simple"]
    assert attempts[-1] == ["--index-url", PYPI]


def test_pip_run_uses_the_official_index_without_configuration(monkeypatch):
    monkeypatch.delenv("OPERONSI_PIP_INDEX", raising=False)
    monkeypatch.delenv("PIP_INDEX_URL", raising=False)
    _official_only(monkeypatch)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append([str(item) for item in argv])
        return "ok"

    monkeypatch.setattr(install, "_run", fake_run)
    command = ["C:/env/python.exe", "-X", "utf8", "-m", "pip", "install"]

    assert install._pip_run(command, ["torch==2.3.1"], log=lambda line: None,
                            env={}, timeout=60) == "ok"
    assert len(calls) == 1
    assert calls[0][-3:] == ["--index-url", PYPI, "torch==2.3.1"]


def test_pip_run_retries_a_transient_index_miss(monkeypatch):
    monkeypatch.delenv("OPERONSI_PIP_INDEX", raising=False)
    monkeypatch.setenv("PIP_INDEX_URL", TSUNA)
    _official_only(monkeypatch)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append([str(item) for item in argv])
        if len(calls) == 1:
            raise RuntimeError(f"python -m pip exited with 1: {MISS}")
        return "ok"

    monkeypatch.setattr(install, "_run", fake_run)
    command = ["C:/env/python.exe", "-X", "utf8", "-m", "pip", "install"]

    assert install._pip_run(command, ["torch==2.3.1"], flags=("--prefer-binary",),
                            log=lambda line: None, env={}, timeout=60) == "ok"
    assert len(calls) == 2, calls
    assert all(PYPI in call for call in calls)
    assert all(TSUNA not in " ".join(call) for call in calls)


def test_pip_run_does_not_retry_a_build_failure(monkeypatch):
    _official_only(monkeypatch)
    cwd = []

    def fake_run(argv, **kwargs):
        cwd.append(list(argv))
        raise RuntimeError("python -m pip exited with 1: error: subprocess-exited-with-error")

    monkeypatch.setattr(install, "_run", fake_run)

    try:
        install._pip_run(["python", "-m", "pip", "install"], ["torch==2.3.1"],
                         log=lambda line: None, env={}, timeout=60)
    except RuntimeError:
        pass
    else:  # pragma: no cover - the failure must propagate
        raise AssertionError("a build failure must not be retried as an index miss")
    assert len(cwd) == 1
