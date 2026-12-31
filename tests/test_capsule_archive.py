"""Container checks and verified delivery for docs/protocol/capsule.md."""

import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from functools import partial
from hashlib import sha256
import io
import json
import os
import stat
import struct
import zipfile

import pytest

from operonsi import analysis, analysis_export
from operonsi.accounts import Accounts
from operonsi.capsules import exchange, frozen
from test_analysis_exchange_surfaces import _save_download, _upload, _url_cli
from test_analysis_surfaces import _group as _run_group, analysts, provisioned


PLAN = '{"example":"保持原字节\\r\\n"}'.encode()
CSV = 'id,x\r\n001,4\r\n1,2\r\n'


def _group(call):
    return _run_group(call, csv=CSV, group="id", value="x")


def _command(analyst):
    return partial(_url_cli, analyst.client, analyst.ca_file, analyst.token)


class Pipe(io.BytesIO):
    def seek(self, *args):
        raise io.UnsupportedOperation


def _archive(data=PLAN, *, names=("plan.json",), compression=zipfile.ZIP_STORED, mode=stat.S_IFREG,
             streaming=False, comment=b"", zip64=False, extra=b""):
    buf = Pipe() if streaming else io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.comment = comment
        for name in names:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (mode | 0o600) << 16
            info.compress_type = compression
            info.extra = extra
            with z.open(info, "w", force_zip64=zip64) as member:
                member.write(data)
    return buf.getvalue()


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
@pytest.mark.parametrize("streaming", [True, False])
def test_repacking_preserves_bytes(method, streaming):
    archive = _archive(compression=method, streaming=streaming, comment=b"portable")
    assert exchange.unpack(archive) == PLAN
    data = exchange.pack(exchange.unpack(archive))
    assert data == exchange.pack(PLAN)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entry, = z.infolist()
        assert entry.filename == "plan.json" and z.testzip() is None
        assert entry.compress_type == zipfile.ZIP_DEFLATED and z.read(entry) == PLAN
        assert not entry.flag_bits & 1 and stat.S_ISREG(entry.external_attr >> 16)
    item = exchange.attachment(PLAN)
    assert exchange.decode(item["content"]) == data
    assert item["sha256"] == sha256(data).hexdigest() and item["bytes"] == len(data)


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
@pytest.mark.parametrize("streaming", [True, False])
@pytest.mark.parametrize("full_directory", [True, False])
def test_zip64_members_retain_the_same_plan(monkeypatch, method, streaming, full_directory):
    # A writer need not know the plan size when it opens the member.
    with monkeypatch.context() as context:
        if full_directory:
            context.setattr(zipfile, "ZIP64_LIMIT", 1)
        data = _archive(compression=method, streaming=streaming, zip64=True,
                        extra=struct.pack("<HH3s", 0xCAFE, 3, b"tag"))
    assert (b"PK\x06\x06" in data) == full_directory
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.namelist() == ["plan.json"] and z.read("plan.json") == PLAN
    assert exchange.unpack(data) == PLAN
    assert exchange.pack(exchange.unpack(data)) == exchange.pack(PLAN)


@pytest.mark.parametrize("streaming", [True, False])
def test_zip64_inconsistent_lengths_and_directory_are_rejected(monkeypatch, streaming):
    with monkeypatch.context() as context:
        context.setattr(zipfile, "ZIP64_LIMIT", 1)
        data = _archive(streaming=streaming, zip64=True)
    extra = 30 + len(b"plan.json")
    end = data.index(b"PK\x06\x06")
    locator = data.index(b"PK\x06\x07")
    positions = [18, 22, extra, extra + 2, extra + 4, extra + 12,
                 end + 4, end + 16, end + 20, end + 24, end + 32, end + 40, end + 48,
                 locator + 4, locator + 8, locator + 16]
    if streaming:
        descriptor = data.index(b"PK\x07\x08")
        positions.extend([descriptor + 4, descriptor + 8, descriptor + 16])
    for position in positions:
        altered = bytearray(data)
        altered[position] ^= 0x80
        with pytest.raises(ValueError):
            exchange.unpack(bytes(altered))


