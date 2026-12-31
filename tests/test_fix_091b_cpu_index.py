"""FIX-091B: a CPU torch build must not be tied to one hard-coded index."""

from __future__ import annotations

from pathlib import Path

import pytest

import operonsi.environment_install as environment_install


def test_a_mirror_root_gains_the_cpu_suffix() -> None:
    assert (
        environment_install._resolve_cpu_index("https://mirrors.aliyun.com/pytorch-wheels")
        == "https://mirrors.aliyun.com/pytorch-wheels/cpu"
    )
    assert (
        environment_install._resolve_cpu_index("https://mirrors.aliyun.com/pytorch-wheels/")
        == "https://mirrors.aliyun.com/pytorch-wheels/cpu"
    )


def test_full_index_urls_are_kept_verbatim() -> None:
    for url in (
        "https://download.pytorch.org/whl/cpu",
        "https://download.pytorch.org/whl/cpu/",
        "https://mirrors.example.com/whl",
        "https://mirrors.example.com/whl/",
    ):
        expected = url.rstrip("/")
        if expected.endswith("/whl"):
            expected += "/cpu"
        assert environment_install._resolve_cpu_index(url) == expected
    assert environment_install._resolve_cpu_index("") == ""


def test_a_cuda_index_is_rejected() -> None:
    with pytest.raises(ValueError, match="CUDA index"):
        environment_install._resolve_cpu_index("https://download.pytorch.org/whl/cu121")


def test_an_explicit_pin_is_the_only_source(monkeypatch) -> None:
    monkeypatch.setenv("OPERONSI_TORCH_CPU_INDEX", "https://mirrors.example.com/wheels")
    order = environment_install._cpu_index_order()
    assert order == ["https://mirrors.example.com/wheels/cpu"]


def test_without_a_pin_only_the_official_index_is_used(monkeypatch) -> None:
    monkeypatch.delenv("OPERONSI_TORCH_CPU_INDEX", raising=False)
    assert environment_install._cpu_index_order() == [environment_install.OFFICIAL_CPU_INDEX]


def test_a_failing_pin_raises_instead_of_falling_back(monkeypatch) -> None:
    calls = []
    monkeypatch.setenv("OPERONSI_TORCH_CPU_INDEX", "https://mirrors.example.com/wheels")
    def boom(*a, **k):
        calls.append(a)
        raise RuntimeError("boom")

    monkeypatch.setattr(environment_install, "_run", boom)
    monkeypatch.setattr(environment_install, "_assert_flat_wheel_directory", lambda url: None)
    with pytest.raises(RuntimeError, match="OPERONSI_TORCH_CPU_INDEX"):
        environment_install._install_cpu_torch({"torch_cpu": True}, ["python", "-m", "pip"], Path("python"), lambda m: None)
    assert calls and "--find-links" in calls[0][0]
    assert "https://mirrors.example.com/wheels/cpu" in calls[0][0]


def test_the_unpinned_failure_reraises_the_index_error(monkeypatch) -> None:
    monkeypatch.delenv("OPERONSI_TORCH_CPU_INDEX", raising=False)
    monkeypatch.setattr(environment_install, "_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("official down")))
    monkeypatch.setattr(environment_install, "_pip_env", lambda python: {})
    with pytest.raises(RuntimeError, match="official down"):
        environment_install._install_cpu_torch({"torch_cpu": True}, ["python", "-m", "pip"], Path("python"), lambda m: None)


def test_a_declared_torch_version_is_pinned(monkeypatch) -> None:
    monkeypatch.delenv("OPERONSI_TORCH_CPU_INDEX", raising=False)
    seen = []
    monkeypatch.setattr(environment_install, "_run", lambda cmd, **k: seen.append(cmd))
    monkeypatch.setattr(environment_install, "_pip_env", lambda python: {})
    environment_install._install_cpu_torch(
        {"torch_cpu": True, "torch_version": "2.15.0"}, ["python", "-m", "pip"], Path("python"), lambda m: None)
    assert "torch==2.15.0" in seen[0]

def test_the_pinned_wheel_gets_its_dependencies_from_the_index(monkeypatch) -> None:
    calls = []
    seen_files = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        if '-r' in cmd:
            seen_files.append(Path(cmd[cmd.index('-r') + 1]).read_text(encoding='utf-8'))

    monkeypatch.setenv("OPERONSI_TORCH_CPU_INDEX", "https://mirrors.example.com/wheels")
    monkeypatch.setattr(environment_install, "_run", fake_run)
    monkeypatch.setattr(environment_install, "_pip_env", lambda python: {})
    monkeypatch.setattr(environment_install, "_assert_flat_wheel_directory", lambda url: None)
    monkeypatch.setattr(
        environment_install, "_installed_requires",
        lambda python, distribution: ["filelock", "typing-extensions>=4.10.0"],
    )
    environment_install._install_cpu_torch(
        {"torch_cpu": True, "torch_version": "2.14.0"},
        ["python", "-m", "pip"], "python", lambda m: None)
    assert len(calls) == 2
    assert "--no-deps" in calls[0]
    assert "--find-links" in calls[0]
    assert "https://mirrors.example.com/wheels/cpu" in calls[0]
    assert "-r" in calls[1]
    assert "--no-index" not in calls[1]
    assert seen_files and "filelock" in seen_files[0]
    assert "typing-extensions>=4.10.0" in seen_files[0]



def test_a_pinned_dependency_failure_is_not_reported_as_a_pin_failure(monkeypatch) -> None:
    def fake_run(cmd, **kwargs):
        if "-r" in cmd:
            raise RuntimeError("default index down")

    monkeypatch.setenv("OPERONSI_TORCH_CPU_INDEX", "https://mirrors.example.com/wheels")
    monkeypatch.setattr(environment_install, "_run", fake_run)
    monkeypatch.setattr(environment_install, "_pip_env", lambda python: {})
    monkeypatch.setattr(environment_install, "_installed_requires",
                        lambda python, distribution: ["filelock"])
    monkeypatch.setattr(environment_install, "_assert_flat_wheel_directory", lambda url: None)
    with pytest.raises(RuntimeError, match="dependencies could not be resolved"):
        environment_install._install_cpu_torch(
            {"torch_cpu": True, "torch_version": "2.14.0"},
            ["python", "-m", "pip"], "python", lambda m: None)


def test_installed_requirements_drop_extras_and_the_distribution_itself(monkeypatch) -> None:
    import subprocess, sys
    requirements = environment_install._installed_requires(sys.executable, "pytest")
    assert all("extra" not in line for line in requirements)
    assert all(not line.lower().startswith("pytest") for line in requirements)


def test_a_pep503_page_is_rejected_as_a_pin(monkeypatch) -> None:
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, *_args):
            return b'<html><a href="../torch/">torch</a></html>'
        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr(environment_install.urllib.request, "urlopen", lambda *a, **k: Response())
    with pytest.raises(RuntimeError, match="not a flat wheel directory"):
        environment_install._assert_flat_wheel_directory("https://example.com/whl/cpu")
