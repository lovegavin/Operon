"""FIX-081: one environment is probed with its own interpreter state.

The launcher exports ``PYTHONHOME``/``PYTHONPATH`` for the application runtime.
Those leaked into the probe of a conda environment, so ``import torch`` loaded
the runtime's torch build and every dependency probe failed with
``OSError: [WinError 126]`` while the packages themselves were installed.  A
conda prefix must also never inherit site-packages from the runtime, even if a
stale ``pyvenv.cfg`` claims system site packages.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi import environment_install as install  # noqa: E402


def _conda_prefix(root: Path) -> Path:
    prefix = root / "library" / "environments" / "core"
    (prefix / "python.exe").parent.mkdir(parents=True)
    (prefix / "python.exe").write_bytes(b"")
    (prefix / "conda-meta").mkdir(parents=True)
    (prefix / "Scripts").mkdir()
    (prefix / "Library" / "bin").mkdir(parents=True)
    (prefix / "Lib" / "site-packages").mkdir(parents=True)
    (prefix / "pyvenv.cfg").write_text(
        "home = C:\\runtime\\python\ninclude-system-site-packages = true\n",
        encoding="utf-8")
    return prefix


def test_probe_environment_drops_launcher_python_search_state(tmp_path, monkeypatch):
    prefix = _conda_prefix(tmp_path)
    monkeypatch.setenv("PYTHONHOME", str(tmp_path / "runtime" / "python"))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "runtime" / "python" / "Lib" / "site-packages"))
    monkeypatch.setenv("PYTHONSTARTUP", str(tmp_path / "startup.py"))
    monkeypatch.setenv("PYTHONUSERBASE", str(tmp_path / "userbase"))

    env = install._probe_environment(prefix / "python.exe")

    for name in ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE"):
        assert name not in env
    assert env["PYTHONNOUSERSITE"] == "1"
    parts = env["PATH"].split(os.pathsep)
    assert str(prefix) in parts
    assert str(prefix / "Scripts") in parts
    assert str(prefix / "Library" / "bin") in parts


def test_conda_prefix_never_inherits_runtime_site_packages(tmp_path):
    prefix = _conda_prefix(tmp_path)
    runtime = tmp_path / "runtime" / "python"
    (runtime / "Lib" / "site-packages" / "torch").mkdir(parents=True)
    (runtime / "Lib" / "site-packages" / "torch-2.3.1.dist-info").mkdir()
    # Point the leftover venv marker at the runtime that leaked before the fix.
    (prefix / "pyvenv.cfg").write_text(
        f"home = {runtime}\ninclude-system-site-packages = true\n", encoding="utf-8")

    assert install._inherited_site_packages(str(prefix)) is None
    versions, packages, imports = install.installed_index(str(prefix))
    assert "torch" not in versions
    assert "torch" not in imports


def test_venv_with_system_site_packages_still_resolves_them(tmp_path):
    base = tmp_path / "runtime" / "python"
    inherited = base / "Lib" / "site-packages"
    inherited.mkdir(parents=True)
    (inherited / "wheel").mkdir()
    venv = tmp_path / "venv"
    (venv / "Scripts").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text(
        f"home = {base}\ninclude-system-site-packages = true\n", encoding="utf-8")

    assert install._inherited_site_packages(str(venv)) == inherited
