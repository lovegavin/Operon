"""Two disposable HTTPS roots using docs/protocol/{capsule,capsule-run}.md."""

from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx
import pytest

from operonsi.analysis import _digest
from operonsi.capsules import exchange, frozen, interpreter
from runtime_assets import install, supply_portable
from test_analysis_exchange_flow import analysis_cli
from test_codex_https_portable_transfer_live import _execute
from test_codex_portable_peer_live import Initiator, _login


# Original plans without descriptions retain their bytes under docs/protocol/capsule.md.
PLAN_BY_RELEASE = {
    ("2.0.2", "1.0.1"): "c78fa481f39da0820d7cb74e0cb65b1c78904fa77aa91459c0ae8f762b42f677",
    ("2.0.3", "1.0.1"): "a0d3b45a01f4d6e463ab46a6e2c7f387bf9b4e6db9264ff22121ed1e2b4bc58e",
    ("2.1.0", "1.0.1"): "21bcecebc80850dc6c77c85d4ba2c2ddc87c1bdb8f7ccb56a89b27a6a7be2ed7",
    ("2.2.0", "1.0.1"): "19fd7a74cdfcdce6bcd5bb70e3d9c8e654e3b710166f756017abbd8defaea657",
    ("2.3.0", "1.0.1"): "72db3e2435815a3b0edcc8cec34398c6bef7377faaca9eacba58a7d31be39583",
    ("2.3.1", "1.0.1"): "b100c03829f113dd5ec0bd00c50f32207911b1ae6d0e149b0d973685af6754fa",
    ("2.3.2", "1.0.1"): "36d81d1e490264aa0c84a5431da2f4090bc2d08a5eb625b31fadf894d79894e1",
    ("2.3.2", "1.0.2"): "31aa594e55dc8a78f2890683fdc9ab9a85b171bcbd10d68b58c3f20e9bcf0ccd",
    ("2.3.3", "1.0.2"): "f450898b55d1a077c94f334b09cdebcb27025d865281e05b6f2b362bea2f80a9",
}
WRITER_PLAN_BY_RELEASE = {
    ("2.1.0", "1.0.1"): "e1cdcce5b47c698116464304290dec21b71d2006846537f8158ac5b21137aa6d",
    ("2.2.0", "1.0.1"): "73b054dd1b0a886c054cb75d33f0b8a16dc7a0198bd445da1204857498d74ebe",
    ("2.3.0", "1.0.1"): "0d60c5bb5fa541810c8f0f86eb82092d75f79a809b0956bf250670c640f6c8d0",
    ("2.3.1", "1.0.1"): "b2509435364eeb9ddf833f1c274e9b65fd70d43623896bec307f363b07b0ed9b",
    ("2.3.2", "1.0.1"): "8e409495a50eb6243195ac32746688c385139e4c980083deef42a392ac01de81",
    ("2.3.2", "1.0.2"): "3e8a31052928aea4dabeeb57a425b8afa4ec823ed6188ebab1c2b4677a82fa65",
    ("2.3.3", "1.0.2"): "f97dc1e8e446bf3874e5cdbced8bbdd6fa1cadc1eb4cf4d0e82a6a5a99ab0c88",
}
PRIOR_DOCUMENTED_PLAN = {
    ("2.3.3", "1.0.2", False): "0ad310b2359d0d0c6f15f40310d237f14feaff370bc44a8e4d3366b13d84fb3d",
    ("2.3.3", "1.0.2", True): "63f05fbe2ee2ac8c8d93100cfc677716d04b754e1f9cc94ee06e8d29d4cbd03c",
}
DOCUMENTED_PLAN_BY_RELEASE = {
    ("2.7.0", "1.4.0", False): "858bcbfe45dad65b8c27dccf5e35298a8066cb5444c44e04a0a9e596136dadf2",
    ("2.7.0", "1.4.0", True): "fe0514a97ef7fca4ec9e3b76ce6acfcdaf009d4582b0f1554aceb24e6aed9c60",
    ("2.6.0", "1.3.0", False): "2e4fd9f0106303ac23bdbb89577a193a662d44a5653d1461f665043102b35483",
    ("2.6.0", "1.3.0", True): "9d5e85618ce799a9aae2a7d4aadc3efaf77dc5ee39193a8888c880b87cb4d8e8",
    ("2.3.3", "1.0.2", False): "e362a18da68bcc9af229595713b6357c0257e9135f484e7a10468a526032f403",
    ("2.3.3", "1.0.2", True): "fd0bc9bd476375e799fd86c6e3e459caf04026cb645edf04a66fceb00c3ecbe4",
    ("2.4.0", "1.1.0", False): "634e96afd5727073eec33530f09f9c319efed771a892e68ecb364786b99370ef",
    ("2.4.0", "1.1.0", True): "4df1a61aea5ba66604aea6e40ee2b2f6083cf29d15489d16fad04ab14dd027d7",
    ("2.4.1", "1.1.0", False): "c343b69f882de89cf1ef3ed644c365d834174136137392ca19e891ca43408ef3",
    ("2.4.1", "1.1.0", True): "22b1e6d0bb668a7b6d26670743ad13ae3463c53c61ea126597893362b1719c23",
    ("2.5.0", "1.2.0", False): "68e24ca62bdc8fd21de0c8857f18d1b04084a7d94500b4b9e37dc2dddb7504b1",
    ("2.5.0", "1.2.0", True): "810a62688cb53870f8c4313c28f8e0b1ef5dba77b26116950de66c963c65fa96",
}
CURRENT_DOCUMENTED_PLAN = {
    ("2.7.1", "1.4.1", False): "7f84c9cfbb36aa262b3751d13fa4652c8e650f86370631d82094c3b918f8ba18",
    ("2.7.1", "1.4.1", True): "b4083cab8209b758a378511f65fba21413c02c1bb853ec7a94742a3cf1135859",
}
RESULT_SHA256 = "d370ea163f6aec1cb6a7399bbb749f7c643eb1f787967b82868f5b4a01eb72f1"
WRITER_RESULT_SHA256 = "45f8a0e76f666127e63ecebaee3b471905cda591cd908c78d94b4bbc3ef95db9"
FILE_RESULT_SHA256 = "6060bf33f1317ade7b84385e2f7c4f7499c4467f9adec11f39d71f93b1748ad0"
CSV_SHA256 = "915d09c45593e248713304037d4ac3cfd6e80ca11536dadd0561803d10af9cdf"


