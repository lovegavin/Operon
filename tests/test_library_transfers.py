"""Exercise per-source HTTPS downloads, interruption and actual on-disk reuse."""

import json
from pathlib import Path

import pytest

from operonsi.assets.fetch import AssetError, fetch_assets
from operonsi.libraries import deploy_assets, fetch_status, verify_library_assets
from test_asset_install_cli import _run, local_mirror
from test_library_acquisition import _entry, _save, _sha


def _state(dest):
    return json.loads((dest / ".fetch-state.json").read_bytes())["files"]


def test_preview_never_creates_state_or_reuses_equal_lengths(tmp_path):
    _, plan = _save(tmp_path, _entry("west", ("/a/rates.csv", b"USD")),
                    _entry("east", ("/b/rates.csv", b"CNY")))
    dest = tmp_path / "empty"
    check = fetch_assets(plan, dest, dry_run=True)
    assert not dest.exists()
    assert check["files_pending"] == 2 and check["bytes_pending"] == 6
    with pytest.raises(AssetError):
        fetch_assets(plan, dest, only=["unknown"], dry_run=True)


@pytest.mark.parametrize("bad", ["../outside", ".fetch-chunks"])
def test_fetch_preflights_names_before_creating_directories(tmp_path, bad):
    entry = _entry("valid", ("/file", b"data"))
    entry["sources"][0]["path"] = bad
    with pytest.raises(AssetError):
        fetch_assets({"entries": [entry]}, tmp_path / "empty", dry_run=True)
    assert not (tmp_path / "empty").exists()


def test_each_address_alone_then_full_set_and_links(tmp_path, local_mirror, record_property):
    mirror, data, calls = local_mirror
    payloads = {"/us/rates.csv": b"USD", "/copy/rates.csv": b"USD",
                "/cn/rates.csv": b"CNY", "/fees.csv": b"2.00"}
    data.update(payloads)
    observations = []
    for n, (route, raw) in enumerate(payloads.items()):
        folder = tmp_path / f"source-{n}"
        _, single = _save(tmp_path, _entry("only", (route, raw), base=mirror))
        calls.clear()
        result = fetch_assets(single, folder)
        assert result["done"] and calls == [route]
        observed = (folder / "only" / Path(route).name).read_bytes()
        assert observed == raw
        observations.append({"path": route, "bytes": len(observed), "sha256": _sha(observed)})
    record_property("https_sources", json.dumps(observations))
    path, plan = _save(tmp_path,
        _entry("west", ("/us/rates.csv", b"USD"), ("/copy/rates.csv", b"USD"), base=mirror),
        _entry("east", ("/cn/rates.csv", b"CNY"), ("/fees.csv", b"2.00"), base=mirror))
    dest = tmp_path / "fetched"
    calls.clear()
    result = fetch_assets(plan, dest)
    assert result["done"] and result["fetched"] == 3
    assert sorted(calls) == ["/cn/rates.csv", "/fees.csv", "/us/rates.csv"]
    assert (dest / "west/rates.csv").read_bytes() == b"USD"
    assert (dest / "east/rates.csv").read_bytes() == b"CNY"
    root = tmp_path / "root"
    status = fetch_status(root, plan=str(path), dest=dest)
    assert status["files_done"] == status["files_expected"] == 3
    assert status["bytes_declared"] == status["bytes_done"] == 10
    assert verify_library_assets(root, plan=str(path), dest=dest)["verified"]
    calls.clear()
    outcome = deploy_assets(root, plan=str(path), fetched_dir=dest, mode="link")
    assert len(outcome["installed"]) == 2 and not calls
    for entry in outcome["installed"]:
        base = Path(entry["path"])
        for name in (dest / entry["id"]).iterdir():
            if name.is_file():
                assert (base / name.name if base.is_dir() else base).samefile(name)


