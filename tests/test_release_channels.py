"""Check Studio and operator delivery independently, per docs/protocol/operator-library.md."""

from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from scripts import build_matrix_library, build_official_library
from scripts import library_delivery, stage_library_set
from scripts.build_operator_runtime import SHA256
from scripts.release_proxy import publish_release as publisher
from scripts.verify_operator_assets import operators


TAG = "studio-v1.1.1"
APP = "operonsi_studio-1.1.1-py3-none-any.whl"
LIBRARY = "operonsi_library-operonsi-matrix-1.3.2-py3-none-any.whl"
PORTABLE = "operonsi-1.1.1-portable-windows-x86_64.zip"
UPDATE = "operonsi-1.1.1-update-from-1.1.0-windows-x86_64.zip"


def archive(name, data=b"payload"):
    out = BytesIO()
    with ZipFile(out, "w") as zipped:
        zipped.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize("unexpected", [
    LIBRARY, "operonsi_table_library-1.4.2-py3-none-any.whl",
    "operonsi-1.1.1-operator-libraries-24.zip", "operonsi-1.1.1-trees-31.zip",
])
def test_mixed_batch_fails_before_any_write(tmp_path, unexpected):
    (tmp_path / APP).write_bytes(archive("operonsi/entry.py"))
    (tmp_path / unexpected).write_bytes(b"excluded")
    client = SimpleNamespace(repo="test", get=lambda path: ({"tag_name": TAG}, {}))
    args = SimpleNamespace(assets=[str(tmp_path)], release_id=11, tag=TAG)
    for action in (publisher.command_publish, publisher.command_upload):
        with pytest.raises(publisher.ConfigError, match="operator-libraries"):
            action(client, args)


@pytest.mark.parametrize("tag", ["operator-libraries", "library-v1.1.1", "operator-libraries-1.1"])
def test_generic_publisher_cannot_edit_or_fork_the_channel(tag):
    with pytest.raises(publisher.ConfigError, match="library_delivery"):
        publisher.command_create(None, SimpleNamespace(tag=tag))
    client = SimpleNamespace(repo="test", get=lambda path: ({"tag_name": tag}, {}))
    with pytest.raises(publisher.ConfigError, match="library_delivery"):
        publisher.command_delete_release(client, SimpleNamespace(yes=True, release_id=11))


def test_existing_studio_release_is_checked_before_appending(tmp_path):
    (tmp_path / APP).write_bytes(archive("operonsi/entry.py"))
    args = SimpleNamespace(assets=[str(tmp_path)], release_id=11)
    release = dict(tag_name=TAG, assets=[dict(name=LIBRARY)])
    client = SimpleNamespace(repo="test", get=lambda path: (release, {}))
    with pytest.raises(publisher.ConfigError, match="operator-libraries"):
        publisher.command_upload(client, args)
    release["assets"] = [dict(name=APP, size=(tmp_path / APP).stat().st_size), dict(name=PORTABLE)]
    client.assets = lambda _: release["assets"]
    assert publisher.command_check(client, args) == 1


def test_application_payload_is_read_before_upload(tmp_path):
    portable = tmp_path / PORTABLE
    for raw in (b"corrupt", archive("bundled/other.zip", archive(LIBRARY))):
        portable.write_bytes(raw)
        with pytest.raises(publisher.ConfigError):
            publisher.check_batch(TAG, [portable])
    for name in (PORTABLE.replace("windows", "linux"), UPDATE.replace(".zip", ".tar.gz")):
        with pytest.raises(publisher.ConfigError):
            publisher.check_channel(TAG, [name])


