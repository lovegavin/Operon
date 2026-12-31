"""Check Studio picker and graph input bindings against reviewed reader ports."""

import json

import pytest

import os

from operonsi import analysis, analysis_files, file_browse, reader_files
from test_analysis_files import put
from test_studio_operator_catalog_live import official_library, tables
from test_workspace_materials import site

SEED = dict(library_id="operonsi-seed", library_version="2.7.1", operator_id="operonsi-seed.read_table")
MATRIX = dict(library_id="operonsi-matrix", library_version="1.3.2", operator_id="matrix.read_mtx")
REFERENCE = dict(library_id="operonsi-spatial", library_version="1.4.1", operator_id="spatial.read_reference")
MTX = b"%%MatrixMarket matrix coordinate integer general\n1 1 1\n1 1 5\n"


@pytest.mark.parametrize("op,port,fmt,good,content,bad,wrong", [
    (SEED, "text", "csv_header", "data.CSV", b"a,b\n1,2", "data.tsv", b"a\tb\n1\t2"),
    (SEED, "text", "tsv_no_header", "data.tsv", b"1\t2", "data.csv", b"1,2"),
    (SEED, "text", "json", "data.json", b'[{"a":1}]', "data.txt", b"not json"),
    (MATRIX, "matrix", None, "matrix.mtx", MTX, "matrix.mtx.gz", b"1,2"),
    (MATRIX, "features", None, "features.tsv", b"id\tname\ttype", "features.mtx", b"a\tb\tc\td"),
    (MATRIX, "barcodes", None, "barcodes.tsv", b"x\ny\n", "barcodes.csv", b"x\ty"),
    (REFERENCE, "text", None, "ref.csv", b"\xef\xbb\xbfspot,label\nx,A", "ref.json", b"id,label\nx,A"),
])
def test_inspect_checks_explicit_port_and_content(site, op, port, fmt, good, content, bad, wrong):
    accounts, client, register = site
    actor, auth = register("tester")
    ws = analysis.Workspace(accounts.data_root, actor)
    def inspect(path, target="local"):
        return client.post("/api/files/inspect", headers=auth, json={
            "readers": [{"operator": op, "port": port, "format": fmt}], "path": path, "target": target})
    put(ws, good, content)
    put(ws, bad, content)
    assert inspect(good).raise_for_status().json() == analysis_files.inspect_file(ws, good, graph_inputs=True)
    assert inspect(good, "remote").status_code == 403
    assert inspect(bad).json()["error"]["code"] == "reader_format"
    put(ws, good, wrong)
    if good.endswith(".tsv"):
        assert inspect(good).raise_for_status().json()["bytes"] == len(wrong)
    else:
        assert inspect(good).json()["error"]["code"] == "reader_format"


def test_filtering_before_pagination_keeps_folders_and_asset_types(site, monkeypatch):
    accounts, client, register = site
    actor, auth = register()
    ws = analysis.Workspace(accounts.data_root, actor)
    for path in ("sub/name.txt", "aa.txt", "ab.csv", "b.MTX", "c.mtx", "d.mtx.gz"):
        put(ws, path, MTX)
    monkeypatch.setattr(file_browse, "MAX_ENTRIES", 2)
    def items(offset, kind="files"):
        return client.get("/api/" + kind, headers=auth, params={"path":str(analysis_files.directory(ws)), "extensions": ".mtx", "offset":offset}).raise_for_status().json()
    page = items(0)
    assert [row["name"] for row in page["entries"]] == ["sub", "b.MTX"]
    assert page["truncated"] and [row["name"] for row in items(2)["entries"]] == ["c.mtx"]
    assert [row["name"] for row in items(0, "asset-files")["entries"]] == ["sub", "aa.txt"]