def _reformatted(canonical):
    plan = dict(reversed(json.loads(canonical).items()))
    text = json.dumps(plan, indent=2, ensure_ascii=True).replace("\n", "\r\n")
    return ("\ufeff" + text + "\r\n").encode("utf-8")


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
@pytest.mark.parametrize("zip64", [False, True])
@pytest.mark.usefixtures("provisioned")
def test_reexport_imported_bytes_after_run(analysts, tmp_path, method, zip64, record_property):
    alice, bob = analysts
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    key = accounts.issue_mcp_key("bob", scope="analysis.import-capsule,analysis.export-capsule")["key"]
    bob.mcp_key = key
    first = _group(alice.cli)
    capsule = first["capsule_id"]
    plan = alice.cli("export-capsule", capsule=capsule)
    canonical = exchange.unpack(exchange.decode(plan["files"][exchange.NAME]["content"]))
    raw = _reformatted(canonical)
    body = _archive(raw, compression=method, streaming=True, comment=b"discarded", zip64=zip64)
    path = tmp_path / "原始.opcapsule"
    path.write_bytes(body)
    source = _command(bob)("upload", "--from", str(path), "--to", "~/capsules/")["path"]
    assert source == "~/capsules/原始.opcapsule"
    bob.cli("inspect-capsule", capsule_file=str(path), error="invalid_argument")
    assert bob.cli("inspect-capsule", source_path=source) == bob.http("inspect-capsule", source_path=source)
    assert not bob.cli("list")["capsules"]
    if method == zipfile.ZIP_STORED:
        stored = bob.cli("import-capsule", capsule=capsule, source_path=source)
    else:
        stored = bob.mcp("import_capsule", capsule=capsule, source_path=source)
    assert stored["capsule_id"] == capsule
    assert bob.http("export-capsule", capsule=capsule) == dict(plan, files={exchange.NAME: exchange.attachment(raw)})
    assert bob.cli("list")["capsules"] == [dict(stored, runs=[])]
    run = bob.cli("run", capsule=capsule)
    assert run["run_id"] != first["run_id"] and run["result"] == first["result"]
    # A second encoding of the same capsule cannot replace the first snapshot.
    _upload(bob, "bare.opcapsule", canonical, denied=True)
    encoded = _upload(bob, "canonical.opcapsule", exchange.pack(canonical))
    for item in (encoded, source):
        assert bob.http("import-capsule", capsule=capsule, source_path=item) == stored
    assert bob.cli("list")["capsules"] == [dict(stored, runs=[run["run_id"]])]
    dest = tmp_path / "重导"
    _save_download(_command(bob), dest, capsule, run["run_id"])
    assert json.loads((dest / "record.json").read_bytes())["record"] == run
    data = (dest / exchange.NAME).read_bytes()
    assert data == exchange.pack(raw) and exchange.unpack(data) == raw
    assert path.read_bytes() == body
    assert bob.mcp("export_capsule", capsule=capsule, format="operonsi")["files"] == {
        exchange.NAME: exchange.attachment(raw)}
    own = _upload(alice, path.name, body)
    alice.cli("import-capsule", capsule=capsule, source_path=own)
    assert alice.cli("export-capsule", capsule=capsule, format="operonsi")["files"] == {
        exchange.NAME: exchange.attachment(canonical)}
    record_property("plan_round_trip", json.dumps(dict(
        acceptance=False, capsule=capsule, compression=method, zip64=zip64, original=sha256(raw).hexdigest(),
        reexported=sha256(exchange.unpack(data)).hexdigest(), local=sha256(canonical).hexdigest(),
        runs=[first["run_id"], run["run_id"]], result=run["result_sha256"])))


@pytest.fixture
def external_plan(tmp_path):
    account = {"username": "receiver", "created_at": "test"}
    sender = analysis.Workspace(tmp_path, dict(account, username="sender"))
    example = analysis.discover()["example"]
    revision = sender.save(json.dumps(example["graph"]))["revision"]
    capsule = sender.build(revision, json.dumps(example["inputs"]))["capsule_id"]
    canonical = (sender.capsules / capsule / exchange.PLAN).read_bytes()
    return analysis.Workspace(tmp_path, account), capsule, canonical, _reformatted(canonical)


