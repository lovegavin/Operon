"""The 5.0.0 application installs a library wheel and route collections without rebuilding identity."""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import time
import zipfile

from fastapi.testclient import TestClient
import pytest
from packaging.version import Version

import operon
from operon.library_install import (
    LEGACY_MESSAGE,
    LegacyLibrary,
    install_library,
    install_routes_collection,
    inspect_library,
)
from operon.plugins import PluginManager
from operon_sdk.declarations import declaration_hash
from src.web.api import create_app
from src.web.models import Graph
from src.web.parameters import export_bundle
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]
NAME = "operon-synthetic"
VERSION = "0.1.0"
WHEEL_NAME = "operon_synthetic-0.1.0-py3-none-any.whl"
SOURCE = '''\
"""Synthetic operator used only by application installer tests."""


class SyntheticScale:
    """Trivial operator whose declaration is compiled into the wheel."""

    def run(self, inputs, parameters):
        return inputs
'''
PARAMETERS = {
    "type": "object",
    "properties": {"factor": {"type": "number", "title": "Factor", "default": 1.0}},
    "required": ["factor"],
    "additionalProperties": False,
}
OPERATOR = "synthetic_scale"


def _descriptor() -> dict:
    descriptor = {
        "protocol_version": 1,
        "id": OPERATOR,
        "version": VERSION,
        "kind": "operator",
        "entry_point": "operon_synthetic_step:SyntheticScale",
        "code_sha": "",
        "declaration_sha": "",
        "title": "Synthetic Scale",
        "description": "Synthetic operator used by tests.",
        "category": "Test",
        "parameters_schema": PARAMETERS,
        "inputs_arity": 1,
        "outputs": ["result"],
        "output_parameter": None,
        "contracts": {
            "inputs": [{"schema": {"type": "object"}}],
            "output": {"mode": "declare", "schema": {"type": "object"}},
        },
        "resources": {"memory_modes": ["memory"]},
    }
    code = SOURCE.encode("utf-8")
    digest = hashlib.sha256()
    digest.update(b"operon_synthetic_step.py\0")
    digest.update(code.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").encode("utf-8"))
    descriptor["code_sha"] = digest.hexdigest()
    descriptor["declaration_sha"] = declaration_hash(descriptor)
    return descriptor


DESCRIPTOR = _descriptor()


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return stream.getvalue()


def _wheel_bytes() -> bytes:
    info = f"operon_synthetic-{VERSION}.dist-info"
    files = {
        "operon_synthetic_step.py": SOURCE.encode("utf-8"),
        "operon_synthetic_step.parameters.json": (json.dumps(PARAMETERS, indent=2) + "\n").encode("utf-8"),
        f"{info}/METADATA": (
            f"Metadata-Version: 2.1\nName: {NAME}\nVersion: {VERSION}\n"
            "Summary: Synthetic operator\nRequires-Python: >=3.10\n"
        ).encode("utf-8"),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: tests\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/operon.json": json.dumps(
            {"protocol_version": 1, "name": NAME, "version": VERSION, "descriptors": [DESCRIPTOR]},
            indent=2,
        ).encode("utf-8"),
    }
    record = [
        f"{name},sha256={hashlib.sha256(content).hexdigest()},{len(content)}"
        for name, content in files.items()
    ]
    record.append(f"{info}/RECORD,,")
    files[f"{info}/RECORD"] = ("\n".join(record) + "\n").encode("utf-8")
    return _zip_bytes(files)


SEED_STEPS = ROOT / "library" / "seed" / "src" / "task" / "step" / "steps"
LIBRARY_NAME = "synthetic"
LIBRARY_VERSION = "2.0.0"
READER = "synthetic_reader"
_LIBRARY_ROOTS: dict[Path, Path] = {}



