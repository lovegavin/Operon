"""Exercise a real data-file operator through docs/protocol/{operator-library,capsule-run}.md."""

import hashlib
import json
from pathlib import Path
import shutil
from xml.etree import ElementTree

import pytest

from operonsi import analysis
from operonsi.analysis import AnalysisError, Workspace
from operonsi.assets import blob_store, local_files
from operonsi.capsules import frozen
from runtime_assets import install, runtime_path
from scripts.build_operator_runtime import FILENAME, SHA256


_REGIONS = Path(__file__).resolve().parents[1] / "assets" / "tables" / "m49-regions.csv"
_NAME = "table.m49_region"
_BASE = {"table.group", "chart.bar", "report.summary"}
_ACCOUNT = {"username": "alice", "created_at": "test"}


def _names(payload):
    names = {item["operator_id"] for item in payload["operators"]}
    assert names == {item["operator_id"] for item in payload["operator_descriptions"]}
    return names


def test_catalog_search_description_and_complete_examples():
    full = analysis.discover()
    assert _names(full) == _BASE | {_NAME}
    assert full["example"]["graph"] == analysis._group_graph("group", "value")
    assert _names(analysis.discover("CSV")) == {_NAME, "table.group"}
    assert _names(analysis.discover("地区代码")) == {_NAME}
    assert _names(analysis.discover("bar SVG")) == {"chart.bar"}
    assert _names(analysis.discover("报告")) == {"report.summary"}
    assert _names(analysis.discover(library_version="1.4.2")) == _BASE | {_NAME}
    assert _names(analysis.discover(library_version="1.0.1")) == set()
    exact = analysis.discover("m49 column", operator_id=_NAME, library_version="1.4.2", library_id="tables")
    assert _names(exact) == {_NAME}
    description = exact["operator_descriptions"][0]
    assert all("m49-regions.csv" in description[lang] for lang in ("en", "zh"))
    assert exact["operators"] == [analysis._catalog()["tables", "1.4.2", _NAME][0]]
    assert exact["example"]["graph"] == analysis._region_graph("region", "value")
    assert "source" not in exact["operators"][0]
    description.clear()
    assert analysis.discover(operator_id=_NAME)["operator_descriptions"][0]["zh"]
    for criteria in ({"operator_id": _NAME.upper()}, {"operator_id": _NAME, "library_version": "1.0.1"},
                     {"operator_id": _NAME, "query": "chart"}, {"query": "no such operator"}):
        lookup = analysis.discover(**criteria)
        assert _names(lookup) == set() and lookup["example"] is None


@pytest.mark.parametrize("filters", [{"query": ""}, {"operator_id": " "}, {"library_id": ""}, {"library_version": 1}, {"query": []}])
def test_invalid_search_arguments(filters):
    with pytest.raises(AnalysisError) as exc:
        analysis.discover(**filters)
    assert exc.value.code == "invalid_argument"


@pytest.mark.parametrize("missing", [_NAME, *sorted(_BASE)])
def test_missing_implementation_cannot_trigger_incomplete_examples(tmp_path, monkeypatch, missing):
    library = tmp_path / "tables"
    shutil.copytree(analysis.TABLES, library)
    (library / missing / "operator.py").unlink()
    monkeypatch.setattr(analysis, "TABLES", library)
    full = analysis.discover()
    assert _names(full) == (_BASE | {_NAME}) - {missing}
    assert bool(full["example"]) == (missing == _NAME)
    assert bool(analysis.discover(operator_id=_NAME)["example"]) == (missing == "table.group")
    if missing == _NAME:
        install(tmp_path / "data")
        result = Workspace(tmp_path / "data", _ACCOUNT).group("key,n\nA,2", "key", "n")
        assert result["steps"][0]["outputs"]["groups"][0]["sum"] == 2


