"""Exercise shared-package review and private writer output publication."""
from base64 import b64encode, b64decode
import hashlib
import json
import os
from pathlib import Path
import zipfile

import pytest
from fastapi.testclient import TestClient

from operonsi import analysis, analysis_export
from operonsi.accounts import Accounts
from operonsi.assets import AssetError, managed
from operonsi.capsules import exchange, frozen, interpreter
from operonsi.file_browse import maintenance_root, workspace_root
from operonsi.libraries import adoption
from operonsi.libraries.manifest import LibraryError
from runtime_assets import install
from src.web.v0 import create_app
from test_analysis_queue import build


@pytest.fixture
def site(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("chief")
    admin = analysis.Workspace(accounts.data_root, owner["account"], root=tmp_path)
    user = accounts.create("alice")
    worker = analysis.Workspace(accounts.data_root, user["account"], root=tmp_path)
    return accounts, owner, admin, user, worker


def package(admin, worker):
    capsule = build(worker)
    frozen = (worker.capsules / capsule / "plan.json").read_bytes()
    assert b"asset-plan.json" not in frozen and b"asset-requirements.json" in frozen
    assert b"build.json" in frozen and b"https://github.com/" not in frozen
    path = maintenance_root(admin) / "capsules" / "submitted.opcapsule"
    path.write_bytes(exchange.pack(frozen))
    return capsule, "@root/capsules/" + path.name, path


def test_extraction_reviews_exact_shared_bytes_and_install_is_independent(site, monkeypatch):
    accounts, _, admin, _, worker = site
    capsule, path, target = package(admin, worker)
    monkeypatch.setattr(interpreter, "execute", lambda *a, **k: pytest.fail("Review executed code"))
    with pytest.raises(analysis.AnalysisError):
        adoption.adopt(worker, path, accounts)
    private = workspace_root(admin) / "capsules" / target.name
    private.write_bytes(target.read_bytes())
    with pytest.raises(analysis.AnalysisError):
        adoption.adopt(admin, "~/capsules/" + target.name, accounts)
    before = adoption.adopt(admin, path, accounts)
    assert not before["reviewed"] and before["name"] == capsule and before["subset"]
    assert len(before["operators"]) == 3 and before["origin"] == path
    assert before["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    with pytest.raises(analysis.AnalysisError, match="Review"):
        adoption.adopt(admin, path, accounts, sha256="0" * 64)
    extracted = adoption.adopt(admin, path, accounts, sha256=before["sha256"])
    assert extracted["file"].startswith("@root/operator-packages/")
    assert not (admin.data / "libraries" / capsule).exists()
    wheel = maintenance_root(admin) / extracted["file"].split("/", 1)[1]
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            assert "asset-plan" not in name and "inputs/" not in name and not name.endswith("plan.json")
            assert b"https://github.com/" not in archive.read(name)
    reviewed = adoption.review(admin, extracted["file"])
    assert reviewed["sha256"] == extracted["wheel_sha256"]
    assert reviewed["origin"] == extracted["file"]
    with pytest.raises(analysis.AnalysisError):
        adoption.apply(admin, extracted["file"], "0" * 64, accounts)
    installed = adoption.apply(admin, extracted["file"], reviewed["sha256"], accounts)
    assert installed["capsule_id"] == capsule and installed["operators"] == before["operators"]
    assert str(admin.data) not in json.dumps(installed)
    # The installed subset retains all three original identities without the source catalog.
    monkeypatch.setattr(analysis, "TABLES", admin.data / "uninstalled")
    revision = worker.save(json.dumps(worker._plan(capsule)[1][0]))["revision"]
    assert worker.build(revision, json.dumps({"csv": "group,value\nA,1\n"}))


@pytest.fixture(scope="module")
def seed_submission(tmp_path_factory):
    from operonsi.libraries import install_library
    from scripts.build_official_library import build as build_seed
    from test_official_form_formats import _node

    folder = tmp_path_factory.mktemp("seed-submission")
    wheel = build_seed(folder / "packages")
    author = analysis.Workspace(folder / "author", {"username": "author", "created_at": "seed"})
    install_library(author.data, wheel)
    graph = dict(graph_id="trees", inputs={"trees": {"type": "text", "file": "trees.csv"}},
                 nodes=[_node("read_table", "input.trees", format="csv_header", info_columns="rownames"),
                        _node("zscore", "read_table.form", dim="sample"),
                        _node("to_csv", "zscore.form")], outputs={"scaled": "to_csv.csv"})
    revision = author.save(json.dumps(graph))["revision"]
    inputs = {"trees": "rownames,Girth,Height,Volume\n1,8.3,70,10.3\n2,8.6,65,10.3\n3,8.8,63,10.2\n"}
    capsule = author.build(revision, json.dumps(inputs))["capsule_id"]
    raw = exchange.pack((author.capsules / capsule / "plan.json").read_bytes())
    return wheel, capsule, raw, [node["operator"] for node in graph["nodes"]]


def _guard_legacy_windows_paths(monkeypatch, libraries):
    """Exercise Windows without changing the machine's long-path setting."""
    observed = []
    if os.name == "nt":
        def limited(operation):
            def checked(path, *args, **kwargs):
                if isinstance(path, (str, Path)) and libraries in Path(str(path).removeprefix("\\\\?\\")).parents:
                    if len(str(path).encode("utf-16-le")) // 2 >= 260:
                        if not str(path).startswith("\\\\?\\"):
                            raise FileNotFoundError(2, "Unprefixed path exceeds MAX_PATH", str(path))
                        observed.append(operation.__name__)
                return operation(path, *args, **kwargs)
            return checked

        for module, name in ((os, "scandir"), (os, "mkdir"), (Path, "open")):
            monkeypatch.setattr(module, name, limited(getattr(module, name)))
    return observed


@pytest.mark.parametrize("order", ["subset-first", "full-first", "short-name"])
def test_seed_collection_review_install_catalog_and_removal_over_https(
        site, seed_submission, order, monkeypatch, record_property):
    from operonsi.libraries import list_libraries, list_operators, resolve_library, uninstall_library
    from test_workspace_contract_review import active_gateway

    accounts, owner, admin, _, _ = site
    wheel, capsule, raw, refs = seed_submission
    name = "trees-demo" if order == "short-name" else capsule
    assert len(capsule) == 68 and capsule.startswith("cap_")
    source = refs[0]["library_id"]
    version = refs[0]["library_version"]
    ids = sorted(row["operator_id"] for row in refs)
    data = accounts.data_root
    libraries = data / "libraries"
    guarded = _guard_legacy_windows_paths(monkeypatch, libraries) if order == "full-first" else []
    with active_gateway(admin.root) as client:
        login = client.post("/api/auth/login", json={"account": "chief", "password": owner["password"]})
        client.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]

        def upload(folder, filename, payload):
            directory = "@root/" + folder + "/"
            reply = client.post("/api/workspace/upload", params={"directory": directory, "name": filename},
                                content=payload)
            assert reply.status_code == 201
            return directory + filename

        def call(command, *, error=None, **args):
            reply = client.post("/api/execute", json={"command": command, "args": args})
            if error:
                assert reply.status_code == 400 and reply.json()["error"]["code"] == error
                return
            assert reply.is_success and reply.json()["ok"], reply.text
            return reply.json()["result"]

        def install_full():
            path = upload("operator-packages", wheel.name, wheel.read_bytes())
            checked = call("library.review", file=path)
            assert checked["name"] == source and len(checked["operators"]) > len(ids)
            published = call("library.apply", file=path, sha256=checked["sha256"])
            assert published["name"] == source and not published["replaced"]

        if order == "full-first":
            install_full()
        origin = upload("capsules", "trees.opcapsule", raw)
        preview = call("library.adopt", file=origin)
        assert preview["name"] == capsule and not preview["reviewed"]
        extraction = dict(file=origin, name=name, sha256=preview["sha256"])
        package = call("library.adopt", **extraction)
        reviewed = call("library.review", file=package["file"])
        assert reviewed["sha256"] == package["wheel_sha256"] and reviewed["capsule_id"] == capsule
        assert reviewed["name"] == name and reviewed["subset"]
        assert name not in {row["name"] for row in list_libraries(data)}
        install = dict(file=package["file"], sha256=reviewed["sha256"])
        published = call("library.apply", **install)
        assert not published["replaced"] and published["operators"] == reviewed["operators"]
        call("library.adopt", **extraction, error="output_conflict")
        call("library.apply", **install, error="library_exists")
        assert call("library.apply", **install, replace=True)["replaced"]
        assert resolve_library(data, name)["path"] == str(libraries / name / published["version"])
        assert [row["operator_id"] for row in list_operators(data, library=name)] == ids

        def check_catalog(full):
            local, = [row for row in call("root.targets")["targets"] if row["local"]]
            assert {row["name"] for row in local["libraries"]} == ({name, source} if full else {name})
            query = {"library_id": source, "library_version": version}
            catalog = call("analysis.discover", **query)
            subsets = {name: True, source: False} if full else {name: True}
            matched = [row for row in catalog["operator_collections"] if row["operator_id"] in ids]
            assert sorted(row["operator_id"] for row in matched) == ids
            for row in matched:
                assert {c["name"]: c["subset"] for c in row["collections"]} == subsets
            bindings = call("analysis.discover", **query, bindings=True)
            assert not bindings["ambiguous_operators"] and not bindings["unsupported_operators"]
            actual = [row["operator"] for row in bindings["bindings"] if row["operator"] in refs]
            assert len(actual) == len(refs) and all(ref in actual for ref in refs)
            issued = call("asset.generate", library=source, version=version, operators=ids)
            assert issued["library"] == source and issued["operators"] == ids
            assert call("asset.inventory")["plans"] == [issued]

        check_catalog(order == "full-first")
        if order == "subset-first":
            install_full()
            check_catalog(True)
        removed = uninstall_library(data, name, published["version"])
        assert removed["path"] == str(libraries / name / published["version"])
        assert not list((libraries / ".trash").iterdir()) and not list((libraries / ".staging").iterdir())
        expected = [] if order == "short-name" else [source]
        assert [row["name"] for row in list_libraries(data)] == expected
        remaining = call("analysis.discover", library_id=source, bindings=True)["bindings"]
        assert sorted(row["operator"]["operator_id"] for row in remaining if row["operator"] in refs) == (
            ids if expected else [])
        if os.name == "nt" and order == "full-first":
            assert "scandir" in guarded and "open" in guarded
        record_property("collection", json.dumps({"order": order, "guarded_windows_paths": len(guarded),
                                                   "name_length": len(name), "operators": len(ids)}))


def test_repeated_install_and_revocation_preserve_existing_files(site):
    accounts, _, admin, _, worker = site
    capsule, path, _ = package(admin, worker)
    review = adoption.adopt(admin, path, accounts)
    wheel = adoption.adopt(admin, path, accounts, sha256=review["sha256"])
    args = (admin, wheel["file"], wheel["wheel_sha256"], accounts)
    installed = adoption.apply(*args)
    assert installed["name"] == capsule and not installed["replaced"]
    libraries = admin.data / "libraries"

    def snapshot():
        return {item.relative_to(libraries): item.read_bytes() for item in libraries.rglob("*") if item.is_file()}

    def revoke():
        raise analysis.AnalysisError("permission_denied", "Permission changed")

    origin = snapshot()
    assert any(p.parts[0] == capsule for p in origin)
    with pytest.raises(LibraryError) as duplicate:
        adoption.apply(*args)
    assert duplicate.value.code == "library_exists" and snapshot() == origin
    with pytest.raises(analysis.AnalysisError, match="Permission changed"):
        adoption.apply(*args, replace=True, authorize=revoke)
    assert snapshot() == origin
    with pytest.raises(analysis.AnalysisError) as same_name:
        adoption.adopt(admin, path, accounts, sha256=review["sha256"])
    assert same_name.value.code == "output_conflict"
    assert adoption.review(admin, wheel["file"])["sha256"] == wheel["wheel_sha256"]


@pytest.mark.parametrize("change", ["missing", "broken", "conflict"])
def test_operator_material_is_required_and_must_match_the_installed_identity(site, change):
    accounts, _, admin, _, worker = site
    _, path, target = package(admin, worker)
    document = json.loads(exchange.unpack(target.read_bytes()))
    files = document["files"]
    build_path = next(key for key in files if key.endswith("/build.json"))
    material = json.loads(files[build_path])
    record = material["files"].pop("operator.md")
    if change != "missing":
        heading, title, content = b64decode(record["base64"]).split(b"\n\n", 2)
        raw = b"\n\n".join([heading, title, b"Updated description. " + content])
        material["files"]["operator.md"] = dict(bytes=len(raw), base64=b64encode(raw).decode(),
                                               sha256=hashlib.sha256(raw).hexdigest())
        if change == "broken":
            material["files"]["operator.md"]["sha256"] = "0" * 64
    files[build_path] = frozen._json(material)
    document["manifest"] = frozen._manifest(files)
    document["capsule_id"] = frozen._identity(document["manifest"])
    target.write_bytes(exchange.pack(frozen._json(document).encode()))
    if change == "conflict":
        assert worker.inspect_capsule(target.read_bytes())["capsule_id"] == document["capsule_id"]
        with pytest.raises(LibraryError) as error:
            adoption.adopt(admin, path, accounts)
        assert error.value.code == "library_identity_conflict"
    else:
        with pytest.raises(analysis.AnalysisError) as error:
            adoption.adopt(admin, path, accounts)
        assert error.value.code == "invalid_plan"
    assert not list((maintenance_root(admin) / "operator-packages").glob("*.whl"))


def test_generation_and_deployment_require_complete_installed_material(site, monkeypatch):
    accounts, owner, admin, _, _ = site
    key = ("tables", analysis._TABLE_VERSION, "table.group")
    args = (admin.root, accounts, owner["account"])
    issued = managed.generate(*args, key[0], key[1], [key[2]])
    incomplete = analysis._catalog()
    incomplete.companions[key] = {k: v for k, v in incomplete.companions[key].items() if k != "validation.json"}
    monkeypatch.setattr(managed, "_catalog", lambda: incomplete)
    with pytest.raises(AssetError) as error:
        managed.generate(*args, key[0], key[1], [key[2]])
    assert error.value.code == "operator_not_found"
    with pytest.raises(AssetError) as error:
        managed.deploy(*args, issued["plan_id"], issued["content_sha256"])
    assert error.value.code == "operator_not_found"


def test_managed_plan_rejects_external_material_and_stale_confirmations(site, monkeypatch):
    accounts, owner, admin, user, _ = site
    root = admin.root
    args = ("tables", analysis._TABLE_VERSION, ["table.group"])
    with pytest.raises(AssetError):
        managed.generate(root, accounts, user["account"], *args)
    issued = managed.generate(root, accounts, owner["account"], *args)
    inventory = managed.inventory(root, accounts, owner["account"])
    assert inventory["plans"] == [issued] and "https:" not in json.dumps(issued)
    assert issued["path"].startswith("@root/asset-plans/")
    ref = {key: issued[key] for key in ("plan_id", "content_sha256")}
    dry = managed.deploy(root, accounts, owner["account"], **ref)
    assert dry["dry_run"] and dry["network_downloads"] > 0
    with pytest.raises(AssetError):
        managed.deploy(root, accounts, owner["account"], **dict(ref, content_sha256="0"*64), confirm=True)
    plan = maintenance_root(admin) / issued["path"].split("/", 1)[1]
    raw = plan.read_bytes()
    plan.write_bytes(raw + b" ")
    with pytest.raises(AssetError):
        managed.deploy(root, accounts, owner["account"], **ref, confirm=True)
    assert managed.inventory(root, accounts, owner["account"])["plans"] == []
    plan.write_bytes(raw)
    (admin.data / "accounts" / "asset-issuance" / issued["plan_id"]).unlink()
    with pytest.raises(AssetError):
        managed.deploy(root, accounts, owner["account"], **ref, confirm=True)


def test_extract_verified_result_and_reject_conflicts(site):
    accounts, _, admin, _, worker = site
    install(accounts.data_root)
    capsule = build(worker)
    record = worker.run(capsule, "result-one")
    run = record["run_id"]
    receipt = json.loads((workspace_root(worker) / "receipts" / (run + ".json")).read_bytes())
    assert receipt["state"] == "succeeded" and receipt["completed"] == receipt["total"] == 3
    assert receipt["result_sha256"] == record["result_sha256"]
    assert "result" not in receipt and "steps" not in receipt
    for bad in ("@root/capsules", "~/receipts", "~/mailbox", "../outside", str(admin.root)):
        with pytest.raises(analysis.AnalysisError):
            analysis_export.extract_results(worker, capsule, run, bad)
    with pytest.raises(analysis.AnalysisError):
        analysis_export.extract_results(admin, capsule, run, "~/data")
    result = analysis_export.extract_results(worker, capsule, run, "~/data/")
    assert set(result["files"]) == {"chart.svg", "report.txt"}
    for name, info in result["files"].items():
        assert info["path"] == "~/data/" + name
        assert (workspace_root(worker) / "data" / name).read_bytes() == record["result"][info["output"]].encode()
    with pytest.raises(analysis.AnalysisError):
        analysis_export.extract_results(worker, capsule, run, "~/data")
    issued = managed.generate(admin.root, accounts, accounts.list(only="chief")[0], "tables",
                              analysis._TABLE_VERSION, ["table.group"])
    deployed = managed.deploy(admin.root, accounts, accounts.list(only="chief")[0],
                              issued["plan_id"], issued["content_sha256"], confirm=True)
    assert deployed["skipped"] and not deployed["installed"] and deployed["network_downloads"] == 0


def test_shared_commands_are_scoped_and_never_take_host_paths(site):
    accounts, owner, admin, user, worker = site
    _, path, target = package(admin, worker)
    with TestClient(create_app(admin.root)) as client:
        def login(data):
            response = client.post("/api/auth/login", json={"account": data["account"]["username"],
                                                            "password": data["password"]})
            return {"Authorization": "Bearer " + response.raise_for_status().json()["token"]}

        def command(auth, command_id, **args):
            return client.post("/api/execute", json={"command": command_id, "args": args}, headers=auth)

        ordinary, privileged = login(user), login(owner)
        assert command(ordinary, "library.adopt", file=path).status_code == 403
        assert command(ordinary, "asset.inventory").status_code == 403
        assert command(privileged, "library.adopt", file=str(target)).status_code == 403
        assert command(privileged, "asset.generate", url="https://example.invalid").status_code == 400
        preview = command(privileged, "library.adopt", file=path).raise_for_status().json()["result"]
        outcome = command(privileged, "library.adopt", file=path, name="reviewed", sha256=preview["sha256"])
        wheel = outcome.raise_for_status().json()["result"]
        review = command(privileged, "library.review", file=wheel["file"]).raise_for_status().json()["result"]
        installed = command(privileged, "library.apply", file=wheel["file"], sha256=review["sha256"])
        assert installed.raise_for_status().json()["result"]["name"] == "reviewed"


def test_receipt_pages_validate_entries_and_follow_creation_identity(site):
    from operonsi.capsules import receipts

    accounts, _, admin, _, worker = site
    runs = [f"run_{i:032x}" for i in range(26)]
    for run in runs:
        with receipts.accepting(worker, "cap_" + "a" * 64, run, "b" * 64, "queued", 3):
            pass
    first, last = receipts.listing(worker), receipts.listing(worker, 25)
    assert first["total"] == last["total"] == 26
    assert len(first["items"]) == 25 and len(last["items"]) == 1
    rows = first["items"] + last["items"]
    assert {row["run_id"] for row in rows} == set(runs)
    assert all(receipts.read(worker, row["run_id"]) == row for row in rows)
    assert receipts.listing(admin)["items"] == []
    with pytest.raises(FileNotFoundError):
        receipts.read(admin, runs[0])
    with pytest.raises(analysis.AnalysisError):
        receipts.read(worker, "../" + runs[0])
    with pytest.raises(analysis.AnalysisError):
        receipts.listing(worker, False)
    directory = workspace_root(worker) / "receipts"
    (directory / (runs[-1] + ".json")).write_bytes(b"{}")
    broken = directory / (runs[-2] + ".json")
    broken.write_bytes((directory / (runs[0] + ".json")).read_bytes())
    page = receipts.listing(worker)
    assert page["unavailable_count"] == 2 and len(page["items"]) == 24
    for run in runs[-2:]:
        with pytest.raises(analysis.AnalysisError) as error:
            receipts.read(worker, run)
        assert error.value.code == "integrity_error"
    accounts.delete(worker.username)
    successor = accounts.create(worker.username)
    replacement = analysis.Workspace(accounts.data_root, successor["account"], root=admin.root)
    assert receipts.listing(replacement)["items"] == []
    with pytest.raises(analysis.AnalysisError):
        receipts.read(worker, runs[0])
    with pytest.raises(FileNotFoundError):
        receipts.read(replacement, runs[0])


def test_personal_record_publication_rechecks_identity_and_never_overwrites(site):
    from operonsi.capsule_operations import execute
    from src.web.v0.errors import ApiError

    accounts, _, admin, user, worker = site
    install(accounts.data_root)
    capsule = build(worker)
    record = worker.run(capsule, "save-log")
    args = {"run": record["run_id"], "capsule": capsule}

    def save(path, authorize=lambda: user["account"]):
        return execute(admin.root, accounts, user["account"], "capsule.save-record",
                       dict(args, path=path), authorize=authorize)

    for invalid in ("~/data/run.csv", "~/receipts/run.json", "@root/capsules/run.json", str(admin.root / "run.json")):
        with pytest.raises(ApiError):
            save(invalid)
    destination = workspace_root(worker) / "data/run.json"
    result = save("~/data/run.json")
    data = destination.read_bytes()
    assert json.loads(data)["record"] == record and result["sha256"] == hashlib.sha256(data).hexdigest()
    with pytest.raises(ApiError) as error:
        save("~/data/run.json")
    assert error.value.code == "output_conflict" and destination.read_bytes() == data
    checks = []

    def authorize():
        if checks:
            raise ApiError("permission_denied", status=403)
        checks.append(1)
        return user["account"]

    with pytest.raises(ApiError) as error:
        save("~/data/revoked.json", authorize)
    assert error.value.status == 403 and not destination.with_name("revoked.json").exists()