def test_reuse_checks_bytes_and_does_not_write_in_preview(tmp_path, local_mirror):
    mirror, data, calls = local_mirror
    data["/a/rates.csv"] = b"usd"
    path, plan = _save(tmp_path, *[
        _entry(name, ("/a/rates.csv", b"usd"), base=mirror) for name in ("one", "two", "three")])
    dest = tmp_path / "fetched"
    assert fetch_assets(plan, dest, only=["one"])["done"]
    previous = (dest / ".fetch-state.json").read_bytes()
    first = dest / "one/rates.csv"
    second = dest / "two/rates.csv"
    assert fetch_assets(plan, dest, dry_run=True)["done"]
    assert not second.exists() and previous == (dest / ".fetch-state.json").read_bytes()
    assert fetch_assets(plan, dest, only=["two", "three"])["done"]
    assert first.samefile(second) and second.samefile(dest / "three/rates.csv")
    assert len(_state(dest)) == 3 and calls == ["/a/rates.csv"]
    first.write_bytes(b"bad")
    summary = fetch_status(tmp_path, plan=str(path), dest=dest)
    assert not summary["files_done"] and not summary["bytes_done"]
    assert fetch_assets(plan, dest)["done"]
    assert len(calls) == 2 and first.read_bytes() == b"usd" and first.samefile(second)
    second.unlink()
    summary = fetch_status(tmp_path, plan=str(path), dest=dest)
    assert summary["files_done"] == 2
    assert fetch_assets(plan, dest)["done"] and second.samefile(first)
    assert len(calls) == 2


def test_mirror_repairs_wrong_bytes_and_plan_change_does_not_reuse(tmp_path, local_mirror):
    mirror, data, calls = local_mirror
    data.update({"/a/rates.csv": b"BAD", "/b/rates.csv": b"EUR"})
    dest = tmp_path / "fetched"
    routes = ("/a/rates.csv", "/b/rates.csv")
    _, plan = _save(tmp_path, _entry("prices", *((r, b"EUR") for r in routes), base=mirror))
    result = fetch_assets(plan, dest)
    assert result["done"] and calls == list(routes)
    first, second = result["transfers"][0]["attempts"]
    assert first == {"status": "failed", "source": 0, "code": "asset_signature_invalid"}
    assert second == {"status": "downloaded", "source": 1}
    target = dest / "prices/rates.csv"
    assert target.read_bytes() == b"EUR"
    assert _state(dest)[target.as_posix()]["url"] == mirror + routes[1]
    path, revised = _save(tmp_path, _entry("prices", (routes[0], b"JPY"), base=mirror))
    assert not fetch_status(tmp_path, plan=str(path), dest=dest)["files_done"]
    data[routes[0]] = b"JPY"
    assert fetch_assets(revised, dest)["done"] and target.read_bytes() == b"JPY"


@pytest.mark.parametrize("wrong", [b"bad", b"ab", b"longer"])
def test_failed_transfer_keeps_previous_file_and_links(tmp_path, local_mirror, wrong):
    mirror, data, _ = local_mirror
    data["/value"] = wrong
    path, plan = _save(tmp_path, _entry("one", ("/value", b"usd"), base=mirror))
    dest = tmp_path / "fetched"
    target = dest / "one/value"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old")
    protected = tmp_path / "existing"
    protected.hardlink_to(target)
    result = fetch_assets(plan, dest)
    assert not result["done"] and result["failed"] == 1
    assert target.read_bytes() == protected.read_bytes() == b"old"
    status = fetch_status(tmp_path, plan=str(path), dest=dest)
    assert not status["files_done"] and status["files_failed"] == 1
    data["/value"] = b"usd"
    assert fetch_assets(plan, dest)["done"] and target.read_bytes() == b"usd"
    assert protected.read_bytes() == b"old"


def test_cli_incomplete_or_corrupt_download_fails_and_retry_recovers(tmp_path, local_mirror, monkeypatch):
    mirror, data, calls = local_mirror
    data["/rates.csv"] = b"bad"
    file, _ = _save(tmp_path, _entry("prices", ("/rates.csv", b"usd"), base=mirror))

    def run(command, *extra):
        result = _run("library-installer", command, "--plan", str(file), "--dest", str(tmp_path / "files"),
                      *extra, root=tmp_path / "root")
        return result.returncode, json.loads(result.stdout)

    monkeypatch.setenv("OPERONSI_FETCH_SKIP_HOSTS", "127.0.0.1")
    code, report = run("fetch-assets")
    assert code and not report["done"] and not calls
    monkeypatch.delenv("OPERONSI_FETCH_SKIP_HOSTS")
    code, report = run("fetch-assets")
    assert code and report["failed"] == 1
    code, report = run("verify-assets")
    assert code and report["counts"]["missing"] == 1
    data["/rates.csv"] = b"usd"
    code, report = run("fetch-assets")
    assert code == 0 and report["done"]
    code, report = run("verify-assets", "--digest-limit", "0")
    assert code and not report["verified"]
    code, report = run("verify-assets")
    assert code == 0 and report["verified"]