@pytest.mark.parametrize("file", ["operator.py", "operator.json"])
def test_catalog_rejects_changed_source_or_requirement(tmp_path, monkeypatch, file):
    library = tmp_path / "tables"
    shutil.copytree(analysis.TABLES / _NAME, library / _NAME)
    path = library / _NAME / file
    if file == "operator.json":
        meta = json.loads(path.read_bytes())
        meta["assets"][0]["selector"]["sha256"] = "0" * 64
        path.write_text(json.dumps(meta), encoding="utf-8")
    else:
        path.write_bytes(path.read_bytes() + b"\n")
    monkeypatch.setattr(analysis, "TABLES", library)
    with pytest.raises(AnalysisError) as exc:
        analysis.discover(operator_id=_NAME)
    assert exc.value.code == "library_invalid"


@pytest.fixture
def workspace(tmp_path):
    return Workspace(tmp_path / "数据", _ACCOUNT)


def _build(workspace, graph, text):
    saved = workspace.save(json.dumps(graph))
    inputs = json.dumps({"csv": text}, ensure_ascii=False)
    return workspace.build(saved["revision"], inputs)["capsule_id"]


def _failed(workspace, capsule, code):
    with pytest.raises(AnalysisError) as exc:
        workspace.run(capsule)
    assert exc.value.code == code
    run = exc.value.details["run_id"]
    record = json.loads((workspace.capsules / capsule / "runs" / (run + ".json")).read_bytes())["record"]
    assert "result" not in record and record["status"] == "failed"
    assert not list((workspace.base / "cache").iterdir())
    return record


def test_real_lookup_missing_asset_install_uninstall_replay_and_export(workspace, monkeypatch):
    example = analysis.discover(operator_id=_NAME)["example"]
    capsule = _build(workspace, example["graph"], example["inputs"]["csv"])
    file = workspace.capsules / capsule / "plan.json"
    before = file.read_bytes()
    files = json.loads(before)["files"]
    evidence = frozen._operator_dir(analysis._table_key(_NAME)) + "/validation.json"
    assert files[evidence].encode("utf-8") == (analysis.TABLES / _NAME / "validation.json").read_bytes()
    # The reference comparisons name the regions, but the lookup table stays in the asset library.
    mapping = _REGIONS.read_text(encoding="utf-8").splitlines()[1:]
    assert all(row not in content for row in mapping for content in files.values())
    assert {path for path, content in files.items() if "Africa" in content} == {evidence}
    requirements = local_files.requirements(workspace._verified(capsule)[2])
    assert requirements == local_files.requirements(analysis._catalog())
    runtime, asset = requirements["requirements"]
    assert runtime["selector"]["sha256"] == SHA256
    digest = hashlib.sha256(_REGIONS.read_bytes()).hexdigest()
    assert digest == asset["selector"]["sha256"]
    assert {case["input"]["mapping_sha256"] for case in json.loads(files[evidence])["cases"]} == {digest}
    assert not (workspace.data / "assets").exists()
    no_runtime = _failed(workspace, capsule, "environment_failed")
    assert no_runtime["steps"] == [] and SHA256 in no_runtime["error"]["message"]
    install(workspace.data)
    failed = _failed(workspace, capsule, "environment_failed")
    assert failed["steps"] == [] and digest in failed["error"]["message"]
    regular = workspace.group(example["inputs"]["csv"], "region", "value")
    assert [row["group"] for row in regular["steps"][0]["outputs"]["groups"]] == ["002", "142"]

    monkeypatch.setattr(analysis, "TABLES", workspace.data / "absent")
    assert not analysis.discover()["operators"]
    workspace_file = workspace.data / "workspaces" / "alice" / "地区.csv"
    workspace_file.parent.mkdir(parents=True)
    shutil.copyfile(_REGIONS, workspace_file)
    shutil.copyfile(runtime_path(), workspace_file.parent / FILENAME)
    plan = local_files.link_plan(workspace.data, "alice", requirements,
                                 {digest: workspace_file.name, SHA256: FILENAME}, capsule_id=capsule)
    local_files.link(workspace.data, "alice", requirements, plan)
    workspace_file.unlink()
    first = workspace.run(capsule)
    assert [step["id"] for step in first["steps"]] == ["regions", "chart", "summary"]
    groups = [{"group": "Africa", "count": 2, "sum": 4, "mean": 2},
              {"group": "Asia", "count": 1, "sum": 4, "mean": 4}]
    assert first["steps"][0]["outputs"]["groups"] == groups
    exported = workspace.export(capsule, first["run_id"])["files"]
    assert set(exported) == {"chart.svg", "report.txt"}
    assert {"Africa: 2", "Asia: 4"} <= set(ElementTree.fromstring(exported["chart.svg"]["content"]).itertext())
    assert '"Asia"' in exported["report.txt"]["content"]
    reopened = Workspace(workspace.data, _ACCOUNT)
    replay = reopened.run(capsule)
    assert replay["run_id"] != first["run_id"]
    assert replay["result"] == first["result"]
    assert reopened.result(capsule, first["run_id"]) == first
    with pytest.raises(AnalysisError) as exc:
        reopened.result(capsule, failed["run_id"])
    assert exc.value.code == "environment_failed"
    assert file.read_bytes() == before and not list((workspace.base / "cache").iterdir())


