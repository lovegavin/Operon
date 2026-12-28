"""Container checks and verified delivery for docs/protocol/capsule.md."""

import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
import stat
import struct
import zipfile

import pytest

from operon import analysis, analysis_export, mcp_server
from operon.accounts import Accounts
from operon.capsules import exchange
from test_analysis_json_stdin import _pipe
from test_analysis_stdio_live import live_root
from test_analysis_surfaces import analysts, provisioned


PLAN = '{"example":"保持原字节\\r\\n"}'.encode()
CSV = 'id,x\r\n001,4\r\n1,2\r\n'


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
def test_zip64_members_retain_the_same_bounded_plan(monkeypatch, method, streaming, full_directory):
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
    bob.server = mcp_server.build_server(tmp_path, key)
    first = alice.cli("group", csv=CSV, group="id", value="x")
    capsule = first["capsule_id"]
    plan = alice.cli("export-capsule", capsule=capsule)
    canonical = plan["files"]["plan.json"]["content"].encode()
    raw = _reformatted(canonical)
    body = _archive(raw, compression=method, streaming=True, comment=b"discarded", zip64=zip64)
    path = tmp_path / "原始.opcapsule"
    path.write_bytes(body)
    uri = exchange.PREFIX + base64.b64encode(body).decode()
    assert bob.cli("inspect-capsule", capsule_file=str(path)) == bob.http("inspect-capsule", plan=uri)
    assert not bob.cli("list")["capsules"]
    if method == zipfile.ZIP_STORED:
        stored = bob.cli("import-capsule", capsule=capsule, capsule_file=str(path))
    else:
        stored = bob.mcp("import_capsule", capsule=capsule, plan=uri)
    assert stored["capsule_id"] == capsule
    assert bob.http("export-capsule", capsule=capsule) == plan
    assert bob.cli("list")["capsules"] == [dict(stored, runs=[])]
    run = bob.cli("run", capsule=capsule)
    assert run["run_id"] != first["run_id"] and run["result"] == first["result"]
    # A second encoding of the same capsule cannot replace the first snapshot.
    for text in (canonical.decode(), exchange.PREFIX + exchange.attachment(canonical)["content"], uri):
        assert bob.http("import-capsule", capsule=capsule, plan=text) == stored
    assert bob.cli("list")["capsules"] == [dict(stored, runs=[run["run_id"]])]
    dest = tmp_path / "重导"
    bob.cli("export-capsule", capsule=capsule, run=run["run_id"], output_dir=str(dest))
    assert json.loads((dest / "record.json").read_bytes())["record"] == run
    data = (dest / exchange.NAME).read_bytes()
    assert data == exchange.pack(raw) and exchange.unpack(data) == raw
    assert path.read_bytes() == body
    assert bob.mcp("export_capsule", capsule=capsule, format="operon")["files"] == {
        exchange.NAME: exchange.attachment(raw)}
    alice.cli("import-capsule", capsule=capsule, capsule_file=str(path))
    assert alice.cli("export-capsule", capsule=capsule, format="operon")["files"] == {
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
    assert reopened.export_capsule(capsule, format="operon")["files"][exchange.NAME] == exchange.attachment(raw)


def test_reexport_checks_original_against_verified_plan(external_plan):
    ws, capsule, canonical, raw = external_plan
    ws.import_capsule(exchange.pack(raw), capsule)
    folder = ws.capsules / capsule
    saved, checksum = folder / "exchange", folder / "exchange.sha256"

    def rejected():
        with pytest.raises(analysis.AnalysisError) as error:
            ws.export_capsule(capsule, format="operon")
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
    for data in (b"{}", b"\xff", b" " * (exchange.MAX_PLAN + 1), canonical.replace(
            b'{"capsule_id"', b'{"capsule_id":"duplicate","capsule_id"', 1)):
        saved.write_bytes(data)
        checksum.write_bytes(sha256(data).hexdigest().encode())
        rejected()
    if os.name == "posix":
        saved.unlink()
        saved.symlink_to(folder / exchange.PLAN)
        checksum.write_bytes(sha256(canonical).hexdigest().encode())
        rejected()
    assert ws.export_capsule(capsule)["files"][exchange.PLAN]["content"].encode() == canonical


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
    first = ws.export_capsule(capsule, format="operon")["files"][exchange.NAME]
    assert exchange.unpack(exchange.decode(first["content"])) in variants
    for data in variants:
        ws.import_capsule(exchange.pack(data), capsule)
        assert ws.export_capsule(capsule, format="operon")["files"][exchange.NAME] == first


def test_archive_at_plan_size_limit_keeps_original_but_plain_json_stays_canonical(external_plan):
    ws, capsule, canonical, raw = external_plan
    original = raw.ljust(exchange.MAX_PLAN)
    ws.import_capsule(exchange.pack(original), capsule)
    packed = ws.export_capsule(capsule, format="operon")["files"][exchange.NAME]
    assert exchange.unpack(exchange.decode(packed["content"])) == original
    other = analysis.Workspace(ws.data, {"username": "json", "created_at": "test"})
    other.import_capsule(original.decode(), capsule)
    assert other.export_capsule(capsule, format="operon")["files"][exchange.NAME] == exchange.attachment(canonical)
    assert list((other.capsules / capsule).iterdir()) == [other.capsules / capsule / exchange.PLAN]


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
                                        (22, 24, "I", exchange.MAX_PLAN + 1), (14, 16, "I", 0)]:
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
        exchange.pack(b" " * (exchange.MAX_PLAN + 1))
    assert len(exchange.unpack(exchange.pack(b"0" * exchange.MAX_PLAN))) == exchange.MAX_PLAN
    with pytest.raises(ValueError):
        exchange.unpack(b" " * (exchange.MAX_ARCHIVE + 1))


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
    record = alice.cli("group", csv=CSV, group="id", value="x")
    capsule, run = record["capsule_id"], record["run_id"]
    ids = dict(capsule=capsule, run=run)
    exported = alice.cli("export-capsule", **ids, format="operon")
    raw = exchange.decode(exported["files"][exchange.NAME]["content"])
    plan = exchange.unpack(raw)
    folder = tmp_path / "独立导出"
    dest = dict(output_dir=str(folder))
    saved = alice.cli("export-capsule", **ids, **dest)
    assert set(saved["files"]) == {exchange.NAME, "record.json"}
    assert all("content" not in item for item in saved["files"].values())
    for name, item in saved["files"].items():
        data = (folder / name).read_bytes()
        assert sha256(data).hexdigest() == item["sha256"] and len(data) == item["bytes"]
    assert alice.cli("export-capsule", **ids, format="operon", **dest) == saved
    alice.cli("export-capsule", **ids, format="json", **dest, error="invalid_argument")
    alice.cli("export-capsule", **ids, output_dir=str(tmp_path / "data"), error="invalid_output_dir")
    file = folder / exchange.NAME
    assert file.read_bytes() == raw
    upper_case_file = folder / "capsule.OPCAPSULE"
    upper_case_file.write_bytes(raw)
    assert bob.cli("inspect-capsule", capsule_file=str(upper_case_file)) == bob.cli(
        "inspect-capsule", capsule_file=str(file))
    legacy_suffix_file = folder / "旧胶囊.operon"
    legacy_suffix_file.write_bytes(raw)
    bob.cli("inspect-capsule", capsule_file=str(legacy_suffix_file), error="invalid_plan")
    reference = (folder / "record.json").read_bytes()
    assert json.loads(reference)["record"] == record
    assert not bob.cli("list")["capsules"]
    preview = bob.cli("inspect-capsule", capsule_file=str(file))
    assert preview["capsule_id"] == capsule and not bob.cli("list")["capsules"]
    bad = folder / "损坏.opcapsule"
    altered = json.loads(plan)
    altered["files"]["graph.json"] += " "
    for data in [reference, plan, exchange.pack(reference), exchange.pack(b"\xff"),
                 exchange.pack(analysis._encode(altered)), _archive(plan, names=("plan.json", "record.json"))]:
        bad.write_bytes(data)
        bob.cli("inspect-capsule", capsule_file=str(bad), error="invalid_plan")
        bob.cli("import-capsule", capsule_file=str(bad), capsule=capsule, error="invalid_plan")
        uri = exchange.PREFIX + base64.b64encode(data).decode()
        bob.http("inspect-capsule", plan=uri, error="invalid_plan")
    if os.name == "posix":
        link = folder / "link.opcapsule"
        link.symlink_to(file)
        bob.cli("inspect-capsule", capsule_file=str(link), error="invalid_plan")
    assert not bob.cli("list")["capsules"]
    bob.cli("import-capsule", capsule_file=str(file), capsule="cap_" + "0" * 64, error="capsule_changed")
    imported = bob.cli("import-capsule", capsule_file=str(file), capsule=capsule)
    assert imported == {"capsule_id": capsule, "revision": record["revision"]}
    assert bob.cli("list") == dict(graphs=[], capsules=[dict(imported, runs=[])])
    assert bob.cli("jobs", expanded=True) == {"jobs": []}
    other = bob.cli("run", capsule=capsule)
    assert other["run_id"] != run and other["result"] == record["result"] and not other.get("reused_steps")
    report = bob.cli("compare", capsule=capsule, run=other["run_id"], reference=reference.decode())
    assert report["match"] and not report["reference_authenticated"]
    assert file.read_bytes() == raw and (folder / "record.json").read_bytes() == reference
    assert bob.cli("export-capsule", capsule=capsule, format="operon")["files"] == {exchange.NAME: exported["files"][exchange.NAME]}
    assert bob.cli("import-capsule", capsule_file=str(file), capsule=capsule) == imported
    assert bob.cli("list")["capsules"] == [dict(imported, runs=[other["run_id"]])]
    file.write_bytes(b"different")
    alice.cli("export-capsule", **ids, **dest, error="output_conflict")
    assert file.read_bytes() == b"different" and (folder / "record.json").read_bytes() == reference
    record_property("capsule_exchange", json.dumps(dict(acceptance=False, capsule=capsule,
                    files=saved["files"], plan=sha256(plan).hexdigest(), comparison=report)))


