"""FIX-053: the installed registry, not the shipped seed, drives identity.

A managed code tree ships the authoring seed next to the installed library.
When ``library_identity`` preferred the seed, a copy carrying placeholder
content hashes reported a different ``bundle_sha256`` than the desktop that
installed the very same library, so every handshake failed with
"The server code or operator library differs from the desktop".
"""
from __future__ import annotations

import json
from pathlib import Path

from operonsi.build_identity import library_identity


def _seed(root: Path, descriptors):
    index = root / "library/seed/operonsi/builtin_packages.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(json.dumps({"packages": [{"name": "operonsi-core",
                                               "version": "2.6.4",
                                               "descriptors": descriptors}]}),
                     encoding="utf-8")
    (root / "library/seed/src/task/step/steps").mkdir(parents=True, exist_ok=True)


def _registry(root: Path, descriptors):
    registry = root / "library/registry.json"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps({
        "protocol_version": 1,
        "packages": [{"name": "operonsi-core", "version": "2.6.4"}],
        "descriptors": descriptors,
        "libraries": {"main-v2.6.4": {"name": "main-v2.6.4"}},
        "library_release": {"library_version": "2.6.4"},
    }), encoding="utf-8")


def test_registry_wins_over_placeholder_seed(tmp_path):
    real = [{"kind": "operator", "id": "acf", "code_sha": "2ba29b858123aa50",
             "declaration_sha": "2ba29b858123aa50"}]
    placeholder = [{"kind": "operator", "id": "acf", "code_sha": "9ba609f4",
                    "declaration_sha": "9ba609f4"}]
    _registry(tmp_path, real)
    _seed(tmp_path, placeholder)
    identity = library_identity(tmp_path)
    assert identity["descriptor_count"] == 1
    assert identity["library_version"] == "main-v2.6.4"
    assert identity["bundle_sha256"] != library_identity(tmp_path / "nonexistent")["bundle_sha256"]


def test_two_trees_with_the_same_registry_agree(tmp_path):
    descriptors = [{"kind": "operator", "id": "shapiro", "code_sha": "a1",
                    "declaration_sha": "b2"},
                   {"kind": "reader", "id": "CsvReader", "code_sha": "c3",
                    "declaration_sha": "d4"}]
    first, second = tmp_path / "desktop", tmp_path / "server"
    _registry(first, descriptors)
    _registry(second, descriptors)
    _seed(second, [dict(item, code_sha="9ba609f4", declaration_sha="9ba609f4")
                   for item in descriptors])
    assert library_identity(first) == library_identity(second)


def test_seed_is_used_only_without_a_registry(tmp_path):
    _seed(tmp_path, [{"kind": "operator", "id": "acf", "code_sha": "2ba29b858123aa50",
                      "declaration_sha": "2ba29b858123aa50"}])
    identity = library_identity(tmp_path)
    assert identity["descriptor_count"] == 1
    assert identity["bundle_sha256"]


def test_empty_registry_falls_back_to_seed(tmp_path):
    _seed(tmp_path, [{"kind": "operator", "id": "acf", "code_sha": "2ba29b858123aa50",
                      "declaration_sha": "2ba29b858123aa50"}])
    (tmp_path / "library/registry.json").write_text(json.dumps({"packages": [],
                                                                "descriptors": []}),
                                                    encoding="utf-8")
    assert library_identity(tmp_path)["descriptor_count"] == 1
