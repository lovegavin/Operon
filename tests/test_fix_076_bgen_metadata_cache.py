"""FIX-076: the BGEN reader must not write its metadata cache beside the input."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from src.reader.readers.bgen_reader import BgenReader  # noqa: E402


class _FakeHandle:
    def __init__(self, variants: int = 2, samples: int = 3):
        self.ids = [f"v{i}" for i in range(variants)]
        self.samples = [f"s{i}" for i in range(samples)]
        self._variants = variants
        self._samples = samples

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        probs = np.zeros((self._samples, self._variants, 3), dtype=np.float32)
        probs[:, :, 1] = 0.5
        probs[:, :, 2] = 0.25
        return probs


def test_metadata_is_built_in_scratch_not_beside_input(tmp_path, monkeypatch):
    bgen_dir = tmp_path / "input"
    bgen_dir.mkdir()
    bgen_path = bgen_dir / "toy.bgen"
    bgen_path.write_bytes(b"bgen-bytes")

    seen = {}

    def fake_open(path, samples_filepath=None, metadata_filepath=None, verbose=True):
        seen["path"] = path
        seen["metadata"] = metadata_filepath
        return _FakeHandle()

    module = types.ModuleType("bgen_reader")
    module.open_bgen = fake_open
    monkeypatch.setitem(sys.modules, "bgen_reader", module)

    reader = BgenReader()
    form = reader.read(bgen_path, ["variant", "sample"], {"variant": "builtin", "sample": "builtin"})

    metadata = Path(seen["metadata"])
    assert metadata.name == "toy.metadata2.mmm"
    assert metadata.parent != bgen_dir
    assert str(metadata.parent).startswith(str(Path(seen["metadata"]).anchor))
    assert not metadata.exists()  # the scratch directory is removed afterwards
    assert sorted(p.name for p in bgen_dir.iterdir()) == ["toy.bgen"]
    assert form.data.shape == (2, 3)
