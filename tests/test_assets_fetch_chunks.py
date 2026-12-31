"""Seed asset chunk fetcher: sub-range byte offsets and chunk ledger compatibility."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from operonsi.assets import fetch


class _Response:
    def __init__(self, payload: bytes, status: int = 206,
                 headers: dict[str, str] | None = None) -> None:
        self.payload = payload
        self.status_code = status
        self.headers = {key.lower(): value for key, value in (headers or {}).items()}

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"http {self.status_code}")

    def iter_bytes(self, size: int):
        for offset in range(0, len(self.payload), size):
            yield self.payload[offset:offset + size]


class _RangeClient:
    """Minimal httpx.Client stand-in that honours Range request headers."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.calls: list[tuple[int, int]] = []

    def stream(self, method: str, url: str, headers: dict[str, str] | None = None):
        begin, end = headers["Range"].split("=")[1].split("-")
        start, stop = int(begin), int(end)
        self.calls.append((start, stop))
        return _Response(self.data[start:stop + 1],
                         headers={"Content-Range": f"bytes {start}-{stop}/{len(self.data)}"})


def _item(target: Path) -> dict[str, str]:
    return {"url": "https://mirror.example.invalid/db.tar.gz", "path": str(target),
            "target": str(target)}


def test_chunk_ledger_roundtrip_keeps_offsets(tmp_path):
    target = tmp_path / "db.tar.gz"
    fetch._save_chunk_progress(target, 4096, {1}, {0: {0: -1, 2: 1024}, 3: {1: -1}})
    done, parts = fetch._load_chunk_progress(target, 4096)
    assert done == {1}
    assert parts == {0: {0: -1, 2: 1024}, 3: {1: -1}}
    # A different declared total is a different file: no progress is trusted.
    assert fetch._load_chunk_progress(target, 8192) == (set(), {})


def test_chunk_ledger_tolerates_legacy_payload(tmp_path):
    target = tmp_path / "legacy.bin"
    path = fetch._chunk_progress_path(target)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"total": 4096, "done": [0, 1], "parts": {"0": [0, 1]}}),
                    encoding="utf-8")
    done, parts = fetch._load_chunk_progress(target, 4096)
    assert done == {0, 1}
    assert parts == {0: {0: -1, 1: -1}}