@pytest.mark.usefixtures("provisioned")
def test_reject_mismatched_delivery_before_writing(analysts, tmp_path):
    alice, _ = analysts
    original = alice.cli("group", csv=CSV, group="id", value="x")
    bundle = alice.cli("export-capsule", capsule=original["capsule_id"], run=original["run_id"], format="operon")
    dest = tmp_path / "bad"
    for name, key, value in [(exchange.NAME, "media_type", "application/json"), (exchange.NAME, "encoding", "hex"),
                             (exchange.NAME, "sha256", "a" * 64), ("record.json", "bytes", 0),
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


def test_stream_limits_depend_on_representation():
    for prefix, limit in [(b"PK", exchange.MAX_ARCHIVE), (b"{", exchange.MAX_PLAN),
                          (exchange.PREFIX.encode(), len(exchange.PREFIX) + exchange.MAX_ENCODED)]:
        full = prefix.ljust(limit)
        assert exchange.read_stream(io.BytesIO(full)) == (full if prefix == b"PK" else full.decode())
        stream = io.BytesIO(full + b"extra")
        with pytest.raises(ValueError):
            exchange.read_stream(stream)
        assert stream.tell() == limit + 1


@pytest.mark.usefixtures("provisioned")
def test_binary_stdin_uses_same_verifier(live_root, tmp_path):
    _, base, _, api = live_root
    first = api("group", csv=CSV, group="id", value="x")
    capsule = first["capsule_id"]
    source = api("export-capsule", capsule=capsule, format="operon")
    data = exchange.decode(source["files"][exchange.NAME]["content"])
    for raw in (data, (exchange.PREFIX + source["files"][exchange.NAME]["content"]).encode()):
        result = _pipe(base, "inspect-capsule", "--plan-stdin", data=raw)
        assert result.returncode == 0 and json.loads(result.stdout) == api("preview", capsule=capsule, expanded=True)
    refused = _pipe(base, "inspect-capsule", "--plan-stdin", "--capsule-file", str(tmp_path / "a.opcapsule"), data=data)
    assert refused.returncode != 0 and b"usage:" in refused.stderr
