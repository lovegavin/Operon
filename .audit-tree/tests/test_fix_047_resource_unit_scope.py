"""FIX-047: a unit download must never widen to the whole resource."""
from types import SimpleNamespace

import pytest

from src.web import resource_api


def resource(**kwargs):
    base = {"downloads": [], "components": (), "files": ()}
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_a_unit_tagged_archive_is_selected_alone():
    unit = {"name": "uniref90", "files": ["uniref90.fasta"]}
    declared = [
        {"path": "uniref90/uniref90.fasta.gz", "url": "https://example.org/u.gz", "unit": "uniref90"},
        {"path": "params/params.npz", "url": "https://example.org/p.npz", "unit": "params"},
    ]
    downloads, allowed = resource_api.unit_downloads(
        "alphafold2", resource(downloads=declared, components=(unit,)), "uniref90")
    assert downloads == [declared[0]]
    assert allowed is None


def test_a_unit_without_any_covering_entry_is_reported():
    unit = {"name": "weight", "files": ["weights/a.pt"]}
    declared = [{"path": "other/b.pt", "url": "https://example.org/b"}]
    with pytest.raises(ValueError) as error:
        resource_api.unit_downloads(
            "proteinmpnn", resource(downloads=declared, components=(unit,)), "weight")
    assert "no download entry covering" in str(error.value)


def test_a_unit_url_with_a_declared_size_is_used():
    unit = {"name": "afdb", "url": "https://example.org/afdb", "bytes": 1024, "files": []}
    downloads, allowed = resource_api.unit_downloads(
        "alphafold2", resource(components=(unit,)), "afdb")
    assert downloads == [{"path": "afdb", "url": "https://example.org/afdb"}]
    assert allowed is None


def test_size_tolerance_is_relative():
    assert resource_api._size_matches(1020, 1000, 0.02)
    assert not resource_api._size_matches(1030, 1000, 0.02)
    assert resource_api._size_matches(1000, 1000, 0.0)
    assert not resource_api._size_matches(1001, 1000, 0.0)
