"""Cumulative wheel staging checks for docs/protocol/operator-library.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil

import pytest

from operon.capsules import interpreter, validation
from operon.libraries.manifest import operator_entries
from operon.libraries.package import file_sha256, read_library_wheel
from scripts import library_delivery as delivery
from scripts import stage_library_set as release
from scripts.build_windows_setup import build_table_wheel


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    if supplied := os.getenv("OPERON_RELEASED_WHEELS"):
        return Path(supplied), os.environ["OPERON_RELEASED_MANIFEST_SHA256"]
    root = tmp_path_factory.mktemp("baseline")
    folder = build_table_wheel(root).parent
    grouped = {"operon-" + k for members in release.GROUPS.values() for k in members}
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
    upgraded = report["superseded"]
    if pin == delivery.ANCHOR_PIN:
        assert not report["retained"] and upgraded.keys() == release.SOURCE_UPGRADES.keys()
        assert not upgraded.keys() & report["wheels"].keys()
        for old, record in upgraded.items():
            new = release.SOURCE_UPGRADES[old]
            assert record["previous_sha256"] == file_sha256(released / old)
            assert record["replacement"] == new and record["sha256"] == file_sha256(out / new)
            assert record["comparisons"] and all(not item["fresh_execution"] for item in record["comparisons"])
        assert sum(len(item["comparisons"]) for item in upgraded.values()) == 85
    else:
        assert not upgraded and len(report["retained"]) == 10
    assert len(report["wheels"]) == 12 and not report["deferred"] and report["operator_plans"] == 117
    assert set(report["wheels"]) == {p.name for p in out.glob("*.whl")}
    assert set(p.name for p in out.iterdir()) == set(report["wheels"]) | {"inventory.json", "SHA256SUMS.txt", "form-info.json"}
    from operon import _form_info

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
    assert len(components) == 22 and len(originals) == 32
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
    assert counts == {"operon-analysis": 16, "operon-modeling": 16}
    with pytest.raises(FileExistsError):
        release.stage(released, pin, out)
    record_property("inventory", json.dumps(report, sort_keys=True))


def test_previous_wheels_cannot_be_lost_or_rebound(baseline):
    previous = release._prior(*baseline)
    if baseline[1] == delivery.ANCHOR_PIN:
        assert previous.keys() == release.SOURCE_UPGRADES.keys()
        previous = set(release.SOURCE_UPGRADES.values())
    with pytest.raises(ValueError, match="complete build"):
        release._plan(set(previous) - {release.TABLE_WHEEL})
    with pytest.raises(ValueError, match="already published"):
        release._plan(set(previous) | {release._wheel(release.BUILDERS[-1])})


def test_pinned_release_is_verified_before_staging(baseline, tmp_path):
    folder, pin = baseline
    source = tmp_path / "previous"
    source.mkdir()
    for p in [folder / "SHA256SUMS.txt", *folder.glob("*.whl")]:
        shutil.copyfile(p, source / p.name)
    output = tmp_path / "partial"
    with pytest.raises(ValueError, match="supplied digest"):
        release.stage(source, "0" * 64, output)
    table, = source.glob("operon_table_library-*.whl")
    table.write_bytes(b"bad")
    with pytest.raises(ValueError, match="changed previous wheel"):
        release.stage(source, pin, output)
    assert not output.exists()


@pytest.mark.parametrize("first", sorted(release.GROUPS))
def test_add_one_library_at_a_time(baseline, tmp_path, first, record_property):
    second, = release.GROUPS.keys() - {first}
    start, finish = tmp_path / "start", tmp_path / "finish"
    one = release.stage(*baseline, start, add=first)
    assert len(one["retained"]) + len(one["superseded"]) == 10 and len(one["wheels"]) == 11
    assert one["operator_plans"] == 101
    assert one["deferred"] == [second]
    assert set(one["regrouped"]) == {release.wheel_filename(first, release.CANDIDATE)}
    pin = file_sha256(start / "SHA256SUMS.txt")
    with pytest.raises(ValueError, match="new, known"):
        release.stage(start, pin, finish, add=first)
    with pytest.raises(ValueError, match="new, known"):
        release.stage(start, pin, finish, add="operon-alignment")
    assert not finish.exists()
    two = release.stage(start, pin, finish, add=second)
    assert two["retained"] == one["wheels"] and not two["deferred"] and not two["superseded"]
    assert set(two["regrouped"]) == {release.wheel_filename(second, release.CANDIDATE)}
    assert len(two["wheels"]) == 12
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
    before = release.stage(*baseline, start, add="operon-modeling")
    pin = file_sha256(start / "SHA256SUMS.txt")
    combine = release._combine

    def changed(root, output, name, modules):
        wheel, mapping = combine(root, output, name, modules)
        if name == "operon-modeling":
            with wheel.open("ab") as stream:
                stream.write(b"changed")
        return wheel, mapping

    monkeypatch.setattr(release, "_combine", changed)
    with pytest.raises(ValueError, match="Conflicting contents"):
        release.stage(start, pin, finish)
    assert not finish.exists() and release._prior(start, pin) == before["wheels"]


def test_changed_or_untracked_keyword_table_is_rejected(baseline, tmp_path, monkeypatch):
    one = tmp_path / "one"
    release.stage(*baseline, one, add="operon-analysis")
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
def chain():
    original = {"first.whl": "1" * 64, delivery.SUMS: delivery.ANCHOR_PIN}
    anchor = _release(delivery.ANCHOR, 10, original)
    assets = {**original, "second.whl": "2" * 64, delivery.SUMS: "a" * 64,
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
    assert delivery.predecessor(rows, app["tag_name"], "library-v2.0.4") == (last, "d" * 64)
    with pytest.raises(ValueError, match="newest Studio"):
        delivery.predecessor(rows, delivery.ANCHOR)
    for tag in (old["tag_name"], last["tag_name"], draft["tag_name"], preview["tag_name"],
                delivery.ANCHOR, "library-v2.00.4", "library-v2.0.4-rc.1", ""):
        with pytest.raises(ValueError, match="new library release tag"):
            delivery.predecessor(rows, delivery.ANCHOR, tag)
    for latest in (last["tag_name"], "studio-v4.0.0", "", "v1.0.0"):
        with pytest.raises(ValueError, match="Latest"):
            delivery.predecessor(rows, latest)
    with pytest.raises(ValueError, match="Ambiguous"):
        delivery.predecessor(rows + [first], delivery.ANCHOR)
    with pytest.raises(ValueError, match="Missing original"):
        delivery.predecessor(rows[:-1], app["tag_name"])


@pytest.mark.parametrize("fault", [
    "anchor_pin", "lost_wheel", "replaced_wheel", "renamed_wheel", "missing_keywords", "missing_inventory",
    "extra", "duplicate", "bad_digest", "unfinished_upload", "renamed_tag", "unsafe_name",
])
def test_never_fall_back_when_an_intermediate_release_is_invalid(chain, fault):
    anchor, first, _ = chain
    assets = first["assets"]
    files = {a["name"]: a for a in assets}
    original = files["first.whl"]
    if fault == "anchor_pin":
        anchor["assets"][-1]["digest"] = "sha256:" + "e" * 64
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


def test_download_visits_pages_after_anchor_and_never_keeps_a_partial_set(baseline, tmp_path, monkeypatch):
    folder, pin = baseline
    files = [folder / delivery.SUMS, *folder.glob("*.whl")]
    assets = {f.name: file_sha256(f) for f in files}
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
        return b"bad" if corrupt and name.startswith("operon_table_library-") else (folder / name).read_bytes()

    monkeypatch.setattr(delivery, "_get", get)
    target = tmp_path / "previous"
    with pytest.raises(ValueError, match="new library release tag"):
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
    report = release.stage(*baseline, out, add="operon-modeling")
    manifest, inventory = out / delivery.SUMS, out / "inventory.json"
    first = manifest.read_bytes()
    old_pin = file_sha256(inventory)
    report["wheels"].pop(release.TABLE_WHEEL)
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
    group = "operon-analysis"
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
    (b / release.TABLE_WHEEL).unlink()
    with pytest.raises(ValueError, match="Missing"):
        delivery.verify(*baseline, [a, b], add=group)
    with pytest.raises(ValueError, match="Missing library artifacts"):
        delivery.verify(*baseline, [], add=group)


def test_only_original_anchor_can_transition_to_official_downloads():
    old = {name: "a" * 64 for name in release.SOURCE_UPGRADES}
    anchor = _release(delivery.ANCHOR, 10, {**old, delivery.SUMS: delivery.ANCHOR_PIN})
    updated = {name: "b" * 64 for name in release.SOURCE_UPGRADES.values()}
    assets = {**updated, "added.whl": "c" * 64, release.KEYWORDS: "d" * 64,
              "inventory.json": "e" * 64, delivery.SUMS: "f" * 64}
    first = _release("library-v2.0.0", 11, assets)
    assert delivery.predecessor([anchor, first], delivery.ANCHOR) == (first, "f" * 64)
    for bad in (assets | old, {k: v for k, v in assets.items() if k != release.TABLE_WHEEL},
                assets | {"extra.whl": "9" * 64}, {k: v for k, v in assets.items() if k != "added.whl"}):
        with pytest.raises(ValueError, match="Missing upgraded library"):
            delivery.predecessor([anchor, _release("library-v2.0.0", 11, bad)], delivery.ANCHOR)
    second = _release("library-v2.0.1", 12, assets | {release.TABLE_WHEEL: "9" * 64, "extra.whl": "8" * 64})
    with pytest.raises(ValueError, match="Previous wheel"):
        delivery.predecessor([anchor, first, second], delivery.ANCHOR)


def test_publication_only_appends_one_explicit_library_and_keeps_studio_latest():
    workflow = (release.check_docs.ROOT / ".github/workflows/library-release.yml").read_text(encoding="utf-8")
    for token in ("gh release delete", "--clobber", "git push", "release edit"):
        assert token not in workflow
    assert workflow.count("gh release create") == 1
    assert "python scripts/verify_operator_assets.py artifacts" in workflow.split("\n  publish:\n")[0]
    publish = workflow.split("\n  publish:\n")[1]
    assert "needs: verify" in publish and "inputs.add != 'all'" in publish
    assert "startsWith(github.ref, 'refs/tags/library-v')" in publish
    assert '--add "$ADD" --require-ready verified/libraries-ubuntu-latest verified/libraries-windows-latest' in publish
    assert "--verify-tag --latest=false" in publish and "form-info.json inventory.json SHA256SUMS.txt" in publish
    before, after = publish.split("gh release create")
    assert "previous.latest" in before and "previous.latest" in after
    assert 'download published --expected "$GITHUB_REF_NAME"' in after
    assert "diff -qr verified/libraries-ubuntu-latest published" in after