def _description_digests(document, operators):
    files = document["files"]
    paths = {name for name in files if name.endswith(".md")}
    if not paths:
        return {}
    expected = {f"operators/{_digest(key)}/operator.md": key for key in operators}
    assert paths == expected.keys()
    for name, key in expected.items():
        assert all(value in files[name] for value in key)
        assert sha256(files[name].encode("utf-8")).hexdigest() == document["manifest"][name]
    return {name: document["manifest"][name] for name in sorted(paths)}


def _reference(folder, *, prior_documented=False):
    studio = json.loads((folder / "spatial.json").read_bytes())
    cap = studio["first"]["capsule"]
    # Historical Studio downloads retain their recorded names under docs/protocol/capsule.md.
    names = {cap + suffix for suffix in (".opcapsule", ".operon", ".json")} & studio["files"].keys()
    assert len(names) == 1
    name, = names
    payload = (folder / name).read_bytes()
    assert sha256(payload).hexdigest() == studio["files"][name]
    if name.endswith(".json"):
        plan = payload
        plan_digest = studio["files"][name]
    else:
        plan = exchange.unpack(payload)
        plan_digest = studio["plan_sha256"]
    document = json.loads(plan)
    graph, _, operators = frozen.inspect_history(
        document, check_operators=lambda ops: interpreter.check_trusted(ops, history=True))
    releases = {(library, version) for library, version, _ in operators}
    assert len(releases) == 2
    names = dict(releases)
    writer = studio["entry"] == "writer"
    documented = _description_digests(document, operators)
    if names.keys() == {"operonsi-seed", "operonsi-spatial"}:
        assert documented and not prior_documented
        seed, spatial = names["operonsi-seed"], names["operonsi-spatial"]
        plans = CURRENT_DOCUMENTED_PLAN
    else:
        assert names.keys() == {"operon-seed", "operon-spatial"}
        seed, spatial = names["operon-seed"], names["operon-spatial"]
        plans = PRIOR_DOCUMENTED_PLAN if prior_documented else DOCUMENTED_PLAN_BY_RELEASE
    if documented:
        expected_plan = plans[seed, spatial, writer]
    else:
        expected_plan = (WRITER_PLAN_BY_RELEASE if writer else PLAN_BY_RELEASE)[seed, spatial]
    archived = frozen.historical(document, graph, operators)
    file_only = {("2.5.0", "1.2.0"), ("2.6.0", "1.3.0"), ("2.7.0", "1.4.0"), ("2.7.1", "1.4.1")}
    if archived:
        assert (seed, spatial) not in file_only
        expected_result = WRITER_RESULT_SHA256 if writer else RESULT_SHA256
    else:
        frozen.verify(document, check_operators=interpreter.check_trusted)
        assert (seed, spatial) in file_only
        expected_result = FILE_RESULT_SHA256 if writer else _digest({})
    assert sha256(plan).hexdigest() == expected_plan == plan_digest
    assert document["capsule_id"] == cap and document["manifest"]["graph.json"] == studio["revision"]
    assert {k: sha256(v.encode()).hexdigest() for k, v in document["files"].items()} == document["manifest"]
    records = []
    for item in ("first", "replay"):
        run = studio[item]["run"]
        data = (folder / (run + ".json")).read_bytes()
        assert sha256(data).hexdigest() == studio["files"][run + ".json"]
        envelope = json.loads(data)
        row = envelope["record"]
        assert _digest(row) == envelope["sha256"] and row["run_id"] == run
        assert row["capsule_id"] == cap and row["revision"] == studio["revision"]
        assert row["status"] == "succeeded" and row["result_sha256"] == _digest(row["result"]) == expected_result
        interpreter.verify_record(row, graph, operators)
        records.append(row)
    first, second = records
    assert first["run_id"] != second["run_id"] and first == dict(second, run_id=first["run_id"])
    names = {"comparison", "domains", "metrics"} if archived else set()
    if archived:
        assert "file_sha256" not in first
    else:
        assert first["retain_forms"] is True
        assert first["file_sha256"] == ({"domains_csv": CSV_SHA256} if writer else {})
    if writer:
        names.add("domains_csv")
        assert graph["outputs"]["domains_csv"] == "write.csv"
        assert _digest({k: v for k, v in first["result"].items() if k != "domains_csv"}) == (
            RESULT_SHA256 if archived else _digest({}))
        data = (folder / "result.csv").read_bytes()
        assert data == first["result"]["domains_csv"].encode()
        assert sha256(data).hexdigest() == studio["files"]["result.csv"] == CSV_SHA256
    assert len(first["steps"]) == (7 if archived else 8) + int(writer) and set(first["result"]) == set(graph["outputs"]) == names
    for step, node in zip(first["steps"], graph["nodes"], strict=True):
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["status"] == "succeeded" and step["outputs_sha256"] == _digest(step["outputs"])
        if not archived:
            assert step["port_sha256"] == {key: _digest(value) for key, value in step["outputs"].items()}
        if node["id"] == "matrix":
            info = step["outputs"]["form"]["info"]
            if not archived or (seed, spatial) in {("2.4.0", "1.1.0"), ("2.4.1", "1.1.0")}:
                assert node["params"]["representation"] == info["representation"] == "counts"
            else:
                assert "representation" not in node["params"] and "representation" not in info
    return studio, plan, first