def test_import_publishes_both_files_or_neither(external_plan, monkeypatch):
    ws, capsule, canonical, raw = external_plan
    archive = exchange.pack(raw)
    ws.inspect_capsule(archive)
    assert not ws.capsules.exists()

    def interrupted(*args):
        assert not ws.list()["capsules"] and not (ws.capsules / capsule).exists()
        raise OSError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(analysis.Path, "rename", interrupted)
        with pytest.raises(OSError, match="interrupted"):
            ws.import_capsule(archive, capsule)
    stage, = ws.capsules.iterdir()
    assert stage.name == ".import-" + sha256(raw).hexdigest()
    assert not ws.list()["capsules"] and ws.history_state() == "empty"
    # A process can also stop between writes, leaving only a prefix of a file.
    (stage / "exchange").write_bytes(raw[:10])
    (stage / "exchange.sha256").unlink()
    ws.import_capsule(archive, capsule)
    assert list(ws.capsules.iterdir()) == [ws.capsules / capsule]
    assert (ws.capsules / capsule / exchange.PLAN).read_bytes() == canonical
    assert analysis.blob_store.referencing_files(ws.data, "0" * 64) == []
    reopened = analysis.Workspace(ws.data, {"username": ws.username, "created_at": ws.created_at})
    assert reopened.export_capsule(capsule, format="operonsi")["files"][exchange.NAME] == exchange.attachment(raw)


def test_reexport_checks_original_against_verified_plan(external_plan):
    ws, capsule, canonical, raw = external_plan
    ws.import_capsule(exchange.pack(raw), capsule)
    folder = ws.capsules / capsule
    saved, checksum = folder / "exchange", folder / "exchange.sha256"

    def rejected():
        with pytest.raises(analysis.AnalysisError) as error:
            ws.export_capsule(capsule, format="operonsi")
        assert error.value.code == "integrity_error"

    saved.write_bytes(raw + b" ")
    rejected()
    with pytest.raises(analysis.AnalysisError) as error:
        ws.import_capsule(exchange.pack(raw), capsule)
    assert error.value.code == "integrity_error" and saved.read_bytes() == raw + b" "
    saved.unlink()
    rejected()
    saved.write_bytes(raw)
    checksum.unlink()
    rejected()
    for data in (b"{}", b"\xff", b" " * ((8 << 20) + 1), canonical.replace(
            b'{"capsule_id"', b'{"capsule_id":"duplicate","capsule_id"', 1)):
        saved.write_bytes(data)
        checksum.write_bytes(sha256(data).hexdigest().encode())
        rejected()
    if os.name == "posix":
        saved.unlink()
        saved.symlink_to(folder / exchange.PLAN)
        checksum.write_bytes(sha256(canonical).hexdigest().encode())
        rejected()
    assert (folder / exchange.PLAN).read_bytes() == canonical
    rejected()


@pytest.mark.parametrize("kind", ["unknown", "conflict", "hardlink", "directory", "file"])
def test_retry_never_overwrites_unrelated_staging_files(external_plan, kind):
    ws, capsule, canonical, raw = external_plan
    stage = ws.capsules / (".import-" + sha256(raw).hexdigest())
    stage.parent.mkdir(parents=True)
    if kind != "file":
        stage.mkdir()
    path = stage if kind == "file" else stage / ("unknown" if kind == "unknown" else exchange.PLAN)
    if kind == "directory":
        path.mkdir()
    elif kind == "hardlink":
        outside = ws.base / "other"
        outside.write_bytes(canonical[:3])
        os.link(outside, path)
    else:
        path.write_bytes(b"unrelated")
    with pytest.raises(analysis.AnalysisError) as error:
        ws.import_capsule(exchange.pack(raw), capsule)
    assert error.value.code == "integrity_error" and not ws.list()["capsules"]
    if kind != "file":
        assert list(stage.iterdir()) == [path]
    if kind == "directory":
        assert path.is_dir()
    else:
        assert path.read_bytes() == (canonical[:3] if kind == "hardlink" else b"unrelated")


def test_concurrent_imports_keep_one_complete_original(external_plan):
    ws, capsule, canonical, raw = external_plan
    variants = [raw, canonical, raw + b" ", canonical + b"\r\n"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda data: ws.import_capsule(exchange.pack(data), capsule), variants))
    assert results == [results[0]] * len(variants)
    assert list(ws.capsules.iterdir()) == [ws.capsules / capsule]
    assert ws.list()["capsules"] == [dict(results[0], runs=[])]
    first = ws.export_capsule(capsule, format="operonsi")["files"][exchange.NAME]
    assert exchange.unpack(exchange.decode(first["content"])) in variants
    for data in variants:
        ws.import_capsule(exchange.pack(data), capsule)
        assert ws.export_capsule(capsule, format="operonsi")["files"][exchange.NAME] == first


