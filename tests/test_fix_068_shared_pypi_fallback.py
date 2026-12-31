"""FIX-068: shared dependency provisioning retries the official PyPI index."""
import importlib
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import operonsi.library_install as library_install


class _Done:
    def __init__(self, returncode=1, stderr="no matching distribution", stdout=""):
        self.returncode = returncode
        self.stderr = stderr
        self.stdout = stdout


def test_retries_official_index_when_mirror_lacks_package(monkeypatch):
    calls = []
    state = {"installed": False}

    def fake_run(command, **kwargs):
        calls.append(list(command))
        if any("pypi.org/simple" in str(part) for part in command):
            state["installed"] = True
            return _Done(returncode=0, stderr="")
        return _Done(returncode=1)

    real_import = importlib.import_module

    def fake_import(name, *args, **kwargs):
        if name == "bed_reader":
            if not state["installed"]:
                raise ImportError("No module named 'bed_reader'")
            return types.ModuleType("bed_reader")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(library_install.subprocess, "run", fake_run)
    monkeypatch.setattr(importlib, "import_module", fake_import)
    monkeypatch.setattr(library_install, "_shared_dependency_specs",
                        lambda descriptors: {"bed_reader": "bed-reader"})
    report = library_install._ensure_shared_dependencies([{"execution": {"mode": "shared"}}])
    assert report["installed"] == ["bed_reader"]
    assert report["failed"] == []
    assert len(calls) == 2
    assert "--index-url" in calls[1]
    assert "https://pypi.org/simple" in calls[1]

def test_per_requirement_attempts_every_source_before_reporting(monkeypatch):
    """A requirement that fails on the mirror must still be tried on PyPI."""
    calls = []
    state = {"installed": False}

    def fake_run(command, **kwargs):
        calls.append(list(command))
        if any("pypi.org/simple" in str(part) for part in command):
            state["installed"] = True
            return _Done(returncode=0, stderr="")
        return _Done(returncode=1)

    real_import = importlib.import_module

    def fake_import(name, *args, **kwargs):
        if name == "bed_reader":
            if not state["installed"]:
                raise ImportError("No module named 'bed_reader'")
            return types.ModuleType("bed_reader")
        if name == "RNA":
            raise ImportError("No module named 'RNA'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(library_install.subprocess, "run", fake_run)
    monkeypatch.setattr(importlib, "import_module", fake_import)
    monkeypatch.setattr(library_install, "_shared_dependency_specs",
                        lambda descriptors: {"bed_reader": "bed-reader", "RNA": "RNA"})
    report = library_install._ensure_shared_dependencies([{"execution": {"mode": "shared"}}])
    assert report["installed"] == ["bed_reader"]
    assert [entry["import"] for entry in report["failed"]] == ["RNA"]
    assert report["failed"][0]["sources"] == ["https://pypi.org/simple"]
    assert any("https://pypi.org/simple" in call for call in calls)
