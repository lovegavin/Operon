"""Live reader projection on the portable root per docs/protocol/operator.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest

from operonsi.capsules import interpreter
from operonsi.libraries import LibraryError, read_library_wheel
from operonsi.libraries.manifest import operator_declaration
from operonsi.libraries.package import canonical_json_bytes
from scripts.build_official_library import inspect_wheel
from scripts.build_operator_runtime import runtime_declaration
from test_codex_library_graph_live import _application, _change
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import _login
from test_codex_queue_live import _select
from test_supplied_library_live import _execute


LIBRARY = "operonsi-seed"
READER = "operonsi-seed.read_table"
WHEELS = {
    "2.7.0": "db70b49dabf2a1cbda034f9c4722ca61ea3e491b25b0288b3cc22dd89d914bc3",
    "2.6.0": "0b459457d9068519997a3f55ff67ef53b6a7781beef3957ea8c05e908c3e582a",
    "2.5.0": "5cb061b18a3cb95a1cee9eaeaed124262fe86f5eaa03d5bb2ebaa28e273e93e2",
    "2.0.3": "b761f3ecbfca2d977f09dcd6f586c5fbd60d5a3105d530eeb5864a409abbfbbf",
    "2.1.0": "923873eee08787d4c4094212512aeaf4793c87092c2a2858fbd56ca519380978",
    "2.2.0": "f8f1df8b13fdb2836a30b3fdcf408be8a0642f041b919436dbbcbb489d25760d",
    "2.3.0": "0a3bf2d600a77eac9f9f227cb34b283da200aaa1944a80120ee515edb0720907",
    "2.3.1": "6d91925fa434ceb3b8f12223948e14227d1096bc5bf61dc19aae851262ca4c6b",
    "2.3.2": "205f25b28676d404061f23770e0f693ac3e57f9536997a4aa25138877e6ef039",
    "2.3.3": "31e80707455165fa4bf8e5182472b9b4c9e03336377ff1c2c8130011c8ace066",
    "2.4.0": "0d036f617ac205a832d3134c8eae5821faded3778f0117f290fadfe3c11c9f13",
    "2.4.1": "0f53412b8ab3ca6d6d456e28411b55d120ee0530f919d2588483e36618d97090",
}


def _identity(row):
    return row["library_id"], row["library_version"], row["operator_id"]


def _inventory(app, web, operator, analysis, versions, pins):
    def readers(library=None):
        flags = ("--library", library) if library else ()
        args = {"library": library} if library else {}
        result = app.call("operator", "readers", *flags)
        assert result == _execute(web, "operator.readers", **args) == _payload(operator("readers", **args))
        assert result["action"] == "reader_list"
        return result["readers"]

    rows = readers()
    assert rows == readers(LIBRARY)
    assert readers("uninstalled-library") == []
    expected = [(LIBRARY, version, READER) for version in versions]
    assert [_identity(row) for row in rows] == expected
    result = app.call("analysis", "discover", "--operator-id", READER)
    assert result == _execute(web, "analysis.discover", operator_id=READER)
    assert result == _payload(analysis("discover", operator_id=READER))
    assert not result.get("ambiguous_operators") and not result.get("unsupported_operators")
    assert sorted(map(_identity, result["operators"])) == expected
    assert sorted(map(_identity, result["operator_descriptions"])) == expected
    descriptions = {_identity(item): item["en"] for item in result["operator_descriptions"]}
    for row in rows:
        assert row["library"] == LIBRARY and row["id"] == READER and row["kind"] == "reader"
        assert row["entry_point"] == "read_table.operator.run"
        assert row["description"] == descriptions[_identity(row)]
    for meta in result["operators"]:
        assert "kind" not in meta and "category" not in meta
        assert meta["inputs"] == {"text": "text"} and meta["outputs"] == {"form": "form"}
        assert meta["parameters"]["representation"] == {"type": "string", "required": False}
        for name, value in runtime_declaration().items():
            assert meta[name] == value
        assert sha256(canonical_json_bytes(meta)).hexdigest() == pins[meta["library_version"]][0]
    # This portable marker intentionally reports each executable's own platform.
    assert result["table_library"]["portable"] == ("windows" if os.name == "nt" else "linux")
    comparable = dict(result, table_library=dict(result["table_library"], portable=None))
    return dict(identities=expected, readers_sha256=sha256(canonical_json_bytes(rows)).hexdigest(),
                discovery_sha256=sha256(canonical_json_bytes(comparable)).hexdigest())


@native_client
@pytest.mark.skipif(not all(os.getenv(key) for key in (
    "OPERONSI_TEST_INITIATOR_ARCHIVE", "OPERONSI_PREVIOUS_SEED", "OPERONSI_SEED_210")),
    reason="Requires a portable archive and both prior seed releases")
def test_current_reader_and_read_only_historical_identities(tmp_path, record_property):
    archive = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"])
    wheels = {"2.0.3": Path(os.environ["OPERONSI_PREVIOUS_SEED"]), "2.1.0": Path(os.environ["OPERONSI_SEED_210"])}
    current = "2.7.0"
    for version in WHEELS:
        if version not in wheels:
            path = archive.parent / f"operonsi_library-operonsi-seed-{version}-py3-none-any.whl"
            wheels[version] = path if path.is_file() else Path(os.environ["OPERONSI_SEED_" + version.replace(".", "")])
    digests = {version: sha256(path.read_bytes()).hexdigest() for version, path in wheels.items()}
    assert digests == WHEELS
    operators = {}
    for version, path in wheels.items():
        if version == current:
            operators[version] = inspect_wheel(path)["operators"]
            continue
        with pytest.raises(LibraryError) as denied:
            read_library_wheel(path)
        assert denied.value.code == "library_manifest_invalid"
        # Inspect the original payload in place. No archived declaration supplies a runtime.
        prefix = "operonsi_library/operonsi-seed/"
        with ZipFile(path) as archive_file:
            manifest = json.loads(archive_file.read(prefix + "library.json"))
            entries = {}
            for row in manifest["operators"]:
                meta = operator_declaration(row, manifest["library"])
                assert "python_runtime" not in meta
                module = row["entry"].rsplit(".", 1)[0].replace(".", "/")
                source = archive_file.read(prefix + module + ".py")
                key = (LIBRARY, version, row["id"])
                interpreter.check_trusted({key: (meta, source.decode())}, history=True)
                with pytest.raises(ValueError):
                    interpreter.check_trusted({key: (meta, source.decode())})
                entries[key[2]] = [sha256(canonical_json_bytes(meta)).hexdigest(), sha256(source).hexdigest()]
            operators[version] = entries
        assert sha256(path.read_bytes()).hexdigest() == WHEELS[version]
    pins = {version: entries[READER] for version, entries in operators.items()}
    assert len({metadata for metadata, _ in pins.values()}) == len(wheels)
    # Identical reader sources still have distinct versioned declarations.
    assert pins["2.1.0"][1] == pins["2.2.0"][1] and pins["2.1.0"][0] != pins["2.2.0"][0]
    if "2.3.0" in pins:
        assert pins["2.3.0"][1] != pins["2.2.0"][1]
    for version in ("2.3.1", "2.3.2", "2.3.3"):
        if version in pins:
            assert pins[version][1] == pins["2.3.0"][1] and pins[version][0] != pins["2.3.0"][0]
    if "2.4.0" in pins:
        assert pins["2.4.0"][1] != pins["2.3.3"][1]
    if "2.4.1" in pins:
        old, new = operators["2.4.0"], operators["2.4.1"]
        assert old.keys() == new.keys()
        assert {op for op in old if old[op][1] != new[op][1]} == {READER, "operonsi-seed.to_csv"}
    app = _application(tmp_path, record_property)
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    observations = {}
    with app.serve() as owner, httpx.Client(base_url=owner.base_url, trust_env=False, timeout=30) as alice:
        _login(owner, "owner", app.owner)
        _login(alice, "alice", app.analyst)
        config, key = _select(app.call, owner, "operator.readers,analysis.discover")
        try:
            with (_codex(config, tmp_path / "reader", family="operator") as (tools, operator),
                  _codex(config, tmp_path / "analysis") as (discovery_tools, analysis)):
                assert set(tools) == set(discovery_tools) == {"operator__readers", "analysis__discover"}
                assert "library" in tools["operator__readers"]["inputSchema"]["properties"]

                def observe(event, versions):
                    observations[event] = _inventory(app, alice, operator, analysis, versions, pins)

                def install(version):
                    installed = _change(app, "install", "--file", str(wheels[version].resolve()))
                    assert (installed["name"], installed["version"], installed["digest"]) == (
                        LIBRARY, version, WHEELS[version])

                observe("initial", [])
                install(current)
                observe("current", [current])
                for retired in ("2.5.0", "2.6.0"):
                    with pytest.raises(pytest.fail.Exception, match="library_manifest_invalid"):
                        _change(app, "install", "--file", str(wheels[retired].resolve()))
                    assert sha256(wheels[retired].read_bytes()).hexdigest() == WHEELS[retired]
                    observe("refused-" + retired, [current])
                    assert observations["refused-" + retired] == observations["current"]
                _change(app, "uninstall", LIBRARY, current)
                observe("removed", [])
                assert observations["initial"] == observations["removed"]
        finally:
            app.call("mcp-token", "revoke", key)
        assert owner.post("/mcp", headers=config["headers"], json={}).status_code == 401
    app.call("logout")
    record_property("reader_inventory", json.dumps(dict(
        acceptance=False, package=app.proof, wheels=digests, reader_metadata_and_source=pins,
        historical_operators=sum(len(rows) for v, rows in operators.items() if v != current),
        interfaces=["cli", "http", "codex_mcp"], observations=observations)))