def test_large_archive_preserves_original_and_rejects_bare_json(external_plan):
    ws, capsule, canonical, raw = external_plan
    original = raw.ljust((9 << 20) + 1)
    data = exchange.pack(original, 0)
    path = ws.data / "large.opcapsule"
    path.write_bytes(data)
    assert analysis_export.read_capsule_file(path) == data
    for bare in (canonical, canonical.decode(), original, original.decode(),
                 exchange.PREFIX + base64.b64encode(canonical).decode()):
        for operation in (lambda: ws.inspect_capsule(bare), lambda: ws.import_capsule(bare, capsule)):
            with pytest.raises(analysis.AnalysisError) as exc:
                operation()
            assert exc.value.code == "invalid_plan"
    assert not ws.capsules.exists()
    ws.import_capsule(data, capsule)
    packed = ws.export_capsule(capsule)["files"][exchange.NAME]
    assert exchange.unpack(exchange.decode(packed["content"])) == original
    assert (ws.capsules / capsule / exchange.PLAN).read_bytes() == canonical
    assert (ws.capsules / capsule / "exchange").read_bytes() == original


@pytest.mark.usefixtures("provisioned")
def test_large_frozen_csv_file_import_reexport_and_run(analysts, tmp_path, record_property):
    # Build a real frozen plan without running the separate small-input creation UI.
    alice, bob = analysts
    graph = analysis.discover()["example"]["graph"]
    sources = {}
    catalog = analysis._graph_catalog(graph, data=tmp_path / "data", building=True, sources=sources)
    csv = "group,value,unused\n" + ("A,2," + ("0123456789" * 1024) + "\n") * 1024
    plan = frozen.freeze(graph, {"csv": csv}, catalog, sources=sources)
    capsule = plan["capsule_id"]
    raw = analysis._encode(plan)
    assert len(csv) > 9 << 20 and len(raw) > len(csv)
    data = exchange.pack(raw, 0)
    path = tmp_path / "large.opcapsule"
    path.write_bytes(data)
    source = _command(alice)("upload", "--from", str(path), "--to", "~/capsules/")["path"]
    preview = alice.cli("inspect-capsule", source_path=source)
    assert preview["capsule_id"] == capsule and preview["input_bytes"] == len(csv)
    assert not alice.cli("list")["capsules"]
    other_source = _upload(bob, path.name, data)
    assert bob.http("inspect-capsule", source_path=other_source) == preview
    imported = alice.cli("import-capsule", source_path=source, capsule=capsule)
    assert imported == bob.http("import-capsule", source_path=other_source, capsule=capsule)
    output = tmp_path / "export"
    saved = _save_download(_command(alice), output, capsule, compression=0)
    assert saved[exchange.NAME]["bytes"] == len(data)
    assert (output / exchange.NAME).read_bytes() == path.read_bytes() == data
    packed = bob.http("export-capsule", capsule=capsule)["files"][exchange.NAME]
    assert exchange.unpack(exchange.decode(packed["content"])) == raw
    assert packed == exchange.attachment(raw, 6)
    result = alice.cli("run", capsule=capsule)
    assert result["status"] == "succeeded"
    assert result["steps"][0]["outputs"]["groups"] == [{"group": "A", "count": 1024, "sum": 2048, "mean": 2}]
    with pytest.raises(analysis.AnalysisError, match="input limits"):
        analysis.Workspace._verify_plan(capsule, plan)
    record_property("large_capsule", json.dumps(dict(
        acceptance=False, input_bytes=len(csv), plan_bytes=len(raw), archive_bytes=len(data),
        archive_sha256=sha256(data).hexdigest(), capsule_id=capsule, run_id=result["run_id"],
        compressed_bytes=packed["bytes"], result_sha256=result["result_sha256"])))


@pytest.mark.parametrize("names", [(), ("plan.json", "record.json"), ("record.json",), ("folder/", "plan.json"),
                                   ("../plan.json",), ("dir/plan.json",), ("/plan.json",),
                                   ("Plan.json",), ("plan.json/",), ("plan.json", "plan.json")])