def test_studio_checks_the_contents_and_the_manifest(tmp_path):
    paths = [tmp_path / name for name in (APP, PORTABLE, UPDATE, "SHA256SUMS.txt")]
    for member in ["operonsi/entry.py", "samples/trees_31.opcapsule", "sub/" + LIBRARY, "lib/library.json"]:
        inner = archive(member)
        paths[0].write_bytes(archive("operonsi/entry.py"))
        paths[1].write_bytes(archive("app.py"))
        paths[2].write_bytes(archive("update-from-1.1.0/" + PORTABLE, inner))
        paths[3].write_text("a" * 64 + "  update-from-1.1.0/" + PORTABLE + "\n", encoding="ascii")
        if member == "operonsi/entry.py":
            publisher.check_batch(TAG, paths)
        else:
            with pytest.raises(publisher.ConfigError, match="archive contains"):
                publisher.check_batch(TAG, paths)
    paths[3].write_text("b" * 64 + "  " + LIBRARY + "\n", encoding="ascii")
    with pytest.raises(publisher.ConfigError, match="operator-libraries"):
        publisher.check_batch(TAG, [paths[3]])


def test_independent_update_retains_previous_and_requires_measurements(tmp_path):
    old = build_official_library.build(tmp_path / "previous")
    before = {old.name: sha256(old.read_bytes()).hexdigest()}
    pin = "b" * 64
    selected = build_matrix_library.LIBRARY["name"]
    stage = stage_library_set._stage_updates
    out = tmp_path / "review"
    report = stage(old.parent, pin, out, before, selected, None)
    assert report["retained"] == before and (out / old.name).read_bytes() == old.read_bytes()
    assert len(report["wheels"]) == 2 and not report["release_ready"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(report, out)
    with pytest.raises(ValueError, match="unpublished"):
        stage(old.parent, pin, tmp_path / "bad", before, build_official_library.LIBRARY["name"], None)
    with pytest.raises(ValueError, match="unpublished"):
        stage(old.parent, pin, tmp_path / "bad", before, "tables", None)
    wheel, = report["regrouped"]
    rows = [dict(identity=[meta["library_id"], meta["library_version"], meta["operator_id"]],
                 wheel=wheel, wheel_sha256="0" * 64, files={}) for meta, _ in operators(out / wheel)]
    for system, message in [("win32", "platform"), ("linux", "different wheel")]:
        (tmp_path / "linux.json").write_text(json.dumps(dict(platform=system, runtime_sha256=SHA256,
                                                            results=rows)), encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            stage(old.parent, pin, tmp_path / "bad", before, selected, tmp_path)
        assert not (tmp_path / "bad").exists()


def test_publication_checks_acquisition_on_both_systems(tmp_path, monkeypatch):
    from scripts import library_maintenance

    wheel = build_matrix_library.build(tmp_path)
    expected = stage_library_set.inventory(tmp_path)
    report = dict(acquisition="managed-download", operators=len(expected), wheels=1, system="linux")
    linux, win32 = tmp_path / "linux.json", tmp_path / "win32.json"
    linux.write_text(json.dumps(report), encoding="utf-8")
    win32.write_text(json.dumps(dict(report, system="win32")), encoding="utf-8")
    check = library_delivery.verify_asset_reports
    with pytest.raises(ValueError, match="both Windows and Linux"):
        check(tmp_path, [])
    linux.write_text(json.dumps(dict(report, initially_empty=False, urls=[])), encoding="utf-8")
    with pytest.raises(ValueError, match="download probes"):
        check(tmp_path, [linux, win32])
    checked = []

    def record(value, inventory):
        assert inventory == expected and {row["wheel"] for row in inventory.values()} == {wheel.name}
        checked.append(value["system"])

    monkeypatch.setattr(library_maintenance, "_assets", record)
    linux.write_text(json.dumps(report), encoding="utf-8")
    check(tmp_path, [linux, win32])
    assert checked == ["linux", "win32"]
    with pytest.raises(ValueError, match="platform"):
        check(tmp_path, [linux, linux])
    win32.write_text(json.dumps(dict(report, system="win32", operators=1)), encoding="utf-8")
    with pytest.raises(ValueError, match="inventory"):
        check(tmp_path, [linux, win32])
