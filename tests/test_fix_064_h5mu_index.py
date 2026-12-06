"""FIX-064: H5muReader must decode MuData >= 0.4 nullable-string indexes."""
from pathlib import Path

import h5py
import numpy as np

from src.reader.readers.h5mu_reader import H5muReader


def _build(path: Path) -> None:
    with h5py.File(path, "w") as handle:
        mod = handle.create_group("mod/rna")
        mod.create_dataset("X", data=np.arange(6, dtype=np.float64).reshape(2, 3))
        obs = mod.create_group("obs")
        index = obs.create_group("_index")
        index.create_dataset("codes", data=np.asarray([0, 1], dtype=np.int32))
        index.create_dataset("categories", data=np.asarray([b"cellA", b"cellB"]))
        index.create_dataset("mask", data=np.asarray([False, False]))
        var = mod.create_group("var")
        var.create_dataset("_index", data=np.asarray([b"g1", b"g2", b"g3"]))


def test_nullable_index_group_is_decoded(tmp_path: Path):
    path = tmp_path / "sample.h5mu"
    _build(path)
    form = H5muReader().read(path, ["sample", "feature"], {"sample": "builtin", "feature": "builtin"})
    data = np.asarray(form.data)
    assert data.shape == (2, 3)
    assert list(form.labels["sample"]) == ["cellA", "cellB"]
    assert list(form.labels["feature"]) == ["g1", "g2", "g3"]


def test_masked_entries_fall_back_to_positional_names(tmp_path: Path):
    path = tmp_path / "sample.h5mu"
    with h5py.File(path, "w") as handle:
        mod = handle.create_group("mod/rna")
        mod.create_dataset("X", data=np.zeros((2, 2)))
        index = mod.create_group("obs").create_group("_index")
        index.create_dataset("codes", data=np.asarray([0, 0], dtype=np.int32))
        index.create_dataset("categories", data=np.asarray([b"only"]))
        index.create_dataset("mask", data=np.asarray([False, True]))
        mod.create_group("var").create_dataset("_index", data=np.asarray([b"a", b"b"]))
    form = H5muReader().read(path, ["sample", "feature"], {"sample": "builtin", "feature": "builtin"})
    assert list(form.labels["sample"]) == ["only", "obs_1"]


def test_index_column_named_by_axis_attribute(tmp_path: Path):
    """FIX-066: the axis attribute names the index column (mudata 0.4.1)."""
    path = tmp_path / "named.h5mu"
    with h5py.File(path, "w") as handle:
        mod = handle.create_group("mod/mod2")
        mod.create_dataset("X", data=np.arange(6, dtype=np.float64).reshape(2, 3))
        obs = mod.create_group("obs")
        obs.attrs["_index"] = "fizz"
        fizz = obs.create_group("fizz")
        fizz.create_dataset("values", data=np.asarray([b"cell-1", b"cell-2"]))
        fizz.create_dataset("mask", data=np.asarray([False, False]))
        var = mod.create_group("var")
        var.attrs["_index"] = "buzz"
        buzz = var.create_group("buzz")
        buzz.create_dataset("values", data=np.asarray([b"mod2_var_0", b"mod2_var_1", b"mod2_var_2"]))
        buzz.create_dataset("mask", data=np.asarray([False, False, False]))
    form = H5muReader().read(path, ["sample", "feature"], {"sample": "builtin", "feature": "builtin"})
    assert list(form.labels["sample"]) == ["cell-1", "cell-2"]
    assert list(form.labels["feature"]) == ["mod2_var_0", "mod2_var_1", "mod2_var_2"]