def test_only_one_root_plan_member(names):
    if len(set(names)) != len(names):
        with pytest.warns(UserWarning):
            data = _archive(names=names)
    else:
        data = _archive(names=names)
    with pytest.raises(ValueError):
        exchange.unpack(data)


def test_refuse_inconsistent_metadata_or_payload_before_plan_parsing():
    data = exchange.pack(PLAN)
    directory = data.index(b"PK\x01\x02")
    empty = _archive(b"")
    descriptor = _archive(streaming=True)
    bad = [b"", empty, data + b"tail", data[:-1], b"prefix" + data, data + data,
           _archive(mode=stat.S_IFLNK), _archive(mode=stat.S_IFDIR), _archive(mode=stat.S_IFIFO),
           _archive(compression=zipfile.ZIP_BZIP2), _archive(compression=zipfile.ZIP_LZMA)]
    altered = bytearray(descriptor)
    altered[descriptor.index(b"PK\x07\x08") + 4] ^= 1
    bad.append(bytes(altered))
    for offset in (6, 8, 14, 18, 22, 26, 30, 39, directory + 8, directory + 10, directory + 16,
                   directory + 20, directory + 24, directory + 34, directory + 42, directory + 46,
                   len(data) - 18, len(data) - 16, len(data) - 14, len(data) - 12, len(data) - 6):
        body = bytearray(data)
        body[offset] ^= 1
        bad.append(bytes(body))
    for offset, central, fmt, value in [(6, 8, "H", 1), (6, 8, "H", 0x40), (22, 24, "I", len(PLAN) - 1),
                                        (22, 24, "I", (8 << 20) + 1), (14, 16, "I", 0)]:
        body = bytearray(data)
        struct.pack_into("<" + fmt, body, offset, value)
        struct.pack_into("<" + fmt, body, directory + central, value)
        bad.append(bytes(body))
    for payload in bad:
        with pytest.raises(ValueError):
            exchange.unpack(payload)
    with pytest.raises(ValueError):
        exchange.pack(b"")
    with pytest.raises(ValueError):
        exchange.unpack(b" " * ((9 << 20) + 1))


@pytest.mark.parametrize("length", [1, (1 << 63) + 1])
def test_zip64_consistent_but_false_length_never_drives_allocation(monkeypatch, length):
    with monkeypatch.context() as context:
        context.setattr(zipfile, "ZIP64_LIMIT", 1)
        data = bytearray(_archive(zip64=True, compression=zipfile.ZIP_DEFLATED))
    local = 30 + len(b"plan.json") + 4
    central = data.index(b"PK\x01\x02") + 46 + len(b"plan.json") + 4
    for pos in (local, central):
        assert struct.unpack_from("<Q", data, pos)[0] == len(PLAN)
        struct.pack_into("<Q", data, pos, length)
    with pytest.raises(ValueError, match="compressed plan"):
        exchange.unpack(bytes(data))


def test_bounded_directory_and_deflate(monkeypatch):
    many = _archive(names=("plan.json", "record.json"))
    fake = bytearray(many)
    struct.pack_into("<HH", fake, len(fake) - 14, 1, 1)
    bomb = bytearray(exchange.pack(b" " * (1 << 20)))
    struct.pack_into("<I", bomb, 22, 100)
    struct.pack_into("<I", bomb, bomb.index(b"PK\x01\x02") + 24, 100)
    with pytest.raises(ValueError):
        exchange.unpack(bytes(bomb))
    monkeypatch.setattr(zipfile, "ZipFile", lambda *a: pytest.fail("directory not checked first"))
    for data in (many, bytes(fake)):
        with pytest.raises(ValueError):
            exchange.unpack(data)


@pytest.mark.parametrize("payload", ["/w==\n", "!!!!", "YQ===", "YQ", "YR==", "中文", None])
def test_base64_must_be_unambiguous(payload):
    with pytest.raises(ValueError):
        exchange.decode(payload)