def _serve(response, body, *, start=None, total=None, disconnect=False):
    response.send_response(206 if start is not None else 200)
    if start is not None:
        response.send_header("Content-Range", f"bytes {start}-{start + len(body) - 1}/{total}")
    response.send_header("Content-Length", str(len(body)))
    response.end_headers()
    response.wfile.write(body[:1024 * 1024] if disconnect else body)
    response.close_connection = True


@pytest.mark.parametrize("restart", [False, True])
def test_cli_interrupted_https_continues_only_at_persisted_offset(tmp_path, local_mirror, restart):
    mirror, data, calls = local_mirror
    block = 1024 * 1024
    raw = (b"a" * block + b"b" * block + b"c" * block + b"tail")
    offsets = []

    def download(handler):
        header = handler.headers.get("Range")
        start = int(header[6:-1]) if header else None
        offsets.append(start)
        _serve(handler, raw[start or 0:], start=start, total=len(raw), disconnect=len(offsets) <= 2)

    data["/rates.csv"] = download
    path, _ = _save(tmp_path, _entry("market", ("/rates.csv", raw), base=mirror))
    dest = tmp_path / "dest"
    args = ["library-installer", "fetch-assets", "--plan", str(path), "--dest", str(dest)]
    first = _run(*args, root=tmp_path / "root")
    assert first.returncode and not json.loads(first.stdout)["done"]
    assert offsets == [None, block] and not (dest / "market/rates.csv").exists()
    status = fetch_status(tmp_path, plan=str(path), dest=dest)
    assert status["files_partial"] == 1 and status["bytes_done"] == block * 2
    second = _run(*args, *(["--no-resume"] if restart else []), root=tmp_path / "root")
    assert second.returncode == 0 and json.loads(second.stdout)["verified"]
    assert len(calls) == 3 and offsets[2] == (None if restart else block * 2)
    assert (dest / "market/rates.csv").read_bytes() == raw


def test_range_digest_failure_retains_original_then_recovers(tmp_path, local_mirror, monkeypatch):
    from operonsi.assets import fetch

    mirror, data, _ = local_mirror
    raw = b"abcd" * (1024 * 1024)
    ranges = []
    served = b"X" * len(raw)

    def ranged(handler):
        header = handler.headers.get("Range")
        if header is None:
            _serve(handler, served)
            return
        start, end = map(int, header[6:].split("-"))
        ranges.append((start, end))
        _serve(handler, served[start:end + 1], start=start, total=len(raw))

    data["/rates.csv"] = ranged
    monkeypatch.setenv("OPERONSI_FETCH_CHUNK_MIN", "4096")
    _, plan = _save(tmp_path, _entry("prices", ("/rates.csv", raw), base=mirror))
    dest = tmp_path / "dest"
    target = dest / "prices/rates.csv"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"original")
    old = tmp_path / "retained"
    old.hardlink_to(target)
    assert fetch_assets(plan, dest)["failed"] == 1
    assert old.read_bytes() == target.read_bytes() == b"original"
    served = raw
    assert fetch_assets(plan, dest)["verified"]
    assert target.read_bytes() == raw and old.read_bytes() == b"original"
    if fetch._sparse_supported(dest):
        assert sorted(ranges) == sorted([(n * 1048576, (n + 1) * 1048576 - 1) for n in range(4)] * 2)
    assert not list(dest.rglob("*.part"))


