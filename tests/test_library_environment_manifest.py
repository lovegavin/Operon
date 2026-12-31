import json
import zipfile
from pathlib import Path

from operonsi.environments import manifest_path
from operonsi.library_bundle import build_bundle
from operonsi.plugins import _runtime_class

ROOT = Path(__file__).resolve().parents[1]
LIBRARY_VERSION = json.loads((ROOT / "library/release.json").read_text(encoding="utf-8"))["version"]


def test_bundle_carries_environment_manifest(tmp_path):
    from test_library_install_500 import OPERATOR, READER, _synthetic_library_root

    root = _synthetic_library_root(tmp_path)
    spec = json.loads((ROOT / "library/seed/operonsi/environments.json").read_bytes())
    spec["environments"]["core"].update(operators=[OPERATOR], readers=[READER])
    manifest = json.dumps(spec, indent=2).encode()
    (root / "operonsi/environments.json").write_bytes(manifest)
    release = (ROOT / "library/release.json").read_bytes()
    (root.parent / "release.json").write_bytes(release)
    result = build_bundle(root, tmp_path / "out", LIBRARY_VERSION)
    with zipfile.ZipFile(result["bundle"]) as archive:
        names = set(archive.namelist())
        document = json.loads(archive.read("library.json"))
        environment = archive.read("sources/operonsi/environments.json")
    assert "sources/operonsi/environments.json" in names
    assert environment == manifest
    assert document["minimum_application"] == json.loads(release)["minimum_application"]
    assert "openmm81" in json.loads(environment)["environments"]


def test_environment_manifest_prefers_active_library_source(tmp_path):
    source = tmp_path / "sources"
    (source / "operonsi").mkdir(parents=True)
    manifest = {"version": 1, "environments": {"demo": {"python": "3.11"}}}
    (source / "operonsi/environments.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert manifest_path(source) == source / "operonsi/environments.json"


def test_environment_descriptors_use_environment_proxy():
    descriptor = {
        "id": "demo", "kind": "operator", "version": "1.0.0",
        "inputs_arity": 0, "outputs": ["result"], "output_parameter": "output",
        "contracts": {"inputs": [], "output": {"mode": "declare", "schema": {}}},
        "resources": {"environment": "openmm81"},
    }
    step = _runtime_class(descriptor, {})
    assert step.__name__ == "EnvironmentStep"
    assert step._environment == "openmm81"