@pytest.mark.usefixtures("provisioned")
def test_only_verified_archives_and_separate_runs_can_be_delivered(analysts, tmp_path, record_property):
    alice, bob = analysts
    record = _group(alice.cli)
    capsule, run = record["capsule_id"], record["run_id"]
    ids = dict(capsule=capsule, run=run)
    exported = alice.cli("export-capsule", **ids, format="operonsi")
    raw = exchange.decode(exported["files"][exchange.NAME]["content"])
    plan = exchange.unpack(raw)
    folder = tmp_path / "独立导出"
    command = _command(alice)
    saved = _save_download(command, folder, capsule, run)
    assert set(saved) == {exchange.NAME, "record.json"}
    for name, item in saved.items():
        assert "content" not in item
        assert item["sha256"] == exported["files"][name]["sha256"]
    alice.cli("export-capsule", **ids, output_dir=str(folder), error="invalid_argument")
    alice.cli("export-capsule", **ids, format="json", error="invalid_argument")
    local = tmp_path / "verified"
    verified = analysis_export.save_capsule_export(exported, str(local), protected=())
    assert analysis_export.save_capsule_export(exported, str(local), protected=()) == verified
    protected = tmp_path / "data"
    with pytest.raises(analysis.AnalysisError) as invalid:
        analysis_export.save_capsule_export(exported, str(protected), protected=(protected,))
    assert invalid.value.code == "invalid_output_dir"
    file = folder / exchange.NAME
    assert file.read_bytes() == raw
    source = _upload(bob, exchange.NAME, raw)
    upper = _upload(bob, "uppercase.OPCAPSULE", raw)
    assert bob.cli("inspect-capsule", source_path=upper) == bob.cli("inspect-capsule", source_path=source)
    legacy = _upload(bob, "旧胶囊.operon", raw)
    bob.cli("inspect-capsule", source_path=legacy, error="invalid_argument")
    reference = (folder / "record.json").read_bytes()
    assert json.loads(reference)["record"] == record
    assert not bob.cli("list")["capsules"]
    preview = bob.cli("inspect-capsule", source_path=source)
    assert preview["capsule_id"] == capsule and not bob.cli("list")["capsules"]
    personal = Accounts.workspace_directory(tmp_path / "data", "bob")
    bad = personal / "capsules/损坏.opcapsule"
    address = "~/capsules/" + bad.name
    altered = json.loads(plan)
    altered["files"]["graph.json"] += " "
    for data in [reference, plan, exchange.pack(reference), exchange.pack(b"\xff"),
                 exchange.pack(analysis._encode(altered)), _archive(plan, names=("plan.json", "record.json"))]:
        _upload(bob, bad.name, data, denied=True)
        assert not bad.exists()
        # A file corrupted after publication must still fail on inspection and import.
        bad.write_bytes(data)
        bob.cli("inspect-capsule", source_path=address, error="invalid_plan")
        bob.cli("import-capsule", source_path=address, capsule=capsule, error="invalid_plan")
        bob.http("inspect-capsule", source_path=address, error="invalid_plan")
        bad.unlink()
    if os.name == "posix":
        link = personal / "capsules/link.opcapsule"
        link.symlink_to(file)
        bob.cli("inspect-capsule", source_path="~/capsules/link.opcapsule", error="permission_denied")
    assert not bob.cli("list")["capsules"]
    bob.cli("import-capsule", source_path=source, capsule="cap_" + "0" * 64, error="capsule_changed")
    imported = bob.cli("import-capsule", source_path=source, capsule=capsule)
    assert imported == {"capsule_id": capsule, "revision": record["revision"]}
    assert bob.cli("list") == dict(graphs=[], capsules=[dict(imported, runs=[])])
    assert bob.cli("jobs", expanded=True) == {"jobs": []}
    other = bob.cli("run", capsule=capsule)
    assert other["run_id"] != run and other["result"] == record["result"] and not other.get("reused_steps")
    ref = _upload(bob, "record.json", reference, directory="~/data/")
    report = bob.cli("compare", capsule=capsule, run=other["run_id"], source_path=ref)
    assert report["match"] and not report["reference_authenticated"]
    assert file.read_bytes() == raw and (folder / "record.json").read_bytes() == reference
    assert bob.cli("export-capsule", capsule=capsule, format="operonsi")["files"] == {exchange.NAME: exported["files"][exchange.NAME]}
    assert bob.cli("import-capsule", source_path=source, capsule=capsule) == imported
    assert bob.cli("list")["capsules"] == [dict(imported, runs=[other["run_id"]])]
    file.write_bytes(b"different")
    conflict = command("download", "--from", saved[exchange.NAME]["path"], "--to", str(file), reject=True)
    assert json.loads(conflict)["error"]["code"] == "client_error"
    (local / exchange.NAME).write_bytes(b"different")
    with pytest.raises(analysis.AnalysisError) as rejected:
        analysis_export.save_capsule_export(exported, str(local), protected=())
    assert rejected.value.code == "output_conflict"
    assert (local / exchange.NAME).read_bytes() == b"different"
    assert (local / "record.json").read_bytes() == reference
    assert file.read_bytes() == b"different" and (folder / "record.json").read_bytes() == reference
    record_property("capsule_exchange", json.dumps(dict(acceptance=False, capsule=capsule,
                    files=saved, plan=sha256(plan).hexdigest(), comparison=report)))