def test_no_digest_is_not_verified_and_different_urls_do_not_share(tmp_path, local_mirror):
    mirror, data, calls = local_mirror
    data.update({"/a/price": b"123", "/b/price": b"234"})
    entries = []
    for name, raw in zip(("a", "b"), data.values()):
        entry = _entry(name, (f"/{name}/price", raw), base=mirror)
        entry["sources"][0].pop("sha256")
        entries.append(entry)
    path, plan = _save(tmp_path, *entries)
    result = fetch_assets(plan, tmp_path / "files")
    assert result["done"] and not result["verified"] and len(calls) == 2
    status = fetch_status(tmp_path, plan=str(path), dest=tmp_path / "files")
    assert status["files_done"] == 2 and status["files_verified"] == 0


def test_linked_sidecars_refused_before_writing(tmp_path):
    _, plan = _save(tmp_path, _entry("a", ("/rates", b"usd")))
    for name in (".fetch-state.json", ".fetch-lock", ".fetch-samples.jsonl"):
        dest = tmp_path / name[1:]
        dest.mkdir()
        source = dest / "existing"
        source.write_bytes(b"untouched")
        (dest / name).hardlink_to(source)
        with pytest.raises(AssetError) as caught:
            fetch_assets(plan, dest)
        assert caught.value.code == "asset_path_denied" and source.read_bytes() == b"untouched"


def test_equal_pins_pool_alternatives_without_masking_failures(tmp_path, local_mirror):
    mirror, data, calls = local_mirror
    data.update({"/a/rates": b"BAD", "/b/rates": b"USD"})
    _, plan = _save(tmp_path, _entry("a", ("/a/rates", b"USD"), base=mirror),
                    _entry("b", ("/b/rates", b"USD"), base=mirror))

    def observer(event):
        raise RuntimeError("UI disconnected")

    dest = tmp_path / "dest"
    result = fetch_assets(plan, dest, on_progress=observer)
    assert result["done"] and result["fetched"] == result["linked"] == 1
    assert calls == ["/a/rates", "/b/rates"]
    transfer, = result["transfers"]
    assert [(row["entry"], row["source"], row["status"]) for row in transfer["attempts"]] == [
        ("a", 0, "failed"), ("b", 0, "downloaded")]
    assert transfer["attempts"] == _state(dest)[(dest / "a/rates").as_posix()]["attempts"]
    assert (dest / "a/rates").samefile(dest / "b/rates")
    assert (dest / "a/rates").read_bytes() == b"USD"


def test_completed_mirror_discards_only_its_own_interrupted_parts(tmp_path, local_mirror):
    mirror, data, calls = local_mirror
    block = 1024 * 1024
    raw = b"a" * (3 * block)

    def interrupt(handler):
        start = handler.headers.get("Range")
        offset = int(start[6:-1]) if start else None
        _serve(handler, raw[offset or 0:], start=offset, total=len(raw), disconnect=True)

    data.update({"/first.csv": interrupt, "/a/second.csv": interrupt, "/b/second.csv": raw})
    _, plan = _save(tmp_path, _entry("other", ("/first.csv", raw), base=mirror),
                    _entry("items", ("/a/second.csv", raw), ("/b/second.csv", raw), base=mirror))
    dest = tmp_path / "dest"
    assert not fetch_assets(plan, dest, only=["other"])["done"]
    parts = dest / ".fetch-parts"
    kept, = parts.glob("*.part")
    assert kept.stat().st_size == 2 * block
    result = fetch_assets(plan, dest, only=["items"])
    assert result["verified"]
    assert calls == ["/first.csv"] * 2 + ["/a/second.csv"] * 2 + ["/b/second.csv"]
    assert list(parts.glob("*.part")) == [kept]
    assert kept.read_bytes() == raw[:2 * block]


def test_qualified_directory_cannot_alias_another_id_even_on_partial_fetch(tmp_path, local_mirror):
    mirror, _, calls = local_mirror
    original = _entry("data", ("/prices.csv", b"one"), base=mirror)
    other = {**original, "platform": "win-x64"}
    ambiguous = _entry("DATA@WIN-X64@1", ("/other.csv", b"two"), base=mirror)
    _, plan = _save(tmp_path, original, other, ambiguous)
    with pytest.raises(AssetError, match="asset_plan_conflict"):
        fetch_assets(plan, tmp_path / "new", max_entries=1)
    assert not calls and not (tmp_path / "new").exists()


