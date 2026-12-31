"""Cumulative wheel staging checks for docs/protocol/operator-library.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries import official
from operonsi.libraries.manifest import operator_entries
from operonsi.libraries.package import file_sha256, read_library_wheel
from scripts import library_channel as channel
from scripts import library_delivery as delivery
from scripts import stage_library_set as release
from scripts.build_windows_setup import TABLE_WHEEL


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    if supplied := os.getenv("OPERONSI_RELEASED_WHEELS"):
        folder, pin = Path(supplied), os.environ["OPERONSI_RELEASED_MANIFEST_SHA256"]
        if pin not in {release.ANCHOR_PIN, release.ARCHIVE_PIN}:
            return folder, pin
        expected = release.SOURCE_UPGRADES if pin == release.ANCHOR_PIN else release.SOURCE_UPGRADES.values()
        assert release._prior(folder, pin).keys() == set(expected)
        if pin == release.ANCHOR_PIN:
            with pytest.raises(ValueError, match="read-only"):
                release.stage(folder, pin, tmp_path_factory.mktemp("archive") / "rebuild")
    folder = tmp_path_factory.mktemp("baseline")
    grouped = {"operonsi-" + k for members in release.GROUPS.values() for k in members}
    for builder in release.BUILDERS:
        if builder.LIBRARY["name"] not in grouped:
            builder.build(folder)
    checks = folder / "SHA256SUMS.txt"
    checks.write_bytes("".join(f"{file_sha256(f)}  {f.name}\n" for f in sorted(folder.glob("*.whl"))).encode())
    return folder, file_sha256(checks)


def test_cumulative_preview(baseline, tmp_path, record_property):
    released, pin = baseline
    out = tmp_path / "candidates"
    report = release.stage(released, pin, out)
    assert not report["make_latest"] and not report["published"] and not report["release_ready"]
    assert not report["acceptance"] and json.loads((out / "inventory.json").read_bytes()) == report
    assert not report["superseded"] and len(report["retained"]) == 9
    assert TABLE_WHEEL not in report["wheels"]
    assert all(name.startswith("operonsi_library-operonsi-") for name in report["wheels"])
    assert len(report["wheels"]) == 11 and not report["deferred"] and report["operator_plans"] == 119
    assert set(report["wheels"]) == {p.name for p in out.glob("*.whl")}
    assert set(p.name for p in out.iterdir()) == set(report["wheels"]) | {"inventory.json", "SHA256SUMS.txt", "form-info.json"}
    from operonsi import _form_info

    snapshot = out / "form-info.json"
    info = json.loads(snapshot.read_bytes())
    assert info["active"] == _form_info.catalog()
    assert info["retired"] == getattr(_form_info, "retired", dict)()
    assert info["sha256"] == file_sha256(release.check_docs.ROOT / info["source"])
    assert report["form_info"]["sha256"] == file_sha256(snapshot)
    for line in (out / "SHA256SUMS.txt").read_text().splitlines():
        digest, name = line.split("  ")
        assert file_sha256(out / name) == digest
    for name, digest in report["retained"].items():
        assert digest == file_sha256(released / name) == report["wheels"][name]
        assert (released / name).read_bytes() == (out / name).read_bytes()
    components = {m.LIBRARY["name"]: m for m in release.BUILDERS}
    originals = {}
    for group in release._plan(report["wheels"]).values():
        for module in group:
            package = read_library_wheel(module.build(tmp_path / "originals"))
            for meta, entry, _ in operator_entries(package["manifest"], package["files"]):
                key = meta["library_id"], meta["library_version"], meta["operator_id"]
                originals[key] = (meta, package["files"][entry], validation.companions(package["files"], entry),
                                  package["digest"])
    assert len(components) == 23 and len(originals) == 38
    counts = {}
    for filename, mapping in report["regrouped"].items():
        package = read_library_wheel(out / filename)
        assert package["digest"] == report["wheels"][filename]
        assert package["version"] == release.CANDIDATE
        counts[package["name"]] = len(mapping)
        files = package["files"]
        for row, (meta, entry, _) in zip(mapping, operator_entries(package["manifest"], files), strict=True):
            old, body, previous, digest = originals.pop(tuple(row["component"]))
            assert not row["fresh_execution"] and digest == row["component_sha256"]
            key = meta["library_id"], meta["library_version"], meta["operator_id"]
            assert tuple(row["candidate"]) == key and not interpreter.has_approved_identity(key)
            assert meta == dict(old, library_id=key[0], library_version=key[1])
            assert files[entry] == body and sha256(body).hexdigest() == row["source_sha256"]
            parts = validation.companions(files, entry)
            assert parts["asset-plan.json"] == previous["asset-plan.json"]
            assert parts["operator.md"].split(b"\n", 1)[1] == previous["operator.md"].split(b"\n", 1)[1]
            assert json.loads(parts["validation.json"])["cases"] == json.loads(previous["validation.json"])["cases"]
            validation.check_files(key, (meta, body.decode()), parts)
    assert not originals
    assert counts == {"operonsi-analysis": 22, "operonsi-modeling": 16}
    with pytest.raises(FileExistsError):
        release.stage(released, pin, out)
    record_property("inventory", json.dumps(report, sort_keys=True))


def test_previous_wheels_cannot_be_lost_or_rebound(baseline):
    previous = release._prior(*baseline)
    with pytest.raises(ValueError, match="complete build"):
        release._plan(set(previous) - {next(iter(previous))})
    with pytest.raises(ValueError, match="already published"):
        release._plan(set(previous) | {release._wheel(release.BUILDERS[-1])})


@pytest.mark.parametrize("foreign", [
    TABLE_WHEEL, release.wheel_filename("tables", "1.4.2"),
    release.wheel_filename("operonsi-tables", "1.4.2"),
    release.wheel_filename("sample", "1.0.0"),
    release.wheel_filename("operonsi-other", release.CANDIDATE),
])
def test_unofficial_wheel_cannot_join_a_pinned_batch(baseline, tmp_path, foreign):
    folder, _ = baseline
    source, out = tmp_path / "previous", tmp_path / "out"
    shutil.copytree(folder, source)
    extra = source / foreign
    extra.write_bytes(b"not an official package")
    sums = source / delivery.SUMS
    sums.write_bytes(sums.read_bytes() + f"{file_sha256(extra)}  {foreign}\n".encode())
    pin = file_sha256(sums)
    with pytest.raises(ValueError, match="official package"):
        release.stage(source, pin, out)
    with pytest.raises(ValueError, match="official package"):
        release.require_current(pin, {foreign})
    assert not out.exists()


def test_pinned_release_is_verified_before_staging(baseline, tmp_path):
    folder, pin = baseline
    source = tmp_path / "previous"
    source.mkdir()
    for p in [folder / "SHA256SUMS.txt", *folder.glob("*.whl")]:
        shutil.copyfile(p, source / p.name)
    output = tmp_path / "partial"
    with pytest.raises(ValueError, match="supplied digest"):
        release.stage(source, "0" * 64, output)
    wheel = next(source.glob("*.whl"))
    wheel.write_bytes(b"bad")
    with pytest.raises(ValueError, match="changed previous wheel"):
        release.stage(source, pin, output)
    assert not output.exists()


@pytest.mark.parametrize("first", sorted(release.GROUPS))
def test_add_one_library_at_a_time(baseline, tmp_path, first, record_property):
    second, = release.GROUPS.keys() - {first}
    start, finish = tmp_path / "start", tmp_path / "finish"
    one = release.stage(*baseline, start, add=first)
    assert len(one["retained"]) + len(one["superseded"]) == 9 and len(one["wheels"]) == 10
    assert one["operator_plans"] == (103 if first == "operonsi-analysis" else 97)
    assert one["deferred"] == [second]
    assert set(one["regrouped"]) == {release.wheel_filename(first, release.CANDIDATE)}
    pin = file_sha256(start / "SHA256SUMS.txt")
    with pytest.raises(ValueError, match="candidate cannot be published"):
        release.require_current(pin, one["wheels"])
    with pytest.raises(ValueError, match="new, known"):
        release.stage(start, pin, finish, add=first)
    with pytest.raises(ValueError, match="new, known"):
        release.stage(start, pin, finish, add="operonsi-alignment")
    assert not finish.exists()
    two = release.stage(start, pin, finish, add=second)
    assert two["retained"] == one["wheels"] and not two["deferred"] and not two["superseded"]
    assert set(two["regrouped"]) == {release.wheel_filename(second, release.CANDIDATE)}
    assert len(two["wheels"]) == 11 and two["operator_plans"] == 119
    assert one["form_info"] == two["form_info"]
    assert (start / release.KEYWORDS).read_bytes() == (finish / release.KEYWORDS).read_bytes()
    for name in one["wheels"]:
        assert (finish / name).read_bytes() == (start / name).read_bytes()
    for report in (one, two):
        assert not any(report[k] for k in ("make_latest", "published", "release_ready", "acceptance"))
    assert two["wheels"] == release.stage(*baseline, tmp_path / "together")["wheels"]
    with pytest.raises(ValueError, match="new, known"):
        release.stage(finish, file_sha256(finish / "SHA256SUMS.txt"), tmp_path / "again")
    record_property("cumulative", json.dumps(dict(first=first, before=one["wheels"], after=two["wheels"])))


def test_previous_group_bytes_cannot_be_replaced(baseline, tmp_path, monkeypatch):
    start, finish = tmp_path / "start", tmp_path / "finish"
    before = release.stage(*baseline, start, add="operonsi-modeling")
    pin = file_sha256(start / "SHA256SUMS.txt")
    combine = release._combine

    def changed(root, output, name, modules):
        wheel, mapping = combine(root, output, name, modules)
        if name == "operonsi-modeling":
            with wheel.open("ab") as stream:
                stream.write(b"changed")
        return wheel, mapping

    monkeypatch.setattr(release, "_combine", changed)
    with pytest.raises(ValueError, match="Conflicting contents"):
        release.stage(start, pin, finish)
    assert not finish.exists() and release._prior(start, pin) == before["wheels"]


def test_preview_rejects_unlisted_test_data(baseline, tmp_path, monkeypatch):
    combine = release._combine

    def contaminated(root, output, name, modules):
        (output / "m49-regions.csv").write_bytes(b"unlisted data")
        return combine(root, output, name, modules)

    monkeypatch.setattr(release, "_combine", contaminated)
    with pytest.raises(ValueError, match="extra asset"):
        release.stage(*baseline, tmp_path / "out", add="operonsi-modeling")
    assert not (tmp_path / "out").exists()


def test_changed_or_untracked_keyword_table_is_rejected(baseline, tmp_path, monkeypatch):
    one = tmp_path / "one"
    release.stage(*baseline, one, add="operonsi-analysis")
    manifest = one / "SHA256SUMS.txt"
    (one / release.KEYWORDS).write_bytes(b"{}")
    with pytest.raises(ValueError, match="Changed previous Form info"):
        release.stage(one, file_sha256(manifest), tmp_path / "two")
    manifest.write_bytes(b"".join(line for line in manifest.read_bytes().splitlines(True)
                                  if b"form-info.json" not in line))
    with pytest.raises(ValueError, match="Missing previous Form info"):
        release.stage(one, file_sha256(manifest), tmp_path / "two")
    monkeypatch.setattr(release.check_docs, "INFO_MODULE", one / release.KEYWORDS)
    with pytest.raises(ValueError, match="stale generated"):
        release.keyword_snapshot()


def _release(tag, number, assets=None, **attrs):
    return dict(tag_name=tag, id=number, draft=False, prerelease=False,
                published_at=f"2026-12-{number:02d}T00:00:00Z",
                assets=[dict(name=k, digest="sha256:" + h, state="uploaded")
                        for k, h in (assets or {}).items()]) | attrs


@pytest.fixture
def chain(monkeypatch):
    original = {name: "1" * 64 for name in release.SOURCE_UPGRADES}
    original["LICENSE"] = "c" * 64
    checks = "".join(f"{value}  {name}\n" for name, value in sorted(original.items()))
    monkeypatch.setattr(delivery, "ANCHOR_PIN", sha256(checks.encode()).hexdigest())
    original[delivery.SUMS] = delivery.ANCHOR_PIN
    anchor = _release(delivery.ANCHOR, 10, original)
    updated = {name: "4" * 64 for name in release.SOURCE_UPGRADES.values()}
    assets = {**updated, "second.whl": "2" * 64, delivery.SUMS: "a" * 64,
              release.KEYWORDS: "b" * 64, "inventory.json": "c" * 64}
    first = _release("library-v2.0.0", 11, assets)
    last = _release("library-v2.0.1", 12, assets | {"third.whl": "3" * 64, delivery.SUMS: "d" * 64})
    return [anchor, first, last]


def test_select_previous_public_set_and_protect_latest(chain):
    anchor, first, last = chain
    app = _release("studio-v1.0.2", 13)
    old = _release("library-v8.0.0", 1)
    draft = _release("library-v2.0.3", 16, draft=True, published_at=None)
    preview = _release("library-v2.0.2", 15, prerelease=True)
    assert delivery.predecessor([anchor, old], delivery.ANCHOR) == (anchor, delivery.ANCHOR_PIN)
    rows = [app, last, old, preview, first, draft, anchor]
    assert delivery.predecessor(rows, app["tag_name"], channel.TAG) == (last, "d" * 64)
    with pytest.raises(ValueError, match="newest Studio"):
        delivery.predecessor(rows, delivery.ANCHOR)
    for tag in (old["tag_name"], last["tag_name"], draft["tag_name"], preview["tag_name"],
                delivery.ANCHOR, "library-v2.0.4", "library-v2.00.4", "library-v2.0.4-rc.1", ""):
        with pytest.raises(ValueError, match="fixed library release tag"):
            delivery.predecessor(rows, delivery.ANCHOR, tag)
    for latest in (last["tag_name"], "studio-v4.0.0", "", "v1.0.0"):
        with pytest.raises(ValueError, match="Latest"):
            delivery.predecessor(rows, latest)
    with pytest.raises(ValueError, match="Ambiguous"):
        delivery.predecessor(rows + [first], delivery.ANCHOR)
    with pytest.raises(ValueError, match="Missing original"):
        delivery.predecessor(rows[:-1], app["tag_name"])


@pytest.mark.parametrize("fault", [
    "anchor_pin", "anchor_wheel", "anchor_license", "lost_wheel", "replaced_wheel", "renamed_wheel",
    "missing_keywords", "missing_inventory",
    "extra", "duplicate", "bad_digest", "unfinished_upload", "renamed_tag", "unsafe_name",
])
def test_never_fall_back_when_an_intermediate_release_is_invalid(chain, fault):
    anchor, first, _ = chain
    assets = first["assets"]
    files = {a["name"]: a for a in assets}
    original = files[release.SOURCE_UPGRADES[release.ANCHOR_TABLE]]
    if fault == "anchor_pin":
        anchor["assets"][-1]["digest"] = "sha256:" + "e" * 64
    elif fault in ("anchor_wheel", "anchor_license"):
        name = release.ANCHOR_TABLE if fault == "anchor_wheel" else "LICENSE"
        next(a for a in anchor["assets"] if a["name"] == name)["digest"] = "sha256:" + "0" * 64
    elif fault == "lost_wheel":
        assets.remove(original)
    elif fault == "replaced_wheel":
        original["digest"] = "sha256:" + "0" * 64
    elif fault in ("renamed_wheel", "unsafe_name"):
        original["name"] = "other.whl" if fault == "renamed_wheel" else "../other.whl"
    elif fault in ("missing_keywords", "missing_inventory"):
        assets.remove(files[release.KEYWORDS if fault == "missing_keywords" else "inventory.json"])
    elif fault in ("extra", "duplicate"):
        assets.append(dict(original, name="bundle.zip" if fault == "extra" else original["name"]))
    elif fault == "bad_digest":
        files[delivery.SUMS]["digest"] = None
    elif fault == "unfinished_upload":
        original["state"] = "starter"
    elif fault == "renamed_tag":
        first["tag_name"] = "library-v2.0"
    with pytest.raises(ValueError):
        delivery.predecessor(chain, delivery.ANCHOR)


def test_download_visits_pages_after_anchor_and_never_keeps_a_partial_set(tmp_path, monkeypatch):
    payloads = {name: name.encode() for name in release.SOURCE_UPGRADES}
    payloads[delivery.SUMS] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in payloads.items()).encode()
    assets = {name: sha256(data).hexdigest() for name, data in payloads.items()}
    pin = assets[delivery.SUMS]
    monkeypatch.setattr(delivery, "ANCHOR_PIN", pin)
    anchor = _release(delivery.ANCHOR, 10, assets)
    older = _release("library-v8.0.0", 1)
    first_page = [anchor] + [_release(f"v0.0.{i}", 2) for i in range(99)]
    corrupt = False

    def get(url):
        if url.endswith("/latest"):
            return json.dumps(anchor).encode()
        if url.endswith("?per_page=100&page=1"):
            return json.dumps(first_page).encode()
        if url.endswith("?per_page=100&page=2"):
            return json.dumps([older]).encode()
        name = url.rsplit("/", 1)[-1]
        assert name in assets and url.endswith("/" + delivery.ANCHOR + "/" + name)
        return b"bad" if corrupt and name == release.ANCHOR_TABLE else payloads[name]

    monkeypatch.setattr(delivery, "_get", get)
    target = tmp_path / "previous"
    with pytest.raises(ValueError, match="fixed library release tag"):
        delivery.download(target, tag=older["tag_name"])
    with pytest.raises(ValueError, match="does not match the requested tag"):
        delivery.download(target, expected="library-v3.0.0")
    corrupt = True
    with pytest.raises(ValueError, match="digest mismatch"):
        delivery.download(target)
    assert not target.exists() and not target.with_suffix(".pin").exists()
    corrupt = False
    delivery.download(target, expected=delivery.ANCHOR)
    assert {f.name: file_sha256(f) for f in target.iterdir()} == assets
    assert target.with_suffix(".pin").read_text() == pin
    assert target.with_suffix(".latest").read_text() == delivery.ANCHOR
    with pytest.raises(FileExistsError):
        delivery.download(target)


def test_previous_inventory_must_match_the_set(baseline, tmp_path):
    out = tmp_path / "previous"
    report = release.stage(*baseline, out, add="operonsi-modeling")
    manifest, inventory = out / delivery.SUMS, out / "inventory.json"
    first = manifest.read_bytes()
    old_pin = file_sha256(inventory)
    report["wheels"].pop(next(iter(report["retained"])))
    inventory.write_bytes(validation.canonical(report))
    with pytest.raises(ValueError, match="Changed previous inventory"):
        release._prior(out, file_sha256(manifest))
    manifest.write_bytes(first.replace(old_pin.encode(), file_sha256(inventory).encode()))
    with pytest.raises(ValueError, match="inventory differs"):
        release._prior(out, file_sha256(manifest))
    manifest.write_bytes(b"".join(line for line in first.splitlines(True) if b"inventory.json" not in line))
    with pytest.raises(ValueError, match="Missing previous inventory"):
        release._prior(out, file_sha256(manifest))


def test_cross_platform_rebuild_catches_changed_artifacts_and_blocks_candidates(baseline, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    group = "operonsi-analysis"
    report = release.stage(*baseline, a, add=group)
    shutil.copytree(a, b)
    assert delivery.verify(*baseline, [a, b], add=group) == {p.name: file_sha256(p) for p in a.iterdir()}
    with pytest.raises(ValueError, match="no publishable"):
        delivery.verify(*baseline, [a, b], add=group, publish=True)
    for name in (release.KEYWORDS, "inventory.json", delivery.SUMS, next(iter(report["regrouped"])), "unknown.zip"):
        (b / name).write_bytes(b"changed")
        with pytest.raises(ValueError, match="modified release asset"):
            delivery.verify(*baseline, [a, b], add=group)
        if (a / name).exists():
            shutil.copyfile(a / name, b / name)
        else:
            (b / name).unlink()
    (b / next(iter(report["retained"]))).unlink()
    with pytest.raises(ValueError, match="Missing"):
        delivery.verify(*baseline, [a, b], add=group)
    with pytest.raises(ValueError, match="Missing library artifacts"):
        delivery.verify(*baseline, [], add=group)


def test_only_original_anchor_can_transition_to_official_downloads(chain):
    anchor = chain[0]
    old = {name: "a" * 64 for name in release.SOURCE_UPGRADES}
    updated = {name: "b" * 64 for name in release.SOURCE_UPGRADES.values()}
    assets = {**updated, "added.whl": "c" * 64, release.KEYWORDS: "d" * 64,
              "inventory.json": "e" * 64, delivery.SUMS: "f" * 64}
    first = _release("library-v2.0.0", 11, assets)
    assert delivery.predecessor([anchor, first], delivery.ANCHOR) == (first, "f" * 64)
    table = release.SOURCE_UPGRADES[release.ANCHOR_TABLE]
    for bad in (assets | old, {k: v for k, v in assets.items() if k != table},
                assets | {"extra.whl": "9" * 64}, {k: v for k, v in assets.items() if k != "added.whl"}):
        with pytest.raises(ValueError, match="Missing upgraded library"):
            delivery.predecessor([anchor, _release("library-v2.0.0", 11, bad)], delivery.ANCHOR)
    second = _release("library-v2.0.1", 12, assets | {table: "9" * 64, "extra.whl": "8" * 64})
    with pytest.raises(ValueError, match="Previous wheel"):
        delivery.predecessor([anchor, first, second], delivery.ANCHOR)


def _archive_fixture(folder, monkeypatch):
    # The preview builder must not execute or rewrite these archive-only bytes.
    folder.mkdir()
    old, replacements = {}, {}
    for index, (before, after) in enumerate(release.SOURCE_UPGRADES.items()):
        path = folder / after
        path.write_bytes(after.encode())
        old[after] = file_sha256(path)
        replacements[before] = dict(replacement=after, sha256=old[after],
                                    comparisons=[dict(fresh_execution=True)] * (8 + (index < 5)))
    keywords = release.keyword_snapshot()
    source = folder / release.KEYWORDS
    source.write_bytes(validation.canonical(keywords))
    info = dict(file=release.KEYWORDS, sha256=file_sha256(source), source_sha256=keywords["sha256"],
                active=len(keywords["active"]), retired=len(keywords["retired"]))
    previous = dict(previous_manifest_sha256=release.ANCHOR_PIN, regrouped={}, retained={}, superseded=replacements,
                    published=False, make_latest=False, release_ready=True, acceptance=False,
                    wheels=old, operator_plans=85, form_info=info,
                    maintenance=dict(tested_studio="1.0.2", systems=dict(linux={}, win32={})))
    manifest = folder / "inventory.json"
    manifest.write_bytes(validation.canonical(previous))
    sums = folder / delivery.SUMS
    entries = {**dict(sorted(old.items())), source.name: info["sha256"], manifest.name: file_sha256(manifest)}
    sums.write_bytes("".join(f"{value}  {name}\n" for name, value in entries.items()).encode())
    monkeypatch.setattr(release, "ARCHIVE_PIN", file_sha256(sums))
    monkeypatch.setattr(official, "ARCHIVE_PIN", release.ARCHIVE_PIN)
    return folder


def test_archive_rebuild_is_an_independent_nonpublishable_preview(baseline, tmp_path, monkeypatch, record_property):
    if os.getenv("OPERONSI_RELEASED_MANIFEST_SHA256") == release.ARCHIVE_PIN:
        archive = Path(os.environ["OPERONSI_RELEASED_WHEELS"])
    else:
        archive = _archive_fixture(tmp_path / "archive", monkeypatch)
    pin = release.ARCHIVE_PIN
    original = release._prior(archive, pin)
    start, finish = tmp_path / "start", tmp_path / "finish"
    with pytest.raises(ValueError, match="read-only"):
        release.stage(archive, pin, start, maintenance_proofs=tmp_path)
    assert not start.exists()
    first = release.stage(archive, pin, start, add="operonsi-analysis")
    assert not first["retained"] and first["rebuilt"] == release._prior(*baseline)
    assert first["historical"]["wheels"] == original and first["historical"]["manifest_sha256"] == pin
    assert first["rebuilt"].keys() | first["regrouped"].keys() == first["wheels"].keys()
    assert len(first["rebuilt"]) == 9 and TABLE_WHEEL not in first["rebuilt"]
    assert len(original) == 10 and release.SOURCE_UPGRADES[release.ANCHOR_TABLE] in original
    second = release.stage(start, file_sha256(start / delivery.SUMS), finish)
    assert second["retained"] == first["wheels"] and not second["rebuilt"]
    assert second["operator_plans"] == 119 and second["historical"] == first["historical"]
    for report, folder in ((first, start), (second, finish)):
        assert all(name.startswith("operonsi_library-operonsi-") for name in report["wheels"])
        assert not (set(original) & {p.name for p in folder.iterdir()})
        assert not report["superseded"] and "maintenance" not in report
        assert not any(report[key] for key in ("published", "release_ready", "make_latest", "acceptance", "fresh_execution"))
        with pytest.raises(ValueError, match="no publishable"):
            delivery.check_ready(report, folder)
        with pytest.raises(ValueError, match="read-only|cannot be published"):
            delivery.check_ready(dict(report, release_ready=True), folder)
    assert release._prior(archive, pin) == original
    changed = dict(first["historical"], wheels=dict(original, **{next(iter(original)): "0" * 64}))
    with pytest.raises(ValueError, match="historical reference"):
        release._check_preview(dict(first, historical=changed))
    with pytest.raises(ValueError, match="rebuilt"):
        release._check_preview(dict(first, retained=first["rebuilt"]))
    record_property("preview", json.dumps(dict(historical=first["historical"], rebuilt=first["rebuilt"],
                                                wheels=second["wheels"], published=False, fresh_execution=False)))


def test_historical_channel_is_read_only_and_not_a_current_release(chain, monkeypatch):
    pin = release.ARCHIVE_PIN
    assert pin == official.ARCHIVE_PIN
    names = set(release.SOURCE_UPGRADES.values())
    assert release.ANCHOR_TABLE == "operon_table_library-1.4.0-py3-none-any.whl"
    assert release.SOURCE_UPGRADES[release.ANCHOR_TABLE] == "operon_table_library-1.4.1-py3-none-any.whl"
    assert "operon_library-operon-seed-2.7.1-py3-none-any.whl" in names
    assert len(names) == len(release.SOURCE_UPGRADES) == 10
    assert all(name.startswith("operon_") for name in names | release.SOURCE_UPGRADES.keys())
    names.update(channel.names(pin).values())
    names.add(channel.official.tree_name(pin))
    assets = {name: sha256(name.encode()).hexdigest() for name in names}
    body = f"{channel.HISTORY}\n<!-- operon-set:{pin} -->"
    previous = _release(channel.TAG, 11, assets, body=body, name="Operon 算子库 · Operator Libraries",
                        html_url=channel.official.PAGE)
    for item in previous["assets"]:
        item["browser_download_url"] = channel.official.DOWNLOAD + item["name"]
    lines = "".join(f"{digest}  {name}\n" for name, digest in sorted(assets.items()))
    monkeypatch.setattr(official, "_ARCHIVE_BODY", sha256(body.encode()).hexdigest())
    monkeypatch.setattr(official, "_ARCHIVE_ASSETS", sha256(lines.encode()).hexdigest())
    anchor = chain[0]
    assert delivery.predecessor([anchor, previous], delivery.ANCHOR) == (previous, pin)
    digest, files = channel.read_snapshot(previous)
    assert digest == pin and files.keys() == set(release.SOURCE_UPGRADES.values()) | set(channel.SNAPSHOTS)
    with pytest.raises(ValueError, match="read-only"):
        channel.current(previous)
    with pytest.raises(ValueError, match="historical"):
        channel.read_snapshot(dict(previous, body=body + f"\n<!-- operonsi-set:{pin} -->"))
    with pytest.raises(ValueError, match="official package"):
        channel.current(dict(previous, body=body.replace("operon-set", "operonsi-set")))
    target = previous["assets"][0]
    for key, changed in (("digest", "sha256:" + "f" * 64), ("name", TABLE_WHEEL),
                         ("browser_download_url", "https://example.invalid/wheel")):
        changed_asset = dict(target, **{key: changed})
        with pytest.raises(ValueError, match="historical"):
            channel.read_snapshot(dict(previous, assets=[changed_asset, *previous["assets"][1:]]))


@pytest.fixture
def migrated_channel(chain, monkeypatch):
    def attach(row, files):
        prefix = f"{official.RELEASES}/download/{row['tag_name']}/"
        for name, digest in files.items():
            row["assets"].append(dict(name=name, id=len(row["assets"]) + 1, size=12, state="uploaded",
                                      digest="sha256:" + digest, browser_download_url=prefix + name))

    archive = _release(delivery.ARCHIVE_TAG, 11, html_url=f"{official.RELEASES}/tag/{delivery.ARCHIVE_TAG}")
    attach(archive, {name: "b" * 64 for name in release.SOURCE_UPGRADES.values()})
    page = _release(channel.TAG, 12, name=channel.TITLE, html_url=official.PAGE, body=channel.HISTORY + "\n")
    wheels = {}

    def extend(version):
        name = release.wheel_filename("operonsi-matrix", version)
        digest = wheels[name] = sha256(name.encode()).hexdigest()
        entries = {**dict(sorted(wheels.items())), release.KEYWORDS: "a" * 64, "inventory.json": digest}
        sums = "".join(f"{value}  {file}\n" for file, value in entries.items()).encode()
        pin = sha256(sums).hexdigest()
        dated = channel.names(pin)
        logs = {k: sha256((k + pin).encode()).hexdigest() for k in official.LOG_BASES | {"CHANGELOG-operonsi-matrix"}}
        attach(page, {name: digest, official.tree_name(pin): digest, dated[release.KEYWORDS]: "a" * 64,
                      dated["inventory.json"]: digest, dated[channel.SUMS]: sha256(channel.checksums(sums, pin)).hexdigest(),
                      **{official.log_name(k, v): v for k, v in logs.items()}})
        markers = f"<!-- operonsi-set:{pin} -->\n<!-- operonsi-logs:{pin} {json.dumps(logs)} -->\n"
        page["body"] = page["body"].replace(channel.HISTORY + "\n", channel.HISTORY + "\n" + markers)
        return pin

    monkeypatch.setattr(delivery, "FIRST_PIN", extend("1.3.1"))
    for row, field in [(archive, "ARCHIVED_FILES"), (page, "FIRST_FILES")]:
        files = {a["name"]: a for a in row["assets"]}
        monkeypatch.setattr(delivery, field, delivery._file_set_digest(row, files, files))
    first = deepcopy(page)
    current = extend("1.3.2")
    return chain[0], archive, first, page, current


def test_migrated_channel_preserves_previous_distribution_and_each_new_version(migrated_channel):
    anchor, archive, first, page, current = migrated_channel
    app = _release("studio-v1.1.1", 13)
    for row, pin in [(first, delivery.FIRST_PIN), (page, current)]:
        row["assets"].reverse()
        rows = [row, anchor, app, archive]
        assert delivery.predecessor(rows, app["tag_name"], channel.TAG) == (row, pin)
        assert delivery.predecessor(rows, app["tag_name"]) == (row, pin)
        assert not set(release.SOURCE_UPGRADES.values()) & channel.current(row)[1].keys()


@pytest.mark.parametrize("fault", [
    "missing_archive", "missing_channel", "archive_digest", "moved_archive", "missing_initial", "replaced_channel",
    "old_wheel", "old_tree", "old_sums", "old_log", "old_url", "changed_addition", "mixed", "intermediate",
])
def test_migrated_channel_cannot_drop_rebind_or_mix_attachments(migrated_channel, chain, fault):
    anchor, archive, first, page, current = migrated_channel
    rows = [anchor, archive, page]
    assets = {a["name"]: a for a in page["assets"]}
    old = assets[release.wheel_filename("operonsi-matrix", "1.3.1")]
    if fault == "missing_archive":
        rows.remove(archive)
    elif fault == "missing_channel":
        rows.remove(page)
    elif fault == "archive_digest":
        archive["assets"][0]["digest"] = "sha256:" + "c" * 64
    elif fault == "moved_archive":
        archive["id"] += 100
    elif fault == "missing_initial":
        page["body"] = page["body"].removesuffix(first["body"].removeprefix(channel.HISTORY + "\n"))
        prior = {a["name"] for a in first["assets"] if not a["name"].endswith(".whl")}
        page["assets"] = [a for a in page["assets"] if a["name"] not in prior]
    elif fault == "replaced_channel":
        page["id"] += 100
    elif fault == "old_wheel":
        old["id"] += 100
    elif fault == "old_tree":
        assets[official.tree_name(delivery.FIRST_PIN)]["digest"] = "sha256:" + "c" * 64
    elif fault == "old_sums":
        assets[channel.names(delivery.FIRST_PIN)[channel.SUMS]]["digest"] = "sha256:" + "c" * 64
    elif fault == "old_log":
        next(a for a in page["assets"] if a["name"].endswith(".md"))["size"] += 1
    elif fault == "old_url":
        old["browser_download_url"] = "https://example.invalid/" + old["name"]
    elif fault == "changed_addition":
        assets[release.wheel_filename("operonsi-matrix", "1.3.2")]["digest"] = "sha256:" + "c" * 64
    elif fault == "mixed":
        page["assets"].append(archive["assets"][0])
    elif fault == "intermediate":
        rows.append(chain[1])
    with pytest.raises(ValueError):
        delivery.predecessor(rows, delivery.ANCHOR)


def test_cannot_reuse_historical_evidence_for_a_new_release(baseline, tmp_path):
    folder, pin = baseline
    previous = release._prior(folder, pin)
    with pytest.raises(ValueError, match="read-only"):
        release.stage(folder, pin, tmp_path / "new", maintenance_proofs=tmp_path)
    report = dict(previous_manifest_sha256=pin, wheels=previous, make_latest=False,
                  published=False, release_ready=True, acceptance=False, maintenance={})
    with pytest.raises(ValueError, match="Historical maintenance"):
        delivery.check_ready(report, folder)
    for historical in (release.ANCHOR_PIN, release.ARCHIVE_PIN):
        with pytest.raises(ValueError, match="read-only"):
            delivery.check_ready(dict(report, previous_manifest_sha256=historical), folder)
    old = release.SOURCE_UPGRADES[release.ANCHOR_TABLE]
    with pytest.raises(ValueError, match="read-only"):
        delivery.check_ready(dict(report, wheels={old: "a" * 64}), folder)
    assert not (tmp_path / "new").exists()


def test_old_and_current_packages_cannot_be_combined(baseline, tmp_path):
    folder, pin = baseline
    original = release._prior(folder, pin)
    previous, out = tmp_path / "previous", tmp_path / "new"
    previous.mkdir()
    for name in [*original, delivery.SUMS]:
        shutil.copyfile(folder / name, previous / name)
    old = previous / release.SOURCE_UPGRADES[release.ANCHOR_TABLE]
    old.write_bytes(b"unrelated bytes")
    with pytest.raises(ValueError, match="outside the previous checksum"):
        release.stage(previous, pin, out)
    sums = previous / delivery.SUMS
    sums.write_bytes(sums.read_bytes() + f"{file_sha256(old)}  {old.name}\n".encode())
    with pytest.raises(ValueError, match="Mixed historical"):
        release.stage(previous, file_sha256(sums), out)
    assert not out.exists() and release._prior(folder, pin) == original


def test_publication_only_appends_one_explicit_library_and_keeps_studio_latest():
    workflow = (release.check_docs.ROOT / ".github/workflows/library-release.yml").read_text(encoding="utf-8")
    for token in ("gh release delete", "--clobber", "git push", "release edit"):
        assert token not in workflow
    assert "gh release create" not in workflow and "library-v" not in workflow
    assert "python scripts/verify_operator_assets.py artifacts" in workflow.split("\n  publish:\n")[0]
    assert "test_packaged_scientific_replay.py::test_packaged_scientific_replay" in workflow
    assert 'args+=(--add "$ADD" --replays replays)' in workflow
    assert 'operonsi-analysis' not in workflow and 'operonsi-modeling' not in workflow
    publish = workflow.split("\n  publish:\n")[1]
    assert "needs: verify" in publish and "inputs.add != 'all'" in publish
    assert "github.ref == 'refs/heads/main'" in publish
    assert '--add "$ADD" --require-ready verified/libraries-ubuntu-latest verified/libraries-windows-latest' in publish
    assert '--publish-commit "$GITHUB_SHA" --latest "$(cat previous.latest)"' in publish
    assert '--replays replays --asset-reports' in publish
    assert 'download published --expected operator-libraries' in publish
    assert "diff -qr verified/libraries-ubuntu-latest published" in publish and "cmp previous.latest published.latest" in publish