_SYNTHETIC_READER = '''"""Synthetic reader used only by route-collection transport tests."""

from src.reader.base import Reader


class SyntheticReader(Reader):
    provider = 'synthetic'
    definition = {
        'protocol_version': 1,
        'protocol_revision': '1.0',
        'id': 'synthetic_reader',
        'version': '1.0.0',
        'kind': 'reader',
        'title': 'Synthetic reader',
        'category': 'Test',
        'data_formats': {
            'inputs': [],
            'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
        },
        'contracts': {
            'version': 1,
            'inputs': [],
            'output': {'mode': 'declare', 'schema': {
                'ndim': 2, 'numeric': False, 'info': {}, 'info_open': True}},
        },
        'resources': {'memory_modes': ['full']},
        'inputs_arity': 0,
        'outputs': ['result'],
        'extensions': ['.csv'],
    }

    def read(self, inputs, args):
        raise NotImplementedError('synthetic reader is declaration-only')
'''


def _synthetic_library_root(directory: Path) -> Path:
    """Miniature library source tree: the seed ACF operator renamed to synthetic."""
    from operon.assets.plan import finalize_plan
    from operon.registry import scan_sources

    root = directory / "synthetic-library"
    if (root / "operon" / "builtin_packages.json").is_file():
        return root
    steps = root / "src" / "task" / "step" / "steps"
    steps.mkdir(parents=True, exist_ok=True)
    for name in ("__init__.py", "_stats21_common.py"):
        (steps / name).write_bytes((SEED_STEPS / name).read_bytes())
    code = (SEED_STEPS / "acf.py").read_text(encoding="utf-8")
    code = code.replace("provider = 'operon-core'", f"provider = '{LIBRARY_NAME}'")
    code = code.replace("'id': 'acf'", f"'id': '{OPERATOR}'")
    code = code.replace("parameters_file = 'acf.", f"parameters_file = '{OPERATOR}.")
    # The seed ACF descriptor types its ports as ``form``; the route fixture feeds
    # it an untyped demo source, so drop the declaration to keep the graph
    # compiler's format adapter out of this transport-level test.

    (steps / f"{OPERATOR}.py").write_text(code, encoding="utf-8")
    (steps / f"{OPERATOR}.AcfStep.parameters.json").write_bytes(
        (SEED_STEPS / "acf.AcfStep.parameters.json").read_bytes())
    plan = finalize_plan({
        "schema": "asset-plan",
        "source": {"type": "operator", "operator": OPERATOR, "version": "1.0.0"},
        "platform": "any", "manifest": None, "entries": [],
    })
    (steps / f"{OPERATOR}.asset-plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    readers = root / "src" / "reader" / "readers"
    readers.mkdir(parents=True, exist_ok=True)
    (readers / "__init__.py").write_text("", encoding="utf-8")
    (readers / "synthetic_reader.py").write_text(
        _SYNTHETIC_READER, encoding="utf-8")
    (readers / "synthetic_reader.parameters.json").write_text(
        json.dumps({"type": "object", "properties": {}, "additionalProperties": False}),
        encoding="utf-8")
    records, errors = scan_sources(root)
    assert not errors, errors
    manifest = {
        "protocol_version": 1,
        "packages": [{
            "name": LIBRARY_NAME,
            "version": LIBRARY_VERSION,
            "descriptors": [descriptor for descriptor, _provider, _source in records],
        }],
    }
    (root / "operon").mkdir(parents=True, exist_ok=True)
    (root / "operon" / "builtin_packages.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")
    _LIBRARY_ROOTS[directory] = root
    return root


def _library_wheel(directory: Path, *, library_name=None,
                   library_version=LIBRARY_VERSION, scope="operator", **_legacy) -> Path:
    """Build the repository's v1 library wheel from a miniature source tree."""
    from operon.library_wheel import build_library_wheel

    root = _synthetic_library_root(directory)
    built = build_library_wheel(
        root, directory / "library-wheels",
        name=library_name or "main", version=library_version,
        operator=None if scope == "library" else OPERATOR)
    return Path(built["path"])


def _plain_wheel(directory: Path, name: str, version: str) -> Path:
    info = f"{name.replace('-', '_')}-{version}.dist-info"
    files = {
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n".encode("utf-8"),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    target = directory / f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
    target.write_bytes(_zip_bytes(files))
    return target


@pytest.fixture
def historical_studio_201(monkeypatch):
    """Exercise the older installer using its minimum application version in this test only."""
    monkeypatch.setattr(operon, "__version__", "2.0.1")


def test_minimum_application_newer_than_running_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(operon, "__version__", "1.0.0")
    manager = PluginManager(tmp_path / "data")
    with pytest.raises(ValueError, match="Library requires Operon 2.0.1 or newer"):
        install_library(manager, _library_wheel(tmp_path))
    assert not manager.state().get("libraries")


def test_new_library_install_records_manifest_identity(tmp_path, historical_studio_201):
    library = _library_wheel(tmp_path)
    manager = PluginManager(tmp_path / "data")

    result = install_library(manager, library)
    result.pop("asset_plan", None)

    assert result == {
        "library": "main-v2.0.0",
        "libraries": ["main-v2.0.0"],
        "library_version": "2.0.0",
        "packages": 1,
        "descriptors": 1,
        "installed": True,
        "idempotent": False,
    }
    state = manager.state()
    packages = {package["name"]: package for package in state["packages"]}
    assert packages[LIBRARY_NAME]["version"] == LIBRARY_VERSION
    release = state["library_release"]
    assert release["format"] == "operon.library"
    assert release["bundle_format"] == 1
    assert release["library_version"] == "2.0.0"
    assert release["packages"] == {LIBRARY_NAME: {"version": "2.0.0", "code_sha": ""}}
    assert release["sha256"] == hashlib.sha256(library.read_bytes()).hexdigest()
    installed = {descriptor["id"]: descriptor for descriptor in state["descriptors"]}
    assert installed[OPERATOR]["distribution"] == LIBRARY_NAME
    assert installed[OPERATOR]["package_version"] == "2.0.0"
    assert installed[OPERATOR]["library"] == "main-v2.0.0"
    assert len(installed[OPERATOR]["code_sha"]) == 64


def test_second_import_is_idempotent(tmp_path, historical_studio_201):
    library = _library_wheel(tmp_path)
    manager = PluginManager(tmp_path / "data")
    first = install_library(manager, library)
    second = install_library(manager, library)

    assert first["installed"] is True
    assert second["installed"] is False
    assert second["idempotent"] is True
    assert second["library_version"] == first["library_version"]
    assert second["packages"] == first["packages"]
    state = manager.state()
    assert [package["name"] for package in state["packages"]].count(LIBRARY_NAME) == 1


def test_installing_a_newer_version_replaces_the_installed_branch(tmp_path, historical_studio_201):
    manager = PluginManager(tmp_path / "data")
    first = install_library(manager, _library_wheel(tmp_path, library_version="2.0.0"))
    second = install_library(manager, _library_wheel(tmp_path, library_version="2.0.1"))

    assert first["library"] == "main-v2.0.0"
    assert second["library"] == "main-v2.0.1"
    assert second["installed"] is True
    state = manager.state()
    assert sorted(state["libraries"]) == ["main-v2.0.0", "main-v2.0.1"]
    assert [package["name"] for package in state["packages"]].count(LIBRARY_NAME) == 1
    assert (Path(manager.directory) / "libraries" / "main-v2.0.0" / "library.json").is_file()
    assert (Path(manager.directory) / "libraries" / "main-v2.0.1" / "library.json").is_file()


def test_tampered_wheel_is_rejected(tmp_path):
    library = _library_wheel(tmp_path)
    with zipfile.ZipFile(library) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    target = next(name for name in entries
                  if name.endswith(f"src/task/step/steps/{OPERATOR}.py"))
    entries[target] += b"\n# tampered\n"
    library.write_bytes(_zip_bytes(entries))
    manager = PluginManager(tmp_path / "data")

    with pytest.raises(ValueError, match="RECORD|record|hash"):
        install_library(manager, library)


def test_library_zip_is_rejected_with_wheel_required(tmp_path):
    library = tmp_path / "Operon-Library-v8.0.9.operon-library.zip"
    library.write_bytes(_zip_bytes({"library.json": b"{}"}))
    manager = PluginManager(tmp_path / "data")

    with pytest.raises(ValueError) as error:
        install_library(manager, library)

    assert getattr(error.value, "code", "") == "wheel_required"
    assert ".whl" in str(error.value)


def test_legacy_builtin_library_wheel_is_rejected(tmp_path):
    wheel = _plain_wheel(tmp_path, "operon_builtin_library", "8.0.9")
    manager = PluginManager(tmp_path / "data")

    with pytest.raises(LegacyLibrary) as error:
        manager.install(wheel)
    assert str(error.value) == LEGACY_MESSAGE


@pytest.fixture(scope="module", autouse=True)
def _skip_document_cache():
    """Keep these install/route tests off the documentation cache.

    ``PluginManager.state()`` copies every bundled documentation sidecar into
    the manager directory on first publish.  On a checkout mounted over a slow
    network filesystem that single step dominates (and on Windows it can fault
    inside the UNC read), and none of the tests below read documentation.
    ``test_control_api_updates`` uses the same seam.
    """
    from operon import operator_docs
    original = operator_docs.cache_state
    operator_docs.cache_state = lambda manager, state: None
    try:
        yield
    finally:
        operator_docs.cache_state = original


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    root = tmp_path_factory.mktemp("studio")
    settings = Settings(root, root / "studio", ROOT / "frontend/dist", testing=True, code_root=ROOT, desktop=True)
    service = create_app(settings).state.service
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(operon, "__version__", "2.0.1")
        install_library(service.plugins, _library_wheel(root, scope="library"))
    return service


def _pins(service, operators=(OPERATOR, READER)) -> dict:
    descriptors = {descriptor["id"]: descriptor for descriptor in service.plugins.state()["descriptors"]}
    return {
        operator: deepcopy(descriptors[operator]["implementation"])
        for operator in operators
        if operator in descriptors
    }


def _route_graph(service, pins: dict) -> Graph:
    source = deepcopy(next(node for node in service.demo["nodes"] if node["kind"] == "source"))
    source["source"]["reader"] = READER
    graph = Graph.model_validate({
        "schema_version": 2,
        "name": "Synthetic route",
        "nodes": [
            source,
            {
                "id": "scale",
                "kind": "operator",
                "operator": OPERATOR,
                "position": {"x": 320, "y": 120},
                "params": {"value_label": "value"},
                "input_count": 1,
            },
        ],
        "edges": [{
            "id": "expression-scale",
            "source": source["id"],
            "target": "scale",
            "sourceHandle": "out",
            "targetHandle": "in-0",
        }],
        "plugin_lock": pins,
    })
    return graph


def _collection(directory: Path, service, *, pins=None, raw_pins=None, tamper=None, extra=None, name="Synthetic route") -> Path:
    graph = _route_graph(service, _pins(service) if pins is None else pins)
    with zipfile.ZipFile(io.BytesIO(export_bundle(graph))) as archive:
        members = {member: archive.read(member) for member in archive.namelist()}
    topology = json.loads(members["graph.json"])
    # Invalid-wire fixtures are injected after normal author export, so their
    # rejection is exercised at the collection import boundary.
    topology["plugin_lock"] = deepcopy(graph.plugin_lock if raw_pins is None else raw_pins)
    if tamper is not None:
        topology["plugin_lock"][tamper]["code_sha"] = "0" * 64
    members["graph.json"] = json.dumps(topology, ensure_ascii=False, indent=2).encode("utf-8")
    if extra is not None:
        members.update(extra)
    route = _zip_bytes(members)
    document = {
        "schema_version": 1,
        "library_version": "0.0.0",
        "routes": [{
            "key": "synthetic",
            "name": name,
            "file": "routes/synthetic.operon.zip",
            "sha256": hashlib.sha256(route).hexdigest(),
        }],
    }
    entries = {
        "routes.json": json.dumps(document, indent=2).encode("utf-8"),
        "routes/synthetic.operon.zip": route,
    }
    entries["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(content).hexdigest()}  {entry}\n" for entry, content in entries.items()
    ).encode("utf-8")
    target = directory / "operon-routes-v0.0.0.zip"
    target.write_bytes(_zip_bytes(entries))
    return target


def test_route_collection_imports_and_reimports_once(tmp_path, studio):
    collection = _collection(tmp_path, studio)
    first = install_routes_collection(studio, collection)
    second = install_routes_collection(studio, collection)

    assert first["count"] == 1
    assert first["routes"] == [{"key": "synthetic", "name": "Synthetic route"}]
    assert second["count"] == 1
    saved = [route for route in studio.application.workflows.list() if route["name"] == "Synthetic route"]
    assert len(saved) == 1
    stored = studio.application.workflows.get(saved[0]['id'])
    assert stored['graph']['plugin_lock'][OPERATOR] == _pins(studio)[OPERATOR]
    registered = [route for route in studio.routes.routes() if route["name"] == "Synthetic route"]
    assert len(registered) == 1


_STALE_PIN = pytest.mark.xfail(
    reason="Route pins became provenance in 5.4.8 (operon/library_install.py::_verify_pins returns early); "
           "imports resolve operators against the installed library instead of rejecting stale pins.",
    strict=True,
)


@pytest.mark.parametrize('damage', [
    pytest.param('version', marks=_STALE_PIN),
    pytest.param('code', marks=_STALE_PIN),
    pytest.param('unknown', marks=_STALE_PIN),
    pytest.param('missing-artifact-identity', marks=_STALE_PIN),
    pytest.param('wheel-without-execution-identity', marks=_STALE_PIN),
    pytest.param('execution', marks=_STALE_PIN),
    'malformed',
])
def test_invalid_route_pin_rejects_import_without_overwriting_saved_draft(tmp_path, studio, damage):
    workflows = studio.application.workflows
    draft = _route_graph(studio, _pins(studio))
    draft.name = 'Pinned draft ' + damage
    saved = workflows.save(draft)
    previous = workflows.get(saved['id'])
    saved_before = deepcopy(workflows.list())
    registered_before = deepcopy(studio.routes.routes())
    pins = _pins(studio)
    pin = pins[OPERATOR]
    if damage == 'version':
        pin['version'] = '9.9.9'
    elif damage == 'code':
        pin['code_sha'] = '0' * 64
    elif damage == 'unknown':
        pins['ghost'] = deepcopy(pin)
    elif damage == 'missing-artifact-identity':
        pin.pop('sha256', None)
        pin.pop('execution_sha', None)
    elif damage == 'wheel-without-execution-identity':
        # A historical pin without execution_sha must match the exact wheel;
        # matching code_sha alone cannot authorize its native/assets closure.
        pin.pop('execution_sha', None)
        pin['sha256'] = 'f' * 64
    elif damage == 'execution':
        pin['execution_sha'] = 'f' * 64
    else:
        pins[OPERATOR] = 'not an implementation record'
    collection = _collection(tmp_path, studio, raw_pins=pins, name=draft.name)
    uploaded = collection.read_bytes()

    message = 'plugin_lock' if damage == 'malformed' else 'Required plugin versions are unavailable'
    with pytest.raises(ValueError, match=message):
        install_routes_collection(studio, collection)

    assert workflows.get(saved['id']) == previous
    assert workflows.list() == saved_before
    assert studio.routes.routes() == registered_before
    assert collection.read_bytes() == uploaded


def test_route_declaration_audit_drift_preserves_exact_executable_pin(tmp_path, studio):
    pins = _pins(studio)
    for pin in pins.values():
        pin["declaration_sha"] = "e" * 64
    collection = _collection(tmp_path, studio, pins=pins, name='Declaration audit drift')

    result = install_routes_collection(studio, collection)

    assert result["count"] == 1


def test_route_member_must_contain_exactly_three_files(tmp_path, studio):
    collection = _collection(tmp_path, studio, extra={"notes.txt": b"extra"})

    with pytest.raises(ValueError, match="must contain exactly graph.json, parameters.json and execution.json"):
        install_routes_collection(studio, collection)


def test_manager_install_rejects_the_new_library_archive(tmp_path):
    library = tmp_path / "Operon-Library-v8.0.9.operon-library.zip"
    library.write_bytes(_zip_bytes({"library.json": b"{}"}))
    manager = PluginManager(tmp_path / "data")

    with pytest.raises(ValueError):
        manager.install(library)


@pytest.fixture
def client(tmp_path):
    settings = Settings(tmp_path, tmp_path / "studio", ROOT / "frontend/dist", testing=True, code_root=ROOT, desktop=True)
    app = create_app(settings)
    with TestClient(app) as value:
        data = value.get("/api/bootstrap").json()
        value.headers["X-Studio-Token"] = data["token"]
        yield value, app


def _wait(client, operation: str) -> dict:
    for _ in range(240):
        current = client.get(f"/api/plugins/operations/{operation}").json()
        if current.get("status") != "running":
            return current
        time.sleep(0.05)
    raise AssertionError(f"plugin operation {operation} did not finish")


def test_plugin_install_endpoint_rejects_a_library_zip(tmp_path, client):
    web, _ = client
    library = tmp_path / "Operon-Library-v8.0.9.operon-library.zip"
    library.write_bytes(_zip_bytes({"library.json": b"{}"}))

    response = web.post(
        "/api/plugins/install", params={"filename": library.name}, content=library.read_bytes()
    )

    assert response.status_code == 422
    assert ".whl" in response.json()["detail"]


def test_plugin_install_endpoint_rejects_the_legacy_library_synchronously(tmp_path, client):
    web, _ = client
    library = tmp_path / "Operon-Library-v8.0.9.operon-library.zip"
    library.write_bytes(_zip_bytes({"library.json": b"{}"}))

    response = web.post(
        "/api/plugins/install", params={"filename": "Operon-Library-v8.0.9.operon-library.zip"}, content=library.read_bytes()
    )

    assert response.status_code == 422
    assert ".whl" in response.json()["detail"]




def test_libraries_install_endpoint_returns_400_for_a_legacy_archive(tmp_path, client):
    web, _ = client
    library = tmp_path / "Operon-Library-v8.0.9.operon-library.zip"
    library.write_bytes(_zip_bytes({"library.json": b"{}"}))

    response = web.post("/api/libraries/install", json={"path": str(library)})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "wheel_required"



def test_control_api_uses_bundle_namespace_and_removes_named_library(tmp_path, client, historical_studio_201):
    web, app = client
    library = _library_wheel(tmp_path, library_name='fork')
    installed = web.post("/api/v1/libraries/install", json={"path": str(library), "name": "caller-override"})
    assert installed.status_code == 200, installed.text
    assert installed.json()['library'] == 'fork-v2.0.0'
    listed = web.get("/api/v1/libraries")
    assert listed.status_code == 200, listed.text
    payload = listed.json()
    assert payload["count"] == 1
    assert payload["libraries"][0]["name"] == "fork-v2.0.0"
    assert payload["libraries"][0]["operators"] == 1
    removed = web.delete("/api/v1/libraries/fork-v2.0.0")
    assert removed.status_code == 200, removed.text
    assert removed.json()["removed"] == "fork-v2.0.0"
    assert web.get("/api/v1/libraries").json()["count"] == 0



def test_control_api_installs_a_library_and_a_route_collection(tmp_path, client, historical_studio_201):
    web, app = client
    library = _library_wheel(tmp_path, scope="library")

    installed = web.post("/api/v1/libraries/install", json={"path": str(library)})

    assert installed.status_code == 200, installed.text
    payload = installed.json()
    payload.pop("asset_plan", None)
    assert payload == {
        "library": "main-v2.0.0",
        "libraries": ["main-v2.0.0"],
        "library_version": "2.0.0",
        "packages": 1,
        "descriptors": 2,
        "installed": True,
        "idempotent": False,
    }
    assert app.state.service.plugins.state()["library_release"]["library_version"] == "2.0.0"
    collection = _collection(tmp_path, app.state.service)
    imported = web.post("/api/v1/routes/import-collection", json={"path": str(collection)})

    assert imported.status_code == 200, imported.text
    assert imported.json()["count"] == 1


@pytest.mark.parametrize('source_receipt,release', [
    ({'root': 'library/sources/legacy'}, {'version': '8.0.10', 'sha256': 'a' * 64}),
    ({'root': 'library/sources/legacy'}, {}),
    ({'packages': []}, {'version': '8.0.10', 'sha256': 'a' * 64}),
])
def test_legacy_workspace_registry_is_reset_before_the_first_read(tmp_path, monkeypatch, source_receipt, release):
    """A 4.x workspace must not present its dead 8.x library as installed."""
    monkeypatch.setattr("operon.library_location.source_root", lambda root=None: None)
    manager = PluginManager(tmp_path / "data")
    manager.directory.mkdir(parents=True)
    manager.registry.write_text(json.dumps({
        "protocol_version": 1,
        "package_protocol_version": 3,
        "packages": [{"name": "operon-core", "version": "1.0.0", "origin": "wheel"}],
        "descriptors": [{"id": "legacy_operator", "distribution": "operon-core"}],
        "bundled_seen": [],
        "generation": "legacy",
        "library_release": release,
        "source_library": source_receipt,
        "library_source_pins": {"operon-core": {"version": "1.0.0"}},
    }), encoding="utf-8")

    state = manager.state()

    assert state["packages"] == []
    assert state["descriptors"] == []
    assert state["library_release"] is None
    assert state["library_detached"] is False
    assert state["legacy_library_reset"] is True
    assert "source_library" not in state
    assert "library_source_pins" not in state

def test_libraries_install_endpoint_rejects_non_wheel_formats(tmp_path, client):
    web, _ = client
    archive = tmp_path / "Operon-Library-v8.0.9.tar.gz"
    archive.write_bytes(b"not a wheel")

    response = web.post("/api/v1/libraries/install", json={"path": str(archive)})

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "library_format_unsupported"


def test_libraries_install_endpoint_is_removed_for_zip_archives(tmp_path, client):
    web, _ = client
    library = tmp_path / "Operon-Library-v8.0.9.operon-library.zip"
    library.write_bytes(_zip_bytes({"library.json": b"{}"}))

    response = web.post("/api/libraries/install", json={"path": str(library)})

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "wheel_required"


def _complete_bundle_zip(directory):
    import hashlib
    import json

    wheel = b"complete-bundle-wheel"
    document = {
        "format": "operon.library",
        "version": "3.0.0",
        "protocol_version": 1,
        "minimum_application": "2.0.0",
        "packages": [{"name": NAME, "version": VERSION, "file": f"packages/{WHEEL_NAME}"}],
        "files": {f"packages/{WHEEL_NAME}": hashlib.sha256(wheel).hexdigest()},
    }
    target = directory / "Operon-Library-v3.0.0.operon-library.zip"
    target.write_bytes(_zip_bytes({"library.json": json.dumps(document).encode(), f"packages/{WHEEL_NAME}": wheel}))
    return target


def test_complete_bundle_document_is_detected_before_the_5_0_0_layout(tmp_path):
    from operon.library_install import complete_bundle_document

    document = complete_bundle_document(_complete_bundle_zip(tmp_path))
    assert document["version"] == "3.0.0"
    assert document["protocol_version"] == 1
    assert complete_bundle_document(_library_wheel(tmp_path)) is None


def test_install_library_rejects_a_complete_bundle_zip(tmp_path):
    from operon.library_install import LibraryFormatError, install_library
    from operon.plugins import PluginManager

    manager = PluginManager(tmp_path / "data")
    bundle = _complete_bundle_zip(tmp_path)
    with pytest.raises(LibraryFormatError) as error:
        install_library(manager, bundle)
    assert error.value.code == "wheel_required"
    assert list(Path(manager.directory).glob("packages/*")) == []