def test_late_asset_failure_never_starts_ready_branch_or_cleans_another_run(workspace, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    # The first branch can run directly from the input, independently of the M49 lookup.
    graph = analysis._region_graph("region", "value")
    graph["nodes"].append(analysis._group_graph("region", "value")["nodes"][0])
    graph["nodes"][1]["inputs"]["groups"] = "grouped.form"
    capsule = _build(workspace, graph, "region,value\n002,4\n142,3\n")
    plan = workspace.capsules / capsule / "plan.json"
    frozen = plan.read_bytes()
    reference = _REGIONS.read_bytes()
    source = workspace.data / "workspaces" / "alice" / "regions.csv"
    source.parent.mkdir(parents=True)
    source.write_bytes(reference)
    requirements = local_files.requirements(workspace._verified(capsule)[2])
    shutil.copyfile(runtime_path(), source.parent / FILENAME)
    selected = {hashlib.sha256(reference).hexdigest(): source.name, SHA256: FILENAME}
    link = local_files.link_plan(workspace.data, "alice", requirements, selected, capsule_id=capsule)
    local_files.link(workspace.data, "alice", requirements, link)

    ready, resume = Event(), Event()
    launched = []
    execute = analysis.interpreter._run

    def observe(env, *args):
        launched.append(Path(env["HOME"]))
        if len(launched) == 1:
            ready.set()
            assert resume.wait(30)
        return execute(env, *args)

    monkeypatch.setattr(analysis.interpreter, "_run", observe)
    cache = workspace.base / "cache"
    with ThreadPoolExecutor(max_workers=1) as pool:
        active = pool.submit(workspace.run, capsule)
        try:
            assert ready.wait(30)
            folder = launched[0].parent
            assert len(list(folder.iterdir())) == 4
            mounted, = folder.glob("*/m49-regions.csv")
            assert not mounted.samefile(source) and mounted.read_bytes() == reference
            source.write_bytes(reference.replace(b"Africa", b"Europe"))
            with pytest.raises(AnalysisError) as caught:
                workspace.run(capsule)
            assert caught.value.code == "environment_failed" and caught.value.details["failed_step"] is None
            failed = caught.value.details["run_id"]
            record = json.loads((plan.parent / "runs" / (failed + ".json")).read_bytes())["record"]
            assert record["status"] == "failed" and record["steps"] == [] and "result" not in record
            assert "asset_store_corrupt" in record["error"]["message"]
            assert len(launched) == 1 and not (cache / failed).exists()
            assert mounted.read_bytes() == reference
        finally:
            resume.set()
        first = active.result(timeout=30)
    assert first["steps"][0]["id"] == "grouped" and "Africa" in first["result"]["report"]
    assert len(launched) == 4 and not any(cache.iterdir())
    source.write_bytes(reference)
    replay = workspace.run(capsule)
    assert replay["result_sha256"] == first["result_sha256"]
    assert len({first["run_id"], failed, replay["run_id"]}) == 3
    assert len(launched) == len(set(launched)) == 8
    with pytest.raises(AnalysisError) as caught:
        workspace.result(capsule, failed)
    assert caught.value.code == "environment_failed"
    assert plan.read_bytes() == frozen and not any(cache.iterdir())


def test_all_region_codes_and_quoted_csv_fields(workspace):
    text = ('\ufeff金额, 大区 ,备注\r\n1,002,"两个,字段"\r\n2,009,"跨\n行"\r\n'
            '\r\n3,019,"双""引号"\r\n4, 142 ,\r\n-5,150,end\r\n,150,空值')
    graph = analysis._region_graph("大区", "金额")
    install(workspace.data)
    blob_store.add_asset(workspace.data, str(_REGIONS))
    capsule = _build(workspace, graph, text)
    record = workspace.run(capsule, retain_forms=True)
    step = record["steps"][0]
    form = step["outputs"]["form"]
    assert form["labels"]["sample"] == {"Africa": 0, "Americas": 1, "Asia": 2, "Europe": 3, "Oceania": 4}
    assert form["data"] == [[1, n, n] for n in (1, 3, 4, -5, 2)]
    assert not ({"csv", "备注"} & step["outputs"].keys())
    assert {row["group"]: row["sum"] for row in record["steps"][0]["outputs"]["groups"]} == {
        "Africa": 1, "Oceania": 2, "Americas": 3, "Asia": 4, "Europe": -5,
    }


@pytest.mark.parametrize("code", ["", "001", "156", "19", "0142", "Asia", "９９９"])
def test_unknown_world_country_or_malformed_code_stops_before_grouping(workspace, code):
    install(workspace.data)
    blob_store.add_asset(workspace.data, str(_REGIONS))
    capsule = _build(workspace, analysis._region_graph("r", "n"), f"r,n\n002,4\n{code},5\n")
    failed = _failed(workspace, capsule, "step_failed")
    assert [(step["id"], step["status"]) for step in failed["steps"]] == [("regions", "failed")]
    assert "line 3" in failed["error"]["message"] and "M49" in failed["error"]["message"]


@pytest.mark.parametrize(("text", "detail"), [
    ("r,r,n\n002,142,4", "unique"),
    ("id,n\n002,4", "column"),
    ("r,n\n002,4,extra", "number of fields"),
    ('r,n\n"unterminated,4', "line 2"),
])
def test_invalid_csv_keeps_the_failing_region_step(workspace, text, detail):
    install(workspace.data)
    blob_store.add_asset(workspace.data, str(_REGIONS))
    capsule = _build(workspace, analysis._region_graph("r", "n"), text)
    failed = _failed(workspace, capsule, "step_failed")
    assert failed["steps"][0]["id"] == "regions" and detail in failed["error"]["message"]


def test_long_working_directory_keeps_the_mounted_file_and_run_cache_private(tmp_path, monkeypatch):
    from operonsi.accounts import Accounts
    from operonsi.analysis_queue import LocalQueue, work_once

    data = tmp_path / "本地 分析"
    while len(str(data)) < 263:
        data /= "单独 工作空间 0123456789"
    accounts = Accounts(data, data.parent / "secrets")
    queue = LocalQueue(accounts, accounts.create("alice")["account"])
    workspace = queue.workspace
    install(data)
    blob_store.add_asset(data, str(_REGIONS))
    example = analysis.discover(operator_id=_NAME)["example"]
    capsule = _build(workspace, example["graph"], example["inputs"]["csv"])
    plan = workspace.capsules / capsule / "plan.json"
    original = plan.read_bytes()
    # A worker starting in its parent's directory must not read this decoy.
    (tmp_path / "m49-regions.csv").write_bytes(b"wrong")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "uninstalled")
    first = workspace.run(capsule, "direct")
    assert first == workspace.run(capsule, "direct")
    assert [row["group"] for row in first["steps"][0]["outputs"]["groups"]] == ["Africa", "Asia"]
    assert not list((workspace.base / "cache").iterdir())
    pending = queue.submit(capsule, "queued")
    assert pending["run_id"] != first["run_id"]
    assert work_once(accounts) and not work_once(accounts)
    assert queue.status(pending["run_id"])["state"] == "succeeded"
    assert workspace.result(capsule, pending["run_id"]) == {**first, "run_id": pending["run_id"]}
    assert workspace.export(capsule, first["run_id"])["files"] == workspace.export(capsule, pending["run_id"])["files"]
    assert not list((workspace.base / "cache").iterdir())
    assert plan.read_bytes() == original and (tmp_path / "m49-regions.csv").read_bytes() == b"wrong"
