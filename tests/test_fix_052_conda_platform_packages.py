"""FIX-052: linux-only conda packages must not fail a Windows environment."""
import json

from operonsi import environment_install as ei

SOLVE_ERROR = """  Pinned packages:
  - python=3.11
  error    libmamba Could not solve for environment specs
  The following package could not be installed
  \u2514\u2500 fpocket >=3.1 * does not exist (perhaps a typo or a missing channel).
  critical libmamba Could not solve for environment specs"""


def test_declared_linux_only_package_is_identified():
    found = ei._unavailable_conda(SOLVE_ERROR, ["swig>=4.1", "fpocket>=3.1"])
    assert found == ["fpocket>=3.1"]


def test_localized_solver_error_is_understood():
    localized = ("当前系统找不到这些 conda 包：fpocket。它们通常只有 Linux/macOS 的 bioconda 构建，"
                 "Windows 没有对应包。")
    assert ei._unavailable_conda(localized, ["swig>=4.1", "fpocket>=3.1"]) == ["fpocket>=3.1"]


def test_a_real_solver_failure_is_not_swallowed():
    assert ei._unavailable_conda("critical libmamba Could not solve", ["fpocket>=3.1"]) == []


def test_install_retries_without_the_platform_only_package(tmp_path, monkeypatch):
    calls = []

    def fake_run(argv, **_kwargs):
        calls.append(list(argv))
        if any("fpocket" in str(item) for item in argv):
            raise RuntimeError(SOLVE_ERROR)
        return ""

    monkeypatch.setattr(ei, "_run", fake_run)
    monkeypatch.setattr(ei, "_mamba_env", lambda _root: {})
    monkeypatch.setattr(ei, "_mamba_cache", lambda _root: tmp_path)
    monkeypatch.setattr(ei, "_conda_flags", lambda _entry: [])
    monkeypatch.setattr(ei, "_emit", lambda _log, _message: None)
    monkeypatch.setattr(ei, "base", lambda _root: tmp_path)

    staging = tmp_path / "env"
    staging.mkdir()
    skipped = ei._install_conda_packages(
        {"conda_packages": ["swig>=4.1", "fpocket>=3.1"]},
        staging, None, None, None, None, "mamba")

    assert skipped == ["fpocket>=3.1"]
    assert len(calls) == 2
    assert "swig>=4.1" in calls[1]
    assert all("fpocket" not in str(item) for item in calls[1])
    assert json.loads((staging / ".operonsi-conda-skipped.json").read_text()) == ["fpocket>=3.1"]


def test_skipped_conda_package_is_optional_not_missing(tmp_path):
    """A package skipped for this platform must not keep the env incomplete."""
    import operonsi.environment_install as ei

    env = tmp_path / "env"
    env.mkdir()
    (env / ".operonsi-conda-skipped.json").write_text(json.dumps(["fpocket>=3.1"]), encoding="utf-8")
    entry = {"requirements": [], "conda_packages": ["fpocket>=3.1"],
             "imports": [], "binaries": [], "best_effort": []}

    installed, total, rows = ei.dependency_status(entry, str(env))

    assert total == 1 and installed == 0
    assert rows[0]["installed"] is False
    assert rows[0]["optional"] is True
    assert rows[0]["skipped"] == "no build for this platform"