def test_two_fetch_commands_share_only_complete_files(tmp_path, local_mirror):
    from concurrent.futures import ThreadPoolExecutor

    mirror, data, calls = local_mirror
    data["/rates"] = b"USD"
    path, _ = _save(tmp_path, _entry("rates", ("/rates", b"USD"), base=mirror))

    def run(_):
        result = _run("library-installer", "fetch-assets", "--plan", str(path),
                      "--dest", str(tmp_path / "dest"), root=tmp_path / "root")
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    with ThreadPoolExecutor(max_workers=2) as pool:
        reports = list(pool.map(run, range(2)))
    assert all(report["verified"] for report in reports)
    assert sorted(report["fetched"] for report in reports) == [0, 1] and calls == ["/rates"]


def test_identical_filenames_by_platform_and_version_can_all_be_deployed(tmp_path, local_mirror):
    mirror, data, calls = local_mirror
    cases = [("win-x64", "1"), ("win-x64", "2"), ("linux-x64", "1"), ("darwin-arm64", "1"), ("any", "1")]
    payloads = {}
    entries = []
    for platform, version in cases:
        raw = (platform + "," + version).encode()
        url = f"/{platform}/{version}/prices.csv"
        data[url] = payloads[platform, version] = raw
        entries.append({**_entry("rates", (url, raw), base=mirror), "platform": platform, "version": version})
    plan_path, plan = _save(tmp_path, *entries)
    dest, root = tmp_path / "下载", tmp_path / "管理员"
    assert fetch_assets(plan, dest, max_entries=1)["verified"]
    assert fetch_status(root, plan=str(plan_path), dest=dest)["files_verified"] == 1
    assert fetch_assets(plan, dest, only=["rates"])["verified"]
    assert sorted(calls) == sorted(data)
    status = fetch_status(root, plan=str(plan_path), dest=dest)
    assert status["files_verified"] == status["files_expected"] == len(cases)
    verified = verify_library_assets(root, plan=str(plan_path), dest=dest)
    assert verified["verified"]
    sources = {(row["platform"], row["version"]): Path(row["target"]) for row in verified["results"]}
    assert {key: value.read_bytes() for key, value in sources.items()} == payloads
    calls.clear()
    result = deploy_assets(root, plan=str(plan_path), fetched_dir=dest, mode="link")
    assert not calls and not result["skipped"] and result["plan_id"] == plan["plan_id"]
    assert len(result["installed"]) == len(cases)
    for row in result["installed"]:
        assert Path(row["path"]).samefile(sources[row["platform"], row["version"]])
    repeat = deploy_assets(root, plan=str(plan_path), fetched_dir=dest, mode="link")
    assert not repeat["installed"] and len(repeat["skipped"]) == len(cases) and not calls
    assert {(row["platform"], row["version"]) for row in repeat["skipped"]} == set(cases)
    assert json.loads(plan_path.read_bytes()) == plan


def test_progress_samples_belong_to_one_transfer_only(tmp_path, local_mirror):
    mirror, data, calls = local_mirror
    data.update({"/a.csv": b"USD", "/b.csv": b"CNY"})
    path, first = _save(tmp_path, _entry("first", ("/a.csv", b"USD"), base=mirror))
    dest = tmp_path / "all"
    assert fetch_assets(first, dest)["verified"]
    sidecar = dest / ".fetch-samples.jsonl"
    old = json.loads(sidecar.read_bytes().splitlines()[0])
    old.update(t=1, bytes=0)
    sidecar.write_text(json.dumps(old) + "\n")
    path, revised = _save(tmp_path, _entry("second", ("/b.csv", b"CNY"), base=mirror))
    assert fetch_assets(revised, dest)["verified"]
    latest = json.loads(sidecar.read_bytes().splitlines()[-1])
    assert fetch_status(tmp_path, plan=str(path), dest=dest)["bytes_per_second"] is None
    with sidecar.open("ab") as f:
        f.write(b'null\n3\n[]\n\xff\n{"t":true,"bytes":1}\n')
    assert fetch_status(tmp_path, plan=str(path), dest=dest)["files_verified"] == 1
    assert fetch_assets(revised, dest, resume=False)["verified"]
    assert json.loads(sidecar.read_bytes().splitlines()[-1])["transfer"] != latest["transfer"]
    assert calls == ["/a.csv", "/b.csv", "/b.csv"]
