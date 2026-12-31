from operonsi.assets.canonical import canonical_bytes
from operonsi.assets.errors import AssetError
import pytest


def test_floats_are_canonical_for_graphs():
    assert canonical_bytes({"lr": 0.5, "n": 1}) == b'{"lr":0.5,"n":1}'
    assert canonical_bytes([1.25, {"x": 0.1}]) == b'[1.25,{"x":0.1}]'


def test_non_finite_float_rejected():
    with pytest.raises(AssetError):
        canonical_bytes({"x": float("inf")})
    with pytest.raises(AssetError):
        canonical_bytes({"x": float("nan")})
