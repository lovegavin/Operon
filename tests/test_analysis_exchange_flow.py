"""Offline CLI handoff under docs/protocol/{capsule,capsule-run}.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from operonsi.accounts import Accounts
from operonsi.capsules import exchange
from test_iris_table_capsule import DATA, FIELDS, _bars, _check_groups, _expected, _graph, _json, _reference


def analysis_cli(app, verb, *args, stdin=b"", error=None):
    # Local exports intentionally include operator source, unlike the SSH workspace interface.
    proc = subprocess.run([*app.cli, "--json", "analysis", verb, *args], cwd=app.cwd, env=app.env,
                          input=stdin, capture_output=True, timeout=60)
    if error:
        assert proc.returncode != 0 and not proc.stdout, verb
        failure = json.loads(proc.stderr)["error"]
        assert failure["code"] == error, failure
        return failure
    assert proc.returncode == 0, (verb, proc.returncode, proc.stderr.decode("utf-8", "replace")[:600])
    return json.loads(proc.stdout)


def check_reference(payload, record):
    assert json.loads(payload) == {"record": record, "sha256": _digest(record)}


def _digest(value):
    return sha256(_json(value).encode()).hexdigest()


def _reject_rebuilt_plan(app, plan, scenario):
    files = json.loads(plan)["files"]
    if scenario == "unapproved_source":
        path = next(name for name in files if name.endswith("/operator.py"))
        files[path] += "\n"
    else:
        graph = json.loads(files["graph.json"])
        params = next(n["params"] for n in graph["nodes"] if n["operator"]["operator_id"] == "table.group")
        params["group"] = {"blank_column": "   ", "same_column": f" {params['value']} "}[scenario]
        files["graph.json"] = _json(graph)
    manifest = {key: sha256(value.encode()).hexdigest() for key, value in files.items()}
    capsule = "cap_" + _digest(manifest)
    payload = exchange.pack(_json(dict(capsule_id=capsule, files=files, manifest=manifest)).encode())
    assert capsule != json.loads(plan)["capsule_id"]
    analysis_cli(app, "inspect-capsule", "--plan-stdin", stdin=payload, error="invalid_plan")
    analysis_cli(app, "import-capsule", "--plan-stdin", "--capsule", capsule, stdin=payload, error="invalid_plan")


def _duplicate_key(payload, prefix, key):
    # A last-wins JSON reader would silently recover the valid object.
    duplicate = payload.replace(prefix, prefix + b'"' + key + b'":"duplicate",', 1)
    assert duplicate != payload and json.loads(duplicate) == json.loads(payload)
    return duplicate


def _intermediate_difference(app, comparison, reference):
    record = json.loads(reference)["record"]
    step = next(s for s in record["steps"] if s["id"] == "sepal_length_groups")
    assert step["id"] not in record["result"]
    previous = step["outputs_sha256"]
    row = step["outputs"]["groups"][0]
    row["sum"] += 1
    row["mean"] = row["sum"] / row["count"]
    step["port_sha256"]["groups"] = _digest(step["outputs"]["groups"])
    step["outputs_sha256"] = _digest(step["outputs"])
    assert step["outputs_sha256"] != previous
    external = _json({"record": record, "sha256": _digest(record)}).encode()
    report = analysis_cli(app, "compare", *comparison, stdin=external)
    assert report["result_match"] is True and report["match"] is False
    assert report["reference_authenticated"] is False and report["remote"] is False
    assert report["result_sha256"] == report["reference_result_sha256"] == record["result_sha256"]
    assert len(report["steps"]) == len(record["steps"]) == 12
    difference, = [item for item in report["steps"] if not item["match"]]
    assert difference == dict(id=step["id"], operator=step["operator"], match=False,
                              outputs_sha256=previous, reference_sha256=step["outputs_sha256"])
    return dict(match=report["match"], result_match=report["result_match"], difference=difference)


def export_cli(app, capsule, revision, record=None):
    args = ("--run", record["run_id"]) if record else ()
    bundle = analysis_cli(app, "export-capsule", "--capsule", capsule, *args)
    assert bundle["capsule_id"] == capsule and bundle["revision"] == revision
    assert set(bundle["files"]) == ({exchange.NAME, "record.json"} if record else {exchange.NAME})
    files = {}
    for name, info in bundle["files"].items():
        if name == exchange.NAME:
            assert info["media_type"] == exchange.MEDIA_TYPE and info["encoding"] == "base64"
            payload = exchange.decode(info["content"])
            files[exchange.PLAN] = exchange.unpack(payload)
        else:
            assert info["media_type"] == "application/json"
            payload = info["content"].encode("utf-8")
            files[name] = payload
        assert info["bytes"] == len(payload) and info["sha256"] == sha256(payload).hexdigest()
    plan = json.loads(files["plan.json"])
    assert plan["capsule_id"] == capsule and plan["manifest"]["graph.json"] == revision
    assert set(plan) == {"capsule_id", "manifest", "files"}
    assert plan["manifest"] == {name: sha256(content.encode()).hexdigest() for name, content in plan["files"].items()}
    if record:
        assert bundle["run_id"] == record["run_id"]
        check_reference(files["record.json"], record)
    return files


def compare_cli(app, new, original, reference):
    run = new["run_id"]
    assert new == dict(original, run_id=run) and run != original["run_id"]
    check_reference(reference, original)
    report = analysis_cli(app, "compare", "--capsule", new["capsule_id"], "--run", run,
                          "--reference-stdin", stdin=reference)
    assert report["capsule_id"] == new["capsule_id"] and report["revision"] == new["revision"]
    assert report["run_id"] == run and report["reference_run_id"] == original["run_id"]
    assert report["reference_authenticated"] is False and report["remote"] is False
    assert report["reused_steps"] == report["reference_reused_steps"] == 0
    assert report["match"] is True and report["result_match"] is True
    assert report["result_sha256"] == report["reference_result_sha256"] == new["result_sha256"]
    assert report["steps"] == [dict(id=step["id"], operator=step["operator"], match=True,
                                   outputs_sha256=step["outputs_sha256"], reference_sha256=step["outputs_sha256"])
                               for step in new["steps"]]
    return report


def replay_cli(app, original, plan, reference, *, capsule_file=None):
    """Inspect, then explicitly import and run on a separate disposable destination."""
    capsule, revision = original["capsule_id"], original["revision"]
    location = ("--capsule", capsule)
    target = app.root / "data/analysis"
    before = analysis_cli(app, "list")
    assert before["graphs"] == [] and all(row["capsule_id"] != capsule for row in before["capsules"])
    source = ("--capsule-file", str(capsule_file)) if capsule_file else ("--plan-stdin",)
    payload = b"" if capsule_file else exchange.pack(plan)
    preview = analysis_cli(app, "inspect-capsule", *source, stdin=payload)
    frozen = json.loads(plan)
    assert preview["capsule_id"] == capsule and preview["revision"] == revision
    assert preview["sent"] is False and preview["plan_bytes"] == len(plan)
    assert preview["graph"] == json.loads(frozen["files"]["graph.json"])
    assert preview["asset_plan"] == json.loads(frozen["files"]["asset-plan.json"])
    assert {file["path"]: file["sha256"] for file in preview["files"]} == frozen["manifest"]
    assert preview["operators"] and all(op["metadata"] and op["source_files"] for op in preview["operators"])
    for item in preview["operators"]:
        path = item["metadata_file"]["path"].removesuffix(".json") + ".md"
        if path in frozen["files"]:
            markdown = frozen["files"][path]
            assert item["documentation"] == dict(path=path, markdown=markdown, bytes=len(markdown.encode()),
                                                  sha256=sha256(markdown.encode()).hexdigest())
        else:
            assert "documentation" not in item
    assert analysis_cli(app, "list") == before and not list(target.glob(f"*/capsules/{capsule}"))

    saved = analysis_cli(app, "import-capsule", *source, *location, stdin=payload)
    assert saved == dict(capsule_id=capsule, revision=revision)
    expected = [*before["capsules"], dict(saved, runs=[])]
    assert analysis_cli(app, "list") == dict(graphs=[], capsules=sorted(expected, key=lambda row: row["capsule_id"]))
    assert analysis_cli(app, "jobs", "--expanded") == {"jobs": []}
    assert export_cli(app, capsule, revision) == {"plan.json": plan}
    replay = analysis_cli(app, "run", *location, *(["--retain-forms"] if original.get("retain_forms") else []))
    run = replay["run_id"]
    assert replay["status"] == "succeeded" and analysis_cli(app, "result", *location, "--run", run) == replay
    comparison = compare_cli(app, replay, original, reference)
    output = export_cli(app, capsule, revision, replay)
    assert output["plan.json"] == plan
    expected[-1]["runs"] = [run]
    assert analysis_cli(app, "list") == dict(graphs=[], capsules=sorted(expected, key=lambda row: row["capsule_id"]))
    assert not list(target.glob("*/cache/*"))
    report = dict(capsule=capsule, plan_sha256=sha256(plan).hexdigest(), original=original["run_id"], run=run,
                  steps=[s["outputs_sha256"] for s in replay["steps"]], result=replay["result_sha256"],
                  record_sha256=sha256(output["record.json"]).hexdigest(), reference_sha256=sha256(reference).hexdigest(),
                  comparison=comparison)
    return replay, report


class _SourceRoot:
    """Isolated source CLI with a provisioned ordinary account under docs/protocol/identity.md."""

    def __init__(self, root):
        self.root = root
        self.cwd = Path(__file__).resolve().parents[1]
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
        self.cli = [sys.executable, "-B", "-X", "utf8", "-m", "operonsi.entry", "--root", str(root)]
        accounts = Accounts(root / "data", root / "secrets")
        accounts.create("owner", "owner")
        self.analyst = accounts.create("alice", "agent")["password"]

    def call(self, *args, stdin=""):
        proc = subprocess.run([*self.cli, "--json", *args], cwd=self.cwd, env=self.env, timeout=60,
                              input=stdin.encode(), capture_output=True)
        assert proc.returncode == 0
        return json.loads(proc.stdout)

    def login(self, user, password):
        assert self.call("login", "--user", user, "--password-stdin", stdin=password + "\n")["logged_in"]


def test_cli_handoff_of_iris_plan_and_separate_reference(tmp_path, record_property):
    source = _SourceRoot(tmp_path / "源 root")
    destination = _SourceRoot(tmp_path / "目标 root")
    spec = json.loads((DATA / "expected.json").read_bytes())["iris"]
    raw = (DATA / spec["file"]).read_bytes()
    assert sha256(raw).hexdigest() == spec["sha256"]
    csv = ",".join((*FIELDS, "species")) + "\n" + raw.decode("ascii")
    _, observations = _reference(raw.decode("ascii"), spec)
    from runtime_assets import install
    for app in (source, destination):
        install(app.root / "data")
    source.login("alice", source.analyst)
    try:
        graph = _graph()
        # This intermediate feeds both chart and report, but is not itself a final output.
        assert "sepal_length_groups" not in graph["outputs"]
        saved = analysis_cli(source, "save", "--graph-stdin", stdin=_json(graph).encode())
        revision = saved["revision"]
        built = analysis_cli(source, "build", "--revision", revision, "--inputs-stdin",
                             stdin=_json({"iris": csv}).encode())
        capsule = built["capsule_id"]
        plan = export_cli(source, capsule, revision)["plan.json"]
        original = analysis_cli(source, "run", "--capsule", capsule, "--retain-forms")
        steps = {s["id"]: s["outputs"] for s in original["steps"]}
        for field, values in observations.items():
            expected = _expected(values)
            result = original["result"]
            _check_groups(steps[field + "_groups"]["groups"], expected["groups"])
            assert _bars(result[field + "_svg"]) == expected["svg"]
            assert result[field + "_report"] == expected["report"]
        files = export_cli(source, capsule, revision, original)
        assert files["plan.json"] == plan
        reference = files["record.json"]
        # A real second exported record shares this graph revision, not the input.
        subset = "".join(csv.splitlines(keepends=True)[:-1])
        second = analysis_cli(source, "build", "--revision", revision, "--inputs-stdin",
                              stdin=_json({"iris": subset}).encode())
        assert second["revision"] == revision and second["capsule_id"] != capsule
        changed_run = analysis_cli(source, "run", "--capsule", second["capsule_id"])
        assert changed_run["result_sha256"] != original["result_sha256"]
        foreign = export_cli(source, second["capsule_id"], revision, changed_run)["record.json"]
    finally:
        source.call("logout")

    destination.login("alice", destination.analyst)
    try:
        location = ("--capsule", capsule)
        for scenario in ("blank_column", "same_column", "unapproved_source"):
            _reject_rebuilt_plan(destination, plan, scenario)
        changed = json.loads(plan)
        changed["files"]["graph.json"] += " "
        for damaged in (_json(changed).encode(), _duplicate_key(plan, b'"manifest":{', b"graph.json")):
            analysis_cli(destination, "inspect-capsule", "--plan-stdin", stdin=exchange.pack(damaged), error="invalid_plan")
            analysis_cli(destination, "import-capsule", "--plan-stdin", *location, stdin=exchange.pack(damaged), error="invalid_plan")
        analysis_cli(destination, "inspect-capsule", "--plan-stdin", stdin=plan, error="invalid_plan")
        analysis_cli(destination, "import-capsule", "--plan-stdin", *location, stdin=plan, error="invalid_plan")
        other = "cap_" + "0" * 64
        analysis_cli(destination, "import-capsule", "--plan-stdin", "--capsule", other,
                     stdin=exchange.pack(plan), error="capsule_changed")
        assert analysis_cli(destination, "list") == {"graphs": [], "capsules": []}
        assert not list((destination.root / "data/analysis").glob("*/capsules/*"))

        replay, report = replay_cli(destination, original, plan, reference)
        comparison = (*location, "--run", replay["run_id"], "--reference-stdin")
        difference = _intermediate_difference(destination, comparison, reference)
        damaged_record = json.loads(reference)
        damaged_record["record"]["result"]["sepal_length_report"] += " "
        own = export_cli(destination, capsule, revision, replay)
        for invalid in (_json(damaged_record).encode(), own["record.json"], foreign,
                        _duplicate_key(reference, b'"record":{', b"revision")):
            analysis_cli(destination, "compare", *comparison, stdin=invalid, error="invalid_reference")
        assert analysis_cli(destination, "import-capsule", "--plan-stdin", *location, stdin=exchange.pack(plan)) == built
        assert analysis_cli(destination, "list") == dict(graphs=[], capsules=[dict(built, runs=[replay["run_id"]])])
        assert export_cli(destination, capsule, revision, replay) == own
    finally:
        destination.call("logout")
    source.login("alice", source.analyst)
    try:
        assert export_cli(source, capsule, revision, original) == files
    finally:
        source.call("logout")
    record_property("cli_exchange", _json(dict(
        iris_sha256=spec["sha256"], plan_unchanged=True, replay=report, intermediate_difference=difference,
        rejected_plans=["plain_json", "blank_column", "same_column", "unapproved_source", "digest", "duplicate_key", "id_changed"],
        rejected_references=["digest", "local_run", "changed_input", "duplicate_key"],
        same_revision_other_input=second)))
