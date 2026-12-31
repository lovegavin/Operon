"""The wheel cache and the pip scratch must follow the environment volume.

A 2.4 GB CUDA wheel plus its extracted copy used to land in the user profile
and in the system temp directory; on a machine with a small system drive that
ended in ``[Errno 28] No space left on device`` while the install volume still
had hundreds of gigabytes free.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from operonsi.environment_install import _ensure_free_space, _pip_progress_environment


def _library(tmp_path: Path) -> tuple[Path, Path]:
    library = tmp_path / "library"
    staging = library / "environments" / "demo"
    # The interpreter path is what identifies the volume.
    if os.name == "nt":
        staging.mkdir(parents=True)
        (staging / "python.exe").write_bytes(b"")
    else:
        (staging / "bin").mkdir(parents=True)
        (staging / "bin" / "python").write_bytes(b"")
    return library, staging


def test_the_wheel_cache_lives_on_the_install_volume(tmp_path):
    library, staging = _library(tmp_path)
    python = staging / ("python.exe" if os.name == "nt" else "bin/python")

    prepared, watched, scratch = _pip_progress_environment(
        [str(python), "-X", "utf8", "-m", "pip", "install", "torch"], {})

    assert prepared["PIP_CACHE_DIR"] == str(library / ".pip-cache")
    assert prepared["TEMP"].startswith(str(staging))
    assert scratch is not None and scratch.parent == staging
    assert scratch in watched


def test_the_preflight_refuses_a_volume_that_is_too_small(tmp_path):
    with pytest.raises(EnvironmentError) as caught:
        _ensure_free_space(tmp_path, 10 ** 16, label="environment 'demo'")
    assert "Free disk space" in str(caught.value)


def test_the_preflight_allows_a_small_requirement(tmp_path):
    _ensure_free_space(tmp_path, 1024, label="environment 'demo'")
