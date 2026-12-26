"""Container checks and verified delivery for docs/protocol/capsule.md."""

import base64
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
import stat
import struct
import zipfile

import pytest

from operon import analysis, analysis_export
from operon.capsules import exchange
from test_analysis_json_stdin import _pipe
from test_analysis_stdio_live import live_root
from test_analysis_surfaces import analysts


PLAN = '{"example":"保持原字节\\r\\n"}'.encode()
CSV = 'id,x\r\n001,4\r\n1,2\r\n'


class Pipe(io.BytesIO):
    def seek(self, *args):
        raise io.UnsupportedOperation


def _archive(data=PLAN, *, names=("plan.json",), compression=zipfile.ZIP_STORED, mode=stat.S_IFREG,
             streaming=False, comment=b""):
    buf = Pipe() if streaming else io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.comment = comment
        for name in names:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (mode | 0o600) << 16
            z.writestr(info, data, compress_type=compression)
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
    reference = (folder / "record.json").read_bytes()
    assert json.loads(reference)["record"] == record
    assert not bob.cli("list")["capsules"]
    preview = bob.cli("inspect-capsule", capsule_file=str(file))
    assert preview["capsule_id"] == capsule and not bob.cli("list")["capsules"]
    bad = folder / "损坏.operon"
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
        link = folder / "link.operon"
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


def test_binary_stdin_uses_same_verifier(live_root, tmp_path):
    _, base, _, api = live_root
    first = api("group", csv=CSV, group="id", value="x")
    capsule = first["capsule_id"]
    source = api("export-capsule", capsule=capsule, format="operon")
    data = exchange.decode(source["files"][exchange.NAME]["content"])
    for raw in (data, (exchange.PREFIX + source["files"][exchange.NAME]["content"]).encode()):
        result = _pipe(base, "inspect-capsule", "--plan-stdin", data=raw)
        assert result.returncode == 0 and json.loads(result.stdout) == api("preview", capsule=capsule, expanded=True)
    refused = _pipe(base, "inspect-capsule", "--plan-stdin", "--capsule-file", str(tmp_path / "a.operon"), data=data)
    assert refused.returncode != 0 and b"usage:" in refused.stderr