@pytest.mark.parametrize("local", [False, True])
def test_save_and_both_file_build_modes_enforce_real_filename(official_library, site, local):
    accounts, _, register = site
    actor, _ = register()
    ws = analysis.Workspace(accounts.data_root, actor)
    graph = dict(graph_id="table_input", inputs={"s":{"type":"text"}}, outputs={},
                 nodes=[dict(id="reader", operator=SEED, inputs={"text":"input.s"}, params={"format":"csv_header"})])
    def bind(path):
        put(ws, path, b"x,y\n1,2\n")
        return {"s":analysis_files.inspect_file(ws, path, graph_inputs=True)}
    wrong = bind("fake.txt")
    with pytest.raises(analysis.AnalysisError) as problem:
        ws.save(json.dumps(graph), files=wrong)
    assert problem.value.code == "reader_format"
    saved = ws.save(json.dumps(graph), files=bind("ok.csv"))
    revision = saved["revision"]
    with pytest.raises(analysis.AnalysisError) as problem:
        analysis_files.build(ws, revision, wrong, local_inputs=local)
    assert problem.value.code == "reader_format"
    assert analysis_files.build(ws, revision, {}, local_inputs=local, binding_sha256=saved["binding_sha256"])["capsule_id"]
    assert ws.show(revision)["graph"]["inputs"] == {"s":{"type":"text"}}


def test_shared_input_must_meet_every_reader_contract():
    graph = {"nodes":[dict(operator=op, inputs={port:"input.shared"}) for op,port in
                      ((SEED, "text"), (REFERENCE, "text"), (MATRIX, "matrix"))]}
    constraints = reader_files.constraints(graph)["shared"]
    for path in ("data.csv", "data.mtx"):
        with pytest.raises(analysis.AnalysisError):
            reader_files.check_name(path, constraints)


@pytest.mark.parametrize("port", ["features", "barcodes"])
def test_tsv_width_does_not_restrict_selection(site, port):
    accounts, client, register = site
    actor, auth = register("tester")
    ws = analysis.Workspace(accounts.data_root, actor)
    path = port + ".TSV"
    for width in (1, 4, 32, 300):
        content = ("\t".join(map(str, range(width))) + "\n").encode()
        put(ws, path, content)
        for version in ("1.3.1", "1.3.2"):
            readers = [{"operator": dict(MATRIX, library_version=version), "port": port}]
            result = client.post("/api/files/inspect", headers=auth, json={"readers": readers, "path": path})
            assert result.raise_for_status().json()["bytes"] == len(content)


def test_account_and_maintenance_directories_are_separate(site, tmp_path):
    accounts, client, register = site
    actor, auth = register("tester")
    other, other_auth = register("reader")
    ws = analysis.Workspace(accounts.data_root, actor)
    other_ws = analysis.Workspace(accounts.data_root, other)
    put(ws, "private.csv", b"1,2")
    put(other_ws, "private.csv", b"3,4")
    home = client.get("/api/files", headers=auth).raise_for_status().json()
    assert home["path"] == str(file_browse.workspace_root(ws)) and home["parent"] == ""
    assert home["input_dir"] == str(analysis_files.directory(ws))
    shared = home["root_workspace"]
    for headers in (auth, other_auth):
        view = client.get("/api/files", headers=headers, params={"path":shared}).raise_for_status().json()
        assert view["parent"] == "" and view["path"] == shared
    file = tmp_path / "outside.csv"
    file.write_text("a,b\n1,2\n")
    for path in (analysis_files.directory(other_ws), ws.data, ws.root / "secrets", tmp_path, tmp_path.anchor):
        assert client.get("/api/files", headers=auth, params={"path": str(path)}).status_code == 403
    with pytest.raises(analysis.AnalysisError):
        analysis_files.inspect_file(ws, str(file), graph_inputs=True)
    if os.name == "posix":
        (analysis_files.directory(ws) / "escape.csv").symlink_to(file)
        os.link(file, analysis_files.directory(ws) / "alias.csv")
        assert [row["name"] for row in file_browse.list_directory(ws, home["input_dir"])["entries"]] == ["private.csv"]