def test_download_chunk_resumes_within_subrange(tmp_path, monkeypatch):
    total = 16 * 1024 * 1024
    payload = bytes(range(256)) * (total // 256)
    target = tmp_path / "db.tar.gz"
    client = _RangeClient(payload)
    finished: list[int] = []
    progress: list[tuple[int, int]] = []
    monkeypatch.setenv("OPERONSI_FETCH_SUBRANGES", "2")  # 2 sub-ranges of 8 MiB

    fetch._download_chunk(_item(target), target, 0, 0, total - 1, client=client,
                          total=total, live={}, on_progress=None,
                          parts_done={0: 4 * 1024 * 1024, 1: -1},
                          on_part=finished.append,
                          on_part_progress=lambda part, offset: progress.append((part, offset)))
    assert finished == [0]
    assert client.calls == [(4 * 1024 * 1024, total // 2 - 1)]
    assert progress[-1] == (0, total // 2)


def test_download_chunk_skips_completed_subranges(tmp_path, monkeypatch):
    total = 16 * 1024 * 1024
    payload = bytes(range(256)) * (total // 256)
    target = tmp_path / "db.tar.gz"
    client = _RangeClient(payload)
    finished: list[int] = []
    monkeypatch.setenv("OPERONSI_FETCH_SUBRANGES", "2")

    fetch._download_chunk(_item(target), target, 0, 0, total - 1, client=client,
                          total=total, live={}, on_progress=None,
                          parts_done={1: -1}, on_part=finished.append)
    assert finished == [0]
    assert client.calls == [(0, total // 2 - 1)]


def test_download_chunk_returns_without_requests_when_complete(tmp_path):
    total = 16 * 1024 * 1024
    payload = b"x" * total
    target = tmp_path / "done.tar.gz"
    client = _RangeClient(payload)
    fetch._download_chunk(_item(target), target, 0, 0, total - 1, client=client,
                          total=total, live={}, on_progress=None,
                          parts_done={0: -1, 1: -1}, on_part=lambda part: None)
    assert client.calls == []
    assert target.exists()


def test_ledger_covered_counts_completed_chunks_and_subranges(tmp_path):
    total = 1024 * 1024 * 1024  # 1 GiB -> 16 chunks of 64 MiB
    target = tmp_path / "big.tar.gz"
    fetch._save_chunk_progress(target, total, {0}, {1: {0: -1, 1: 8 * 1024 * 1024}})
    # chunk 0 complete (64 MiB) + two 8 MiB sub-ranges of chunk 1.
    assert fetch.ledger_covered(target, total) == 80 * 1024 * 1024


def test_ledger_covered_is_zero_without_ledger(tmp_path):
    assert fetch.ledger_covered(tmp_path / "absent.bin", 1024) == 0


def test_progress_bytes_uses_completed_files_and_ledger(tmp_path):
    done_file = tmp_path / "done.bin"
    done_file.write_bytes(b"x" * 4096)
    partial = tmp_path / "partial.bin"
    total = 1024 * 1024 * 1024
    fetch._save_chunk_progress(partial, total, {2, 3})
    state = {"files": {
        str(done_file): {"status": "done", "bytes": 4096},
        str(partial): {"status": "downloading", "bytes": state_partial_bytes()},
    }}
    # File bytes for a partial file are only a hint; the ledger is authoritative.
    assert fetch._progress_bytes(state, {"bytes": 1024}, tmp_path) == (
        4096 + 2 * 64 * 1024 * 1024 + 1024)


def state_partial_bytes() -> int:
    return 0


def test_full_chunk_ledger_with_short_target_restarts(tmp_path):
    total = 4096
    target = tmp_path / "short.bin"
    with target.open("wb") as handle:
        handle.truncate(total - 1)
    fetch._save_chunk_progress(target, total, {0})
    assert fetch._resumable_chunk_progress(target, total) == (set(), {})
    with target.open("r+b") as handle:
        handle.truncate(total)
    assert fetch._resumable_chunk_progress(target, total) == ({0}, {})


def test_fetch_assets_retries_completed_ledger_when_target_is_short(tmp_path, monkeypatch):
    """A stale, all-done ledger must not trap the file in size_mismatch."""
    total = 64 * 1024 * 1024  # four 16 MiB chunks
    entry_id = "demo"
    name = "payload.bin"
    target = tmp_path / entry_id / name
    target.parent.mkdir(parents=True)
    with target.open("wb") as handle:
        handle.truncate(total - 1024)
    fetch._save_chunk_progress(target, total, {0, 1, 2, 3})

    calls: list[tuple[int, int, int]] = []

    def fake_download(item, target, index, start, end, **kwargs):
        calls.append((index, start, end))
        # Workers run concurrently and may finish out of index order.  Writing
        # the final byte models a chunk write without shrinking the file when a
        # lower-index chunk arrives after a higher one.
        with target.open("r+b") as handle:
            handle.seek(end)
            handle.write(b"\x00")

    monkeypatch.setattr(fetch, "_sparse_supported", lambda _destination: True)
    monkeypatch.setattr(fetch, "_download_chunk", fake_download)
    monkeypatch.setattr(fetch.shutil, "disk_usage",
                        lambda _: type("Disk", (), {"free": 10**15, "total": 10**15, "used": 0})())
    monkeypatch.delenv("OPERONSI_FETCH_SKIP_HOSTS", raising=False)
    plan = {"plan_id": "p-" + "0" * 64,
            "entries": [{"id": entry_id, "sources": [
                {"url": "https://mirror.example.invalid/payload.bin", "path": name,
                 "size": total}]}]}
    result = fetch.fetch_assets(plan, tmp_path, concurrency=4)
    assert result["done"] is True
    assert result["fetched"] == 1
    assert len(calls) == 4
    assert target.stat().st_size == total
    assert not fetch._chunk_progress_path(target).exists()


def _chunk_failure(tmp_path, monkeypatch, payload: bytes, status: int,
                   response_headers: dict[str, str] | None) -> fetch.AssetError:
    total = 1024 * 1024
    target = tmp_path / "invalid-range.bin"
    monkeypatch.setenv("OPERONSI_FETCH_SUBRANGES", "1")
    monkeypatch.setattr(fetch.time, "sleep", lambda _seconds: None)

    class Client:
        def stream(self, method: str, url: str, headers: dict[str, str] | None = None):
            return _Response(payload, status=status, headers=response_headers)

    with pytest.raises(fetch.AssetError) as caught:
        fetch._download_chunk(_item(target), target, 0, 0, total - 1, client=Client(),
                              total=total, live={}, on_progress=None,
                              on_part=lambda part: None)
    return caught.value


def test_download_chunk_rejects_non_206(tmp_path, monkeypatch):
    total = 1024 * 1024
    error = _chunk_failure(tmp_path, monkeypatch, b"x" * total, 200,
                           {"Content-Range": f"bytes 0-{total - 1}/{total}"})
    assert error.code == "asset_range_invalid"
    assert "expected HTTP 206" in error.message


def test_download_chunk_rejects_wrong_content_range(tmp_path, monkeypatch):
    total = 1024 * 1024
    error = _chunk_failure(tmp_path, monkeypatch, b"x" * total, 206,
                           {"Content-Range": f"bytes 0-{total - 1}/{total + 1}"})
    assert error.code == "asset_range_invalid"
    assert "does not match" in error.message


def test_download_chunk_rejects_overlong_response(tmp_path, monkeypatch):
    total = 1024 * 1024
    error = _chunk_failure(tmp_path, monkeypatch, b"x" * (total + 1), 206,
                           {"Content-Range": f"bytes 0-{total - 1}/{total}"})
    assert error.code == "asset_range_invalid"
    assert "exceeds requested range" in error.message


def test_download_chunk_rejects_incomplete_response(tmp_path, monkeypatch):
    total = 1024 * 1024
    error = _chunk_failure(tmp_path, monkeypatch, b"x" * (total - 1), 206,
                           {"Content-Range": f"bytes 0-{total - 1}/{total}"})
    assert error.code == "asset_range_invalid"
    assert "incomplete response" in error.message


def test_posix_sparse_probe_uses_destination_filesystem(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("POSIX st_blocks probe")
    monkeypatch.setattr(fetch, "_SPARSE_SUPPORTED", {})
    observations: list[tuple[Path, int | None]] = []
    original = fetch._allocated_size

    def observe(path: Path) -> int | None:
        allocated = original(path)
        observations.append((Path(path), allocated))
        return allocated

    monkeypatch.setattr(fetch, "_allocated_size", observe)
    assert fetch._sparse_supported(tmp_path) is True
    assert len(observations) == 1
    probe, allocated = observations[0]
    assert probe.parent == tmp_path
    assert allocated is not None and allocated < 4 * 1024 * 1024
    assert list(tmp_path.iterdir()) == []
    # The second call is served by the per-device cache.
    assert fetch._sparse_supported(tmp_path) is True
    assert len(observations) == 1


def test_sparse_probe_rejects_non_sparse_filesystem(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("POSIX st_blocks probe")
    monkeypatch.setattr(fetch, "_SPARSE_SUPPORTED", {})
    monkeypatch.setattr(fetch, "_allocated_size", lambda _path: 64 * 1024 * 1024)
    assert fetch._sparse_supported(tmp_path) is False
    assert list(tmp_path.iterdir()) == []


def test_host_skip_list_and_match(monkeypatch):
    from operonsi.assets import fetch as mod
    monkeypatch.setenv("OPERONSI_FETCH_SKIP_HOSTS", "ftp.ebi.ac.uk, ftp.uniprot.org")
    hosts = mod._host_skip_list()
    assert hosts == ["ftp.ebi.ac.uk", "ftp.uniprot.org"]
    assert mod._host_skipped("https://ftp.ebi.ac.uk/pub/x", hosts)
    assert mod._host_skipped("https://ftp.uniprot.org/pub/x", hosts)
    assert not mod._host_skipped("https://storage.googleapis.com/x", hosts)


def test_host_skip_list_empty(monkeypatch):
    from operonsi.assets import fetch as mod
    monkeypatch.delenv("OPERONSI_FETCH_SKIP_HOSTS", raising=False)
    assert mod._host_skip_list() == []


def test_assembly_failure_after_all_chunks_is_reported(tmp_path, monkeypatch):
    """A post-chunk assembly error must not become fetched=0, failed=0."""
    total = 64 * 1024 * 1024  # four 16 MiB chunks
    entry_id = "demo"
    name = "payload.bin"
    target = tmp_path / entry_id / name
    target.parent.mkdir(parents=True)
    with target.open("wb") as handle:
        handle.truncate(total - 1024)
    fetch._save_chunk_progress(target, total, {0, 1, 2, 3})

    def fake_download(item, target, index, start, end, **kwargs):
        with target.open("r+b") as handle:
            handle.seek(end)
            handle.write(b"\x00")

    def fail_assemble(*args, **kwargs):
        raise RuntimeError("assembly exploded")

    monkeypatch.setattr(fetch, "_sparse_supported", lambda _destination: True)
    monkeypatch.setattr(fetch, "_download_chunk", fake_download)
    monkeypatch.setattr(fetch, "_assemble", fail_assemble)
    monkeypatch.setattr(fetch.shutil, "disk_usage",
                        lambda _: type("Disk", (), {"free": 10**15, "total": 10**15, "used": 0})())
    monkeypatch.delenv("OPERONSI_FETCH_SKIP_HOSTS", raising=False)
    plan = {"plan_id": "p-" + "0" * 64,
            "entries": [{"id": entry_id, "sources": [
                {"url": "https://mirror.example.invalid/payload.bin", "path": name,
                 "size": total}]}]}
    result = fetch.fetch_assets(plan, tmp_path, concurrency=4)
    assert result["done"] is False
    assert result["failed"] == 1
    assert result["fetched"] == 0
    assert result["errors"] == ["demo/payload.bin: assembly exploded"]
