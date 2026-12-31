"""Guard the platform gating of operator environments.

Several bioconda/CUDA packages only exist for linux-64.  An environment that
lists one of them without restricting ``platforms`` can never be prepared on
Windows, and the failure only shows up after a multi-gigabyte download, so the
manifest is checked here instead.
"""

from __future__ import annotations

import json
from pathlib import Path

SPEC = Path(__file__).resolve().parents[1] / "library" / "seed" / "operonsi" / "environments.json"

LINUX_ONLY = {
    "cuda-cudart",
    "cuda-cupti",
    "cudnn",
    "libcusolver",
    "libcusparse",
    "libcufft",
    "hmmer",
    "kalign2",
    "hhsuite",
    "mmseqs2",
    "infernal",
    "vina",
}

KNOWN_PLATFORMS = {"linux", "darwin", "windows"}


def _entries():
    return json.loads(SPEC.read_text(encoding="utf-8"))["environments"]


def _package_names(entry):
    names = set()
    for pin in entry.get("conda_packages") or ():
        name = str(pin).strip()
        for separator in ("=", ">", "<", " "):
            if separator in name:
                name = name.split(separator, 1)[0]
        if name:
            names.add(name)
    return names


def test_every_platform_value_is_known():
    for name, entry in _entries().items():
        for platform in entry.get("platforms") or ():
            assert str(platform) in KNOWN_PLATFORMS, f"{name}: unknown platform {platform!r}"


def test_linux_only_packages_never_claim_windows_support():
    offenders = []
    for name, entry in _entries().items():
        linux_only = _package_names(entry) & LINUX_ONLY
        if not linux_only:
            continue
        platforms = {str(item) for item in entry.get("platforms") or ()}
        if "windows" in platforms or not platforms:
            offenders.append((name, sorted(linux_only)))
    assert not offenders, f"environments list linux-only conda packages but allow Windows: {offenders}"


def test_alphafold2_and_colabfold_are_linux_only():
    entries = _entries()
    for name in ("alphafold2", "colabfold"):
        assert entries[name].get("platforms") == ["linux"], name


def test_colabfold_declares_cuda_cufft_runtime():
    """JAX's CUDA backend loads cuFFT at startup; keep the runtime in the environment."""
    packages = _entries()["colabfold"].get("conda_packages") or ()
    assert "libcufft=11.0.8.103" in packages