@pytest.mark.usefixtures("provisioned")
def test_reject_mismatched_delivery_before_writing(analysts, tmp_path):
    alice, _ = analysts
    original = _group(alice.cli)
    bundle = alice.cli("export-capsule", capsule=original["capsule_id"], run=original["run_id"], format="operonsi")
    dest = tmp_path / "bad"
    for name, key, value in [(exchange.NAME, "media_type", "application/json"), (exchange.NAME, "encoding", "hex"),
                             (exchange.NAME, "sha256", "a" * 64), (exchange.NAME, "bytes", True),
                             (exchange.NAME, "bytes", 2**63), ("record.json", "bytes", 0),
                             (None, "run_id", "run_" + "0" * 32), (None, "capsule_id", "cap_" + "0" * 64),
                             (None, "revision", "b" * 64), ("files", "../rejected", {})]:
        bad = deepcopy(bundle)
        if name in (exchange.NAME, "record.json"):
            bad["files"][name][key] = value
        elif name:
            bad[name][key] = value
        else:
            bad[key] = value
        with pytest.raises(analysis.AnalysisError) as failure:
            analysis_export.save_capsule_export(bad, str(dest), protected=())
        assert failure.value.code == "integrity_error" and not dest.exists()


def test_large_binary_and_uri_streams_read_to_eof_with_short_reads():
    class ShortReads(io.BytesIO):
        def read(self, n=-1):
            assert 0 < n <= 1 << 20
            return super().read(min(n, 16383))

    raw = PLAN.ljust((9 << 20) + 1)
    data = exchange.pack(raw, 0)
    uri = exchange.PREFIX + base64.b64encode(data).decode()
    assert exchange.read_stream(ShortReads(data)) == data
    assert exchange.read_stream(ShortReads(uri.encode())) == uri
    assert exchange.read_stream(io.StringIO(uri)) == uri
    assert exchange.decode(uri[len(exchange.PREFIX):]) == data
    for value in (PLAN, raw, b"", b" "):
        with pytest.raises(ValueError):
            exchange.read_stream(ShortReads(value))
    for claimed in (0, 1, 2**63):
        with pytest.raises(ValueError):
            exchange.read_bytes(ShortReads(PLAN), expected=claimed)
    with pytest.raises(ValueError):
        exchange.decode("AAAA" * (exchange._CHUNK // 4 - 1) + "YQ==AAAA")


@pytest.mark.usefixtures("provisioned")
def test_binary_and_uri_stdin_are_retired_and_uploaded_archive_is_verified(analysts, tmp_path):
    alice, _ = analysts
    first = _group(alice.http)
    capsule = first["capsule_id"]
    source = alice.http("export-capsule", capsule=capsule, format="operonsi")
    data = exchange.decode(source["files"][exchange.NAME]["content"])
    command = _command(alice)
    path = tmp_path / "a.opcapsule"
    path.write_bytes(data)
    for raw in (data, (exchange.PREFIX + source["files"][exchange.NAME]["content"]).encode()):
        for extra in ((), ("--capsule-file", str(path))):
            err = command("analysis", "inspect-capsule", "--plan-stdin", *extra, stdin=raw, reject=True)
            assert b"usage:" in err
    uploaded = command("upload", "--from", str(path), "--to", "~/capsules/")
    result = command("analysis", "inspect-capsule", "--source-path", uploaded["path"])
    assert result == alice.http("preview", capsule=capsule, expanded=True)