def _ticket(app, purpose):
    return app.call("elevated", "issue", "--purpose", purpose, "--password-stdin", stdin=app.owner + "\n")["token"]


def _initialize(path, record_property, *, portable):
    path.mkdir()
    app = Initiator(path, lambda k, v: record_property(path.name + "_" + k, v))
    app.login("owner", app.owner)
    if portable:
        assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    else:
        assert app.proof["mode"] == "source"
        assert {op["library_id"] for op in app.call("analysis", "discover")["operators"]} == {"tables"}
    row, = [r for r in app.call("root", "targets")["targets"] if r["local"]]
    tls = app.call("root", "tls", "rotate", ticket=_ticket(app, "root.tls"))
    assert tls["ca_sha256"] == sha256((app.root / "data/tls/ca.pem").read_bytes()).hexdigest()
    return app, row["root_id"], tls["ca_sha256"]


@contextmanager
def _https(app, build, *, receive=False, port=0):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
        port = sock.getsockname()[1]
    url = f"https://127.0.0.1:{port}"
    tls = app.root / "data/tls"
    cert = ssl.create_default_context(cafile=str(tls / "ca.pem"))
    command = [*app.host, "host", "serve", "--host", "127.0.0.1", "--port", str(port),
               "--tls-cert", tls / "server.pem", "--tls-key", tls / "server.key", "--public-url", url]
    if receive:
        command.append("--accept-free-capsules")
    with subprocess.Popen(command, cwd=app.cwd, env=app.env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            with httpx.Client(base_url=url, verify=cert, trust_env=False, timeout=40) as web:
                deadline = time.monotonic() + 30
                while server.poll() is None and time.monotonic() < deadline:
                    try:
                        ready = web.get("/ready").raise_for_status().json()
                    except httpx.ConnectError:
                        time.sleep(.1)
                        continue
                    assert ready["ok"] and ready["build"] == build and "root" not in ready
                    break
                else:
                    pytest.fail("Temporary HTTPS service did not become ready", pytrace=False)
                yield web
        finally:
            server.terminate()
            try:
                server.wait(timeout=12)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
                pytest.fail("Temporary HTTPS service did not drain", pytrace=False)


@contextmanager
def _pair(folder, build, record_property, *, steps, portable=True, runs=2, link=None):
    with ExitStack() as cleanup:
        source, origin, ca_a = _initialize(folder / "source", record_property, portable=portable)
        cleanup.callback(source.call, "logout")
        peer, pin, ca_b = _initialize(folder / "peer", record_property, portable=portable)
        cleanup.callback(peer.call, "logout")
        if portable:
            runtime_digest = supply_portable(peer, folder / "peer")
        else:
            runtime_digest = install(peer.root / "data")["sha256"]
        record_property("executing_runtime_sha256", runtime_digest)
        assert ca_a != ca_b and origin != pin and origin and pin
        server = cleanup.enter_context(_https(peer, build, receive=True))
        url = str(server.base_url).rstrip("/")
        if link is not None:
            url = cleanup.enter_context(link(url))
        source.env["SSL_CERT_FILE"] = str(peer.root / "data/tls/ca.pem")
        profile = source.call("remote", "add", "--name", "lab", "--channel", "https", "--target", url)
        assert not profile["identity_verified"] and profile["service_address"] == url + "/"
        verified = source.call("remote", "connect", "lab")
        assert verified["identity_verified"] and verified["root_id"] == pin and not verified["logged_in"]
        source.call("logout")
        source.login("alice", source.analyst)
        signed = source.call("remote", "login", "lab", "--username", "alice", "--expected-root-id", pin,
                             "--expected-service-address", url + "/", "--password-stdin", stdin=peer.analyst + "\n")
        assert signed["account"] == "alice" and not signed["compute_granted"] and not signed["analysis_submission"]

        @cleanup.callback
        def revoke():
            ended = source.call("remote", "logout", "lab", "--expected-root-id", pin, "--expected-account", "alice",
                                "--expected-expires-at", signed["expires_at"])
            assert ended["remote_revoked"] and ended["local_removed"]
            assert not source.call("remote", "show", "lab")["accounts"]

        grant = peer.call("account", "grant-compute", "alice", ticket=_ticket(peer, "account.grant-compute:alice"))
        assert grant["compute_granted"]
        budget = steps * runs
        limits = peer.call("account", "set-compute-limits", "alice", "--max-plan-bytes", "4194304",
                           "--max-runs", str(runs), "--max-running", "1", "--step-budget", str(budget),
                           ticket=_ticket(peer, f"account.set-compute-limits:alice:4194304:{runs}:1:{budget}"))["limits"]
        web = cleanup.enter_context(_https(source, build))
        _login(web, "alice", source.analyst)

        @cleanup.callback
        def logout():
            assert web.post("/api/auth/logout", json={}).raise_for_status().json()["ok"]

        roots = dict(source=origin, peer=pin, source_ca_sha256=ca_a, peer_ca_sha256=ca_b)
        yield source, peer, web, roots, limits
    for app in (source, peer):
        assert not (app.root / "data/root/session.json").exists()


def _run(web, reference, pin, limits, size, attempt, receiver):
    target = dict(target="lab", expected_root_id=pin, expected_account="alice")
    selected = dict(name="lab", root_id=pin, account="alice")
    cap = reference["capsule_id"]
    review = _execute(web, "analysis.review", **target, capsule=cap, retain_forms=True)
    assert review["retain_forms"] is True
    assert review["target"] == selected and review["capsule_id"] == cap and review["revision"] == reference["revision"]
    assert review["analysis_submission"] and review["cost"] == 0 and not review["sent"]
    steps = len(reference["steps"])
    assert review["steps"] == steps and review["plan_bytes"] == size and review["quota"]["limits"] == limits
    assert review["quota"]["usage"]["recorded_steps"] == attempt * steps
    assert bool(review.get("previously_collected")) == bool(attempt)
    if not attempt:
        assert not receiver.exists()
    started = time.monotonic()
    args = dict(**target, capsule=cap, confirmation=review["confirmation"], request_id=f"spatial-{attempt}",
                retain_forms=True)
    receipt = _execute(web, "analysis.delegate", **args)
    run = receipt["run_id"]
    assert receipt == dict(target=selected, capsule_id=cap, run_id=run, state="queued", retain_forms=True)
    polls = []
    done = 0
    while True:
        sample = _execute(web, "analysis.collect", **target, run=run)
        assert (sample["target"], sample["run_id"], sample["capsule_id"]) == (selected, run, cap)
        assert sample["retain_forms"] is True
        progress = sample.get("progress")
        polls.append(dict(ms=round((time.monotonic() - started) * 1000), state=sample["state"], progress=progress))
        if sample["collected"]:
            assert sample["state"] == "succeeded", sample
            break
        assert sample["state"] in ("queued", "started") and time.monotonic() < started + 120
        if progress:
            assert progress["total"] == steps and progress["reused"] == 0 and sample["state"] == "started"
            assert done <= progress["completed"] <= steps
            done = progress["completed"]
            if progress["current"] is not None:
                assert progress["current"] == done + 1 and progress["operator"] == reference["steps"][done]["operator"]
        time.sleep(.1)
    assert any(p["progress"] and 0 < p["progress"]["completed"] < steps and p["progress"]["current"]
               for p in polls), polls
    assert _execute(web, "analysis.delegate", **args) == dict(receipt, state="succeeded")
    return dict(receipt=receipt, run_id=run, polls=polls, same_request_retry=True)


def _verify_run(source, peer, web, local, incoming, reference, run, ref_path):
    cap = reference["capsule_id"]
    job = incoming / "jobs" / run
    request = (job / "request.json").read_bytes()
    assert request == (local / "outgoing" / (run + ".json")).read_bytes()
    item = json.loads(request)["request"]
    assert item["run_id"] == run and item["capsule_id"] == cap and "resume" not in item
    assert item["retain_forms"] is True
    assert item["target"] == dict(binding=incoming.name, account="alice", root_id=peer)
    assert json.loads((job / "claim.json").read_bytes()) == {"action": "execute"}
    rel = Path("capsules") / cap / "runs" / (run + ".json")
    data = (local / rel).read_bytes()
    assert data == (incoming / rel).read_bytes()
    envelope = json.loads(data)
    row = envelope["record"]
    assert _digest(row) == envelope["sha256"] and row["run_id"] == run and row["capsule_id"] == cap
    assert row["revision"] == reference["revision"] and row["status"] == "succeeded"
    assert not {"resume_from", "resume_sha256", "reused_steps"}.intersection(row)
    assert row["retain_forms"] is reference["retain_forms"] is True
    assert _digest(row["steps"]) == _digest(reference["steps"])
    assert row["result_sha256"] == _digest(row["result"]) == reference["result_sha256"]
    assert row["file_sha256"] == reference["file_sha256"]
    if "domains_csv" in reference["result"]:
        bundle = _execute(web, "analysis.export", capsule=cap, run=run, output="domains_csv")
        content = reference["result"]["domains_csv"]
        assert row["file_sha256"] == {"domains_csv": sha256(content.encode()).hexdigest()}
        assert bundle["capsule_id"] == cap and bundle["run_id"] == run and bundle["output"] == "domains_csv"
        assert bundle["files"] == {"result.csv": dict(media_type="text/csv", content=content,
                                                       bytes=len(content.encode()), sha256=CSV_SHA256)}
    assert _digest(_execute(web, "analysis.result", capsule=cap, run=run)) == envelope["sha256"]
    exported = _execute(web, "analysis.export-capsule", capsule=cap, run=run)
    assert exported["capsule_id"] == cap and exported["run_id"] == run
    assert exported["revision"] == reference["revision"]
    plan = (local / "capsules" / cap / "plan.json").read_bytes()
    assert exported["files"].keys() == {exchange.NAME, "record.json"}
    assert exported["files"][exchange.NAME] == exchange.attachment(plan)
    file = exported["files"]["record.json"]
    assert file["content"].encode("utf-8") == data
    assert file["bytes"] == len(data) and file["sha256"] == sha256(data).hexdigest()
    compared = source.call("analysis", "compare", "--capsule", cap, "--run", run,
                           "--reference-stdin", stdin=ref_path.read_text(encoding="utf-8"))
    assert compared["reference_run_id"] == ref_path.stem and compared["run_id"] == run
    assert compared["remote"] and compared["match"] and compared["result_match"]
    assert not compared["reference_authenticated"] and compared["reused_steps"] == compared["reference_reused_steps"] == 0
    assert len(compared["steps"]) == len(reference["steps"])
    assert len(compared["outputs"]) == len(reference["result"])
    for step, match in zip(row["steps"], compared["steps"], strict=True):
        assert match["match"] and match["id"] == step["id"] and match["operator"] == step["operator"]
        assert match["outputs_sha256"] == match["reference_sha256"] == step["outputs_sha256"]
    assert {e["name"] for e in compared["outputs"]} == set(reference["result"])
    for output in compared["outputs"]:
        assert output["match"] and output["sha256"] == output["reference_sha256"] == _digest(row["result"][output["name"]])
    assert compared["port_differences"] == []
    return dict(record_sha256=sha256(data).hexdigest(), request_sha256=sha256(request).hexdigest(),
                file_sha256=row["file_sha256"], comparison=compared)


@pytest.mark.skipif(sys.platform != "linux" or not os.getenv("OPERONSI_TEST_SPATIAL_DIR"),
                    reason="Linux portable archive and exported spatial Studio run required")
def test_portable_https_spatial(record_property):
    _https_spatial(Path(os.environ["OPERONSI_TEST_SPATIAL_DIR"]), record_property, portable=True)


@pytest.mark.skipif(sys.platform != "linux" or not os.getenv("OPERONSI_TEST_SOURCE_SPATIAL_DIR"),
                    reason="Requires Linux source Studio downloads")
def test_source_https_spatial(record_property, monkeypatch):
    monkeypatch.delenv("OPERONSI_TEST_INITIATOR_ARCHIVE", raising=False)
    monkeypatch.delenv("OPERONSI_TEST_INITIATOR_SHA256", raising=False)
    _https_spatial(Path(os.environ["OPERONSI_TEST_SOURCE_SPATIAL_DIR"]), record_property, portable=False)


def _https_spatial(path, record_property, *, portable):
    started = time.monotonic()
    studio, plan, reference = _reference(path)
    cap = reference["capsule_id"]
    original = path / (reference["run_id"] + ".json")
    if portable:
        assert studio["package"]["archive_sha256"] == os.environ["OPERONSI_TEST_INITIATOR_SHA256"]
    else:
        assert studio["package"]["mode"] == "source"
    with TemporaryDirectory(prefix="operonsi-https-") as scratch:
        steps = len(reference["steps"])
        with _pair(Path(scratch), studio["build"], record_property, steps=steps, portable=portable) as pair:
            source, peer, web, roots, limits = pair
            assert source.call("analysis", "list") == {"graphs": [], "capsules": []}
            file = path / (cap + ".opcapsule")
            assert sha256(file.read_bytes()).hexdigest() == studio["files"][file.name]
            inspected = analysis_cli(source, "inspect-capsule", "--capsule-file", str(file))
            assert inspected["capsule_id"] == cap and _execute(web, "analysis.jobs", expanded=True) == {"jobs": []}
            saved = source.call("analysis", "import-capsule", "--capsule-file", str(file), "--capsule", cap)
            assert saved == dict(capsule_id=cap, revision=reference["revision"])
            assert _execute(web, "analysis.jobs", expanded=True) == {"jobs": []}
            local, = (source.root / "data/analysis").iterdir()
            relative = Path("capsules") / cap
            assert (local / relative / "plan.json").read_bytes() == plan
            receiver = peer.root / "data/incoming"
            assert not receiver.exists()
            runs = []
            seen = {reference["run_id"], studio["replay"]["run"]}
            for attempt in (0, 1):
                item = _run(web, reference, roots["peer"], limits, len(plan), attempt, receiver)
                run = item["run_id"]
                assert run not in seen
                seen.add(run)
                incoming, = receiver.iterdir()
                grant = peer.root / "data/accounts/compute-grants" / sha256(b"alice").hexdigest()
                assert incoming.name == grant.read_text().partition(":")[0]
                assert (incoming / relative / "plan.json").read_bytes() == plan
                item.update(_verify_run(source, roots["peer"], web, local, incoming, reference, run, original))
                runs.append(item)
                original = local / relative / "runs" / (run + ".json")
            check = source.call("remote", "check", "lab")
            assert not check["analysis_submission"] and check["quota"]["limits"] == limits and check["cost"] == 0
            assert check["quota"]["usage"] == dict(accepted_runs=2, running=0, queued=0, recorded_steps=steps * 2,
                                                    reserved_steps=0, interrupted_steps=0, stored_plan_bytes=len(plan))
            jobs = _execute(web, "analysis.jobs", expanded=True)["jobs"]
            ids = {r["run_id"] for r in runs}
            assert len(jobs) == 2 and {j["run_id"] for j in jobs} == ids
            for job in jobs:
                assert job["state"] == "succeeded" and job["collected"] and job["total"] == job["completed"] == steps
                assert job["retain_forms"] is True
                assert job["capsule_id"] == cap and job["revision"] == saved["revision"]
                assert job["target"] == dict(name="lab", root_id=roots["peer"], account="alice")
            assert {p.name for p in (incoming / "jobs").iterdir()} == ids
            assert not (peer.root / "data/analysis").exists()
            for base in (local, incoming):
                assert not list((base / "cache").glob("*"))
                assert (base / relative / "plan.json").read_bytes() == plan
                assert {p.stem for p in (base / relative / "runs").glob("*.json")} == ids
            for app in (source, peer):
                operators = app.call("analysis", "discover")["operators"]
                assert {op["library_id"] for op in operators} == (set() if portable else {"tables"})
    assert not Path(scratch).exists()
    evidence = dict(acceptance=False, transport="HTTPS loopback", build=studio["build"], roots=roots,
                    mode=source.proof["mode"], archive_sha256=source.proof.get("archive_sha256"),
                    original_files=studio["files"],
                    plan_sha256=sha256(plan).hexdigest(), result_sha256=reference["result_sha256"],
                    quota=check["quota"], jobs=jobs,
                    runs=runs, operators_installed=len(operators), signed_out=True, cleaned=True,
                    elapsed_seconds=round(time.monotonic() - started, 3))
    record_property(source.proof["mode"] + "_https_spatial", json.dumps(evidence, ensure_ascii=False))
    if portable and (output := os.getenv("OPERONSI_TEST_SPATIAL_PROOF")):
        with Path(output).open("x", encoding="utf-8") as handle:
            json.dump(evidence, handle, ensure_ascii=False, indent=2)
