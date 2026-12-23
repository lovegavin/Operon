"""Materialise an ``asset-plan/1`` into a directory tree (``fetch-assets``).

``deploy-assets`` treats an entry's ``sources`` as mirrors of one payload and
stores a single content-addressed blob.  Library asset plans generated from
``resources.json`` use the other convention: every source is a *file* the
operator needs before it runs.  This module fetches all of them into
``<dest>/<entry_id>/<file>``, resuming partial payloads and recording the
observed size and sha256 of every completed file in ``<dest>/.fetch-state.json``.

Large files (>= 64 MiB) are downloaded as parallel byte-range chunks written
directly into the final file at their offsets, so an interrupted multi-gigabyte
transfer never needs a second on-disk copy.  Chunk completion is tracked in
``.fetch-chunks/<file>.json``; throughput samples live in
``<dest>/.fetch-samples.jsonl`` so ``fetch-status`` can report rate and ETA.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import statistics
import threading
import time
import urllib.parse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Iterable

import httpx

from .errors import AssetError
from .manifest import check_artifact_fields

CHUNK = 1024 * 1024
STATE_SCHEMA = "asset-fetch/1"
DISK_MARGIN = 2 * 1024**3
STALL_TIMEOUT = 90.0
CHUNK_MIN = 64 * 1024**2


def _replace_with_retry(src: Path, dst: Path, attempts: int = 6) -> None:
    """os.replace that tolerates transient Windows file locks (scanners)."""
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(1.0 * (i + 1))


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _replace_with_retry(tmp, path)


def _basename(url: str) -> str:
    path = urllib.parse.urlsplit(url).path
    name = urllib.parse.unquote(path.rsplit("/", 1)[-1]) or "download.bin"
    return "".join(ch if ch.isalnum() or ch in "._-+~" else "_" for ch in name)


def _entry_files(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Expand an entry's sources into payload files.

    A repeated basename is treated as the *same payload* (a mirror): the plan
    promises the same data on every source, and operators must not be billed
    twice for one file.  Equality is then checked at transfer time: a mirror
    whose observed Content-Length disagrees with the declared size is skipped
    with ``asset_source_size_mismatch`` instead of being downloaded.  Sources
    that are genuinely different archives use different names (or the
    ``different_size`` note keeps the discrepancy visible in the state).
    """
    files: list[dict[str, Any]] = []
    for source in entry.get("sources") or entry.get("urls") or []:
        url = source.get("url")
        if not url:
            continue
        name = source.get("path") or _basename(url)
        existing = next((f for f in files if f["path"] == name), None)
        if existing is not None:
            existing.setdefault("mirrors", []).append(url)
            declared, seen = existing.get("size"), source.get("size")
            if declared and seen and declared != seen:
                existing["mirror_size_mismatch"] = True
            if (existing.get("sha256") and source.get("sha256")
                    and existing["sha256"] != source["sha256"]):
                raise AssetError("asset_plan_conflict", "Mirrors disagree on the file digest")
            if not existing.get("sha256") and source.get("sha256"):
                existing["sha256"] = source.get("sha256")
            if not declared and seen:
                existing["size"] = seen
            continue
        files.append({"entry": entry["id"], "path": name, "url": url,
                      "size": source.get("size"), "sha256": source.get("sha256")})
    if len(files) == 1:
        for field in ("sha256", "size"):
            declared = entry.get(field)
            if declared and files[0].get(field) not in (None, declared):
                raise AssetError("asset_plan_conflict", f"Source {field} differs from entry")
            if declared:
                files[0][field] = declared
    return files


def _file_target(destination: Path, item: dict[str, Any]) -> Path:
    from ..graphs.bindings import _filename
    from .store import AssetStore

    try:
        _filename(item["entry"], "asset id")
        _filename(item["path"], "asset filename")
    except ValueError as exc:
        raise AssetError("asset_path_denied", "Invalid asset destination") from exc
    parent = destination / item["entry"]
    AssetStore._check_directory(parent)
    target = parent / item["path"]
    if target.is_symlink() or target.resolve() != target.absolute():
        raise AssetError("asset_path_denied", "Unexpected link in asset destination")
    return target


def _probe_size(client: httpx.Client, url: str) -> int | None:
    """Return the served payload length without downloading the payload."""
    try:
        response = client.get(url, headers={"Range": "bytes=0-0"}, timeout=30.0)
        if response.status_code == 206:
            total = response.headers.get("content-range", "").split("/")[-1]
            if total.isdigit():
                return int(total)
        if response.status_code == 200 and response.headers.get("content-length"):
            return int(response.headers["content-length"])
    except httpx.HTTPError:
        return None
    return None


def _public_state(state: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in state.items() if not key.startswith("_")}


# ---------------------------------------------------------------------------
# single-stream files


def _download_one(item: dict[str, Any], target: Path, *, state: dict[str, Any],
                  lock: threading.Lock, client: httpx.Client,
                  on_progress: Callable[[dict[str, Any]], None] | None,
                  live: dict[str, int], _fresh: bool = False,
                  url: str | None = None) -> dict[str, Any]:
    part = target.with_suffix(target.suffix + ".part")
    declared = int(item.get("size") or 0)
    have = part.stat().st_size if part.exists() else 0
    if declared and have >= declared:
        have = declared
    if _fresh:
        have = 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    digest = hashlib.sha256()
    if have:
        with part.open("rb") as existing:
            for piece in iter(lambda: existing.read(CHUNK), b""):
                digest.update(piece)
    got = have
    started = time.time()
    last_progress = started
    try:
        with client.stream("GET", url or item["url"], headers=headers) as response:
            if have and response.status_code == 200:
                have = 0
                digest = hashlib.sha256()
                got = 0
            response.raise_for_status()
            mode = "ab" if have else "wb"
            with part.open(mode) as handle:
                for piece in response.iter_bytes(CHUNK):
                    if not piece:
                        continue
                    handle.write(piece)
                    digest.update(piece)
                    got += len(piece)
                    with lock:
                        live["bytes"] = live.get("bytes", 0) + len(piece)
                    last_progress = time.time()
                    if last_progress - started > 86400:
                        break
                    if on_progress and got % (64 * CHUNK) < CHUNK:
                        on_progress({"event": "bytes", **item, "bytes_done": got})
    except httpx.HTTPError as error:
        if "416" in str(error) and not _fresh:
            part.unlink(missing_ok=True)
            return _download_one(item, target, state=state, lock=lock, client=client,
                                 on_progress=on_progress, live=live, _fresh=True)
        if part.exists() and got == 0:
            part.unlink(missing_ok=True)
        raise AssetError("asset_unreachable", f"{item['url']}: {error}") from error
    if time.time() - last_progress > STALL_TIMEOUT:
        raise AssetError("asset_fetch_stalled", f"no bytes for {STALL_TIMEOUT:.0f}s: {item['url']}")
    _replace_with_retry(part, target)
    record = {**item, "status": "done", "bytes": got, "sha256": digest.hexdigest(),
              "seconds": round(time.time() - started, 1),
              "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if declared and got != declared:
        record["size_declared"] = declared
        record["size_mismatch"] = True
    with lock:
        state["files"][str(target.as_posix())] = record
        state["updated_at"] = record["finished_at"]
        _record_sample(state, live)
        _atomic_write(Path(state["_state_path"]), _public_state(state))
    return record


# ---------------------------------------------------------------------------
# chunked files


def _host_skip_list() -> list[str]:
    """Hosts excluded for this run via OPERON_FETCH_SKIP_HOSTS (comma list)."""
    raw = os.environ.get("OPERON_FETCH_SKIP_HOSTS", "")
    return [part.strip().lower() for part in raw.split(",") if part.strip()]


def _item_host(url: str) -> str:
    return (urllib.parse.urlsplit(url or "").hostname or "").lower()


def _host_skipped(url: str, hosts: list[str]) -> bool:
    host = _item_host(url)
    return any(host == skip or host.endswith("." + skip) for skip in hosts)


def _chunk_count(size: int, minimum: int = CHUNK_MIN) -> int:
    if size < minimum:
        return 1
    pieces = max(4, int(size // (64 * 1024**2)))
    return min(16, pieces)


def _chunk_root(target: Path) -> Path:
    return target.parent / ".fetch-chunks"


def _chunk_progress_path(target: Path) -> Path:
    return _chunk_root(target) / f"{target.name}.json"


def _load_chunk_progress(target: Path, total: int) -> tuple[set[int], dict[int, dict[int, int]]]:
    """Return completed chunks and per-chunk sub-range byte offsets.

    Offsets let an interrupted sub-range resume where the previous connection
    died instead of restarting the whole sub-range.  ``-1`` means the sub-range
    is complete; an old ledger that stored a list of finished parts is read as
    all-complete.
    """
    path = _chunk_progress_path(target)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if int(payload.get("total") or -1) != int(total):
            return set(), {}
        done = {int(index) for index in payload.get("done") or []}
        parts: dict[int, dict[int, int]] = {}
        for index, value in (payload.get("parts") or {}).items():
            if isinstance(value, list):
                parts[int(index)] = {int(part): -1 for part in value}
            elif isinstance(value, dict):
                parts[int(index)] = {int(part): int(offset) for part, offset in value.items()}
        return done, parts
    except (OSError, ValueError, json.JSONDecodeError):
        return set(), {}


def _covered_chunk_bytes(done: set[int], parts: dict[int, dict[int, int]],
                         total: int) -> int:
    """Bytes covered by completed chunks and per-sub-range offsets."""
    if total <= 0:
        return 0
    count = _chunk_count(total)
    step = (total + count - 1) // count
    covered = 0
    for index in range(count):
        begin = index * step
        finish = min(total - 1, begin + step - 1)
        span = finish - begin + 1
        if index in done:
            covered += span
            continue
        chunk_parts = parts.get(index) or {}
        piece = min(8, span // (8 * CHUNK) or 1)
        sub = (span + piece - 1) // piece
        for part in range(piece):
            seg_begin = begin + part * sub
            seg_end = min(finish, seg_begin + sub - 1)
            offset = chunk_parts.get(part)
            if offset is None:
                break
            if offset == -1:
                covered += seg_end - seg_begin + 1
            else:
                covered += min(int(offset), seg_end - seg_begin + 1)
    return covered


def ledger_covered(target: Path, total: int) -> int:
    """Bytes of ``target`` covered by its chunk ledger; 0 without a ledger."""
    if total <= 0 or not _chunk_progress_path(target).is_file():
        return 0
    done, parts = _load_chunk_progress(target, total)
    return _covered_chunk_bytes(done, parts, total)


def _resumable_chunk_progress(target: Path, total: int) -> tuple[set[int], dict[int, dict[int, int]]]:
    """Load chunk progress that is safe to resume.

    A ledger marking every chunk done is only meaningful if the materialised
    file has the declared logical size.  Otherwise ``_assemble`` rejects the
    file while leaving the full ledger behind, so every later resume skips
    all transfers and hits the same size mismatch.  Treat that state as stale
    progress and refetch the chunks rather than looping forever.
    """
    done, parts = _load_chunk_progress(target, total)
    count = _chunk_count(total)
    if count > 0 and len(done) == count and done == set(range(count)):
        try:
            actual = target.stat().st_size
        except OSError:
            actual = 0
        if actual != total:
            return set(), {}
    return done, parts


def _save_chunk_progress(target: Path, total: int, done: set[int],
                         parts: dict[int, dict[int, int]] | None = None) -> None:
    path = _chunk_progress_path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"total": int(total), "done": sorted(int(index) for index in done),
               "parts": {str(index): {str(part): int(offset)
                                       for part, offset in sorted(value.items())}
                         for index, value in (parts or {}).items() if value}}
    _atomic_write(path, payload)


_SPARSE_SUPPORTED: dict[tuple[str, int], bool] = {}
_INVALID_HANDLE = (1 << 64) - 1


def _allocated_size(path: Path) -> int | None:
    """Allocated bytes on disk, or ``None`` when the platform cannot say."""
    if os.name != "nt":
        try:
            blocks = getattr(path.stat(), "st_blocks", None)
        except OSError:
            return None
        return int(blocks) * 512 if blocks is not None else None
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_size = kernel32.GetCompressedFileSizeW
    get_size.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    get_size.restype = wintypes.DWORD
    high = wintypes.DWORD(0)
    low = get_size(str(path), ctypes.byref(high))
    if low == 0xFFFFFFFF and ctypes.get_last_error() != 0:
        return None
    return (high.value << 32) | low


def _mark_sparse(path: Path) -> bool:
    """Ask NTFS to treat the file as sparse (FSCTL_SET_SPARSE); return success.

    Writing far offsets into a normal NTFS file zero-fills and *allocates* the
    whole gap, which can exhaust the disk before the payload arrives.  Sparse
    files only allocate the clusters that were actually written.  A direct
    DeviceIoControl call returned ERROR_ACCESS_DENIED on this volume even though
    fsutil succeeds, so the documented fsutil path is used instead.
    """
    if os.name != "nt":
        return False
    import subprocess
    try:
        completed = subprocess.run(
            ["fsutil", "sparse", "setflag", str(path)],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def _sparse_supported(destination: Path) -> bool:
    """Prove on ``destination``'s filesystem that far-offset writes leave holes.

    The probe must live beside the payload: a result from ``/tmp`` (often a
    different tmpfs or mount with different options) says nothing about the
    asset destination. Cache the answer per device, not process-wide by path.
    """
    destination = Path(destination)
    try:
        key = ("dev", int(destination.stat().st_dev))
    except (OSError, AttributeError, ValueError):
        return False
    if key in _SPARSE_SUPPORTED:
        return _SPARSE_SUPPORTED[key]
    import tempfile
    try:
        handle, name = tempfile.mkstemp(prefix=".operon-sparsecheck-", suffix=".tmp",
                                        dir=destination)
    except OSError:
        return False
    os.close(handle)
    probe = Path(name)
    try:
        if os.name == "nt" and not _mark_sparse(probe):
            _SPARSE_SUPPORTED[key] = False
            return False
        with probe.open("r+b") as stream:
            stream.seek(64 * 1024 * 1024)
            stream.write(b"x")
        logical = probe.stat().st_size
        allocated = _allocated_size(probe)
        supported = bool(allocated is not None and logical >= 64 * 1024 * 1024
                         and allocated < 4 * 1024 * 1024)
        _SPARSE_SUPPORTED[key] = supported
        return supported
    except OSError:
        _SPARSE_SUPPORTED[key] = False
        return False
    finally:
        probe.unlink(missing_ok=True)


def _ensure_chunk_file(target: Path, total: int) -> None:
    """Create an empty target file; never preallocate (NTFS allocates on truncate).

    Chunks seek to their byte offset inside the final file, so an interrupted
    multi-gigabyte transfer never needs a second on-disk copy.  Only the regions
    that were actually written allocate clusters.
    """
    if total <= 0:
        return
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    if os.name == "nt":
        _mark_sparse(target)


def _download_chunk(item: dict[str, Any], target: Path, index: int, start: int, end: int,
                    *, client: httpx.Client, total: int, live: dict[str, int],
                    on_progress: Callable[[dict[str, Any]], None] | None,
                    url: str | None = None,
                    parts_done: dict[int, int] | None = None,
                    on_part: Callable[[int], None] | None = None,
                    on_part_progress: Callable[[int, int], None] | None = None) -> None:
    """Fetch one chunk range using several parallel sub-range connections.

    Source hosts throttle per connection (EBI serves ~0.08 MB/s per stream), so
    splitting a 6 GiB chunk into 8 sub-ranges multiplies the connection budget
    without changing the chunk geometry used by the resumable ledger.
    """
    url = url or item["url"]
    _ensure_chunk_file(target, total)
    size = end - start + 1
    parts = int(os.environ.get("OPERON_FETCH_SUBRANGES", "8"))
    parts = max(1, min(parts, size // (8 * CHUNK) or 1))
    step = (size + parts - 1) // parts
    pending: list[tuple[int, int, int]] = []  # part, resume byte, part end
    for part in range(parts):
        part_begin = start + part * step
        part_end = min(end, part_begin + step - 1)
        if part_begin > part_end:
            continue
        already = int((parts_done or {}).get(part, 0))
        if already == -1 or already >= part_end - part_begin + 1:
            continue
        pending.append((part, part_begin + max(0, already), part_end))
    errors: list[Exception] = []
    if not pending:
        return

    def _fetch(part: int, begin: int, finish: int) -> None:
        headers = {"Range": f"bytes={begin}-{finish}"}
        with client.stream("GET", url, headers=headers) as response:
            if response.status_code == 416:
                raise AssetError("asset_range_invalid",
                                 f"{item['url']}: range not satisfiable, restarting")
            if response.status_code != 206:
                raise AssetError(
                    "asset_range_invalid",
                    f"{url}: expected HTTP 206 for bytes={begin}-{finish}, "
                    f"got HTTP {response.status_code}")
            content_range = str(response.headers.get("content-range") or "")
            try:
                unit, span = content_range.split()
                observed_bytes, observed_total = span.split("/")
                observed_begin, observed_end = (int(value) for value in observed_bytes.split("-"))
                observed_total = int(observed_total)
            except (IndexError, ValueError):
                raise AssetError(
                    "asset_range_invalid",
                    f"{url}: invalid Content-Range {content_range!r} for "
                    f"bytes={begin}-{finish}/{total}") from None
            if (unit.lower() != "bytes" or observed_begin != begin
                    or observed_end != finish or observed_total != total):
                raise AssetError(
                    "asset_range_invalid",
                    f"{url}: Content-Range {content_range!r} does not match "
                    f"bytes={begin}-{finish}/{total}")
            part_begin = start + part * step
            offset = begin - part_begin
            received = 0
            expected = finish - begin + 1
            last_piece = time.monotonic()
            with target.open("r+b") as handle:
                handle.seek(begin)
                for piece in response.iter_bytes(CHUNK):
                    if not piece:
                        if time.monotonic() - last_piece > 90.0:
                            raise AssetError("asset_stalled",
                                             f"{url}: no data for 90s, resuming from {offset}")
                        continue
                    if time.monotonic() - last_piece > 90.0:
                        raise AssetError("asset_stalled",
                                         f"{url}: stalled for 90s, resuming from {offset}")
                    last_piece = time.monotonic()
                    if received + len(piece) > expected:
                        raise AssetError(
                            "asset_range_invalid",
                            f"{url}: response exceeds requested range "
                            f"bytes={begin}-{finish} ({expected} bytes)")
                    handle.write(piece)
                    received += len(piece)
                    offset += len(piece)
                    live["bytes"] = live.get("bytes", 0) + len(piece)
                    if on_part_progress is not None:
                        on_part_progress(part, offset)
                    if on_progress and live["bytes"] % (64 * CHUNK) < CHUNK:
                        on_progress({"event": "chunk", "path": item["path"],
                                     "chunk": index, "bytes_done": live["bytes"],
                                     "chunk_bytes": size})
            if received != expected:
                raise AssetError(
                    "asset_range_invalid",
                    f"{url}: incomplete response for bytes={begin}-{finish}: "
                    f"got {received} of {expected} bytes")

    def _worker(part: int, begin: int, finish: int) -> None:
        last: Exception | None = None
        for attempt in range(3):
            try:
                _fetch(part, begin, finish)
                if on_part is not None:
                    on_part(part)
                return
            except (AssetError, httpx.HTTPError) as error:
                last = error
                begin = int((parts_done or {}).get(part, 0)) + start + part * step
                time.sleep(min(10.0, 2.0 * (attempt + 1)))
        errors.append(last or AssetError("asset_fetch_failed", url))

    with ThreadPoolExecutor(max_workers=len(pending)) as pool:
        futures = [pool.submit(_worker, part, begin, finish)
                   for part, begin, finish in pending]
        for future in as_completed(futures):
            future.result()
    if errors:
        raise errors[0]


def _assemble(item: dict[str, Any], total: int, *, state: dict[str, Any],
              lock: threading.Lock, live: dict[str, int],
              on_progress: Callable[[dict[str, Any]], None] | None) -> dict[str, Any]:
    target = Path(item["target"])
    got = target.stat().st_size if target.exists() else 0
    if total and got != total:
        raise AssetError("asset_size_mismatch", f"{item['path']}: got {got}, declared {total}")
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        while True:
            piece = handle.read(CHUNK)
            if not piece:
                break
            digest.update(piece)
    _chunk_progress_path(target).unlink(missing_ok=True)
    record = {**item, "status": "done", "bytes": got, "sha256": digest.hexdigest(),
              "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if item.get("size") and got != int(item["size"]):
        record["size_declared"] = int(item["size"])
        record["size_mismatch"] = True
    with lock:
        state["files"][str(target.as_posix())] = record
        state["updated_at"] = record["finished_at"]
        _record_sample(state, live)
        _atomic_write(Path(state["_state_path"]), _public_state(state))
    if on_progress:
        on_progress({"event": "file", **item})
    return record


# ---------------------------------------------------------------------------
# progress samples


def _state_bytes(state: dict[str, Any], live: dict[str, int] | None = None) -> int:
    """Completed bytes plus bytes received by in-flight transfers this attempt."""
    files = state.get("files") or {}
    done = sum(int(row.get("bytes") or 0) for row in files.values()
               if isinstance(row, dict) and row.get("status") == "done")
    return done + int((live or {}).get("bytes") or 0)


def _append_sample(state: dict[str, Any], total: int) -> None:
    """Append one progress sample to the sidecar file (never raced)."""
    try:
        path = Path(state.get("_state_path", "")).with_name(".fetch-samples.jsonl")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"t": int(time.time()), "bytes": int(total)}) + "\n")
    except OSError:
        pass


def _record_sample(state: dict[str, Any], live: dict[str, int] | None = None) -> None:
    _append_sample(state, _state_bytes(state, live))


def _disk_bytes(dest: Path) -> int:
    total = 0
    for path in dest.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            continue
    return total


def _progress_bytes(state: dict[str, Any], live: dict[str, int] | None,
                    dest: Path) -> int:
    """Honest progress: completed files plus ledger-covered chunk bytes.

    ``st_size`` of a sparse in-progress file is meaningless, so samples must
    come from the chunk ledger instead of the directory size.
    """
    files = state.get("files") or {}
    done_paths: set[str] = set()
    total = 0
    for path, row in files.items():
        if isinstance(row, dict) and row.get("status") == "done":
            done_paths.add(str(path))
            total += int(row.get("bytes") or 0)
    for ledger in dest.rglob(".fetch-chunks/*.json"):
        target = ledger.parent.parent / ledger.stem
        if target.as_posix() in done_paths:
            continue
        try:
            payload = json.loads(ledger.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        size = int(payload.get("total") or 0)
        done_chunks = {int(index) for index in payload.get("done") or []}
        parts: dict[int, dict[int, int]] = {}
        for index, value in (payload.get("parts") or {}).items():
            if isinstance(value, list):
                parts[int(index)] = {int(part): -1 for part in value}
            elif isinstance(value, dict):
                parts[int(index)] = {int(part): int(offset) for part, offset in value.items()}
        total += _covered_chunk_bytes(done_chunks, parts, size)
    return total + int((live or {}).get("bytes") or 0)


def _sampler(state: dict[str, Any], stop: threading.Event, live: dict[str, int],
             dest: Path) -> None:
    while not stop.wait(60.0):
        try:
            # Progress comes from the chunk ledger, not from ``st_size``:
            # sparse in-progress files have huge apparent sizes.
            _append_sample(state, _progress_bytes(state, live, dest))
        except Exception:  # noqa: BLE001 - a sampler must never kill the loop
            continue


def estimate_rate(samples: Iterable[dict[str, Any]], *, window: int = 30) -> float:
    """Bytes/second from the most recent samples (median of diffs, negatives dropped)."""
    rows = [row for row in samples if isinstance(row.get("bytes"), int)]
    rows = rows[-max(2, window):]
    rates: list[float] = []
    for prev, cur in zip(rows, rows[1:]):
        dt = int(cur.get("t", 0)) - int(prev.get("t", 0))
        db = int(cur["bytes"]) - int(prev["bytes"])
        if dt > 0 and db > 0:
            speed = db / dt
            if speed <= 50 * 1024 * 1024:
                rates.append(speed)
    return float(statistics.median(rates)) if rates else 0.0


# ---------------------------------------------------------------------------
# entry point


def fetch_assets(plan: dict[str, Any], dest: Path, *, concurrency: int = 8,
                 resume: bool = True, dry_run: bool = False,
                 only: Iterable[str] | None = None, max_entries: int | None = None,
                 on_progress: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    check_artifact_fields(plan)
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    state_path = dest / ".fetch-state.json"
    entries = list(plan.get("entries") or [])
    wanted = {str(item) for item in only or ()}
    if wanted:
        entries = [entry for entry in entries if entry.get("id") in wanted]
    if max_entries:
        entries = entries[: int(max_entries)]

    pending: list[dict[str, Any]] = []
    for entry in entries:
        for item in _entry_files(entry):
            pending.append({**item, "target": (dest / entry["id"] / item["path"]).as_posix()})

    state: dict[str, Any] = {"schema": STATE_SCHEMA, "plan_id": plan.get("plan_id"),
                             "dest": str(dest),
                             "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                             "updated_at": None, "files": {}, "_state_path": str(state_path)}
    if resume and state_path.exists():
        try:
            state["files"] = json.loads(state_path.read_text(encoding="utf-8")).get("files") or {}
        except (OSError, json.JSONDecodeError):
            state["files"] = {}

    live: dict[str, int] = {"bytes": 0}
    _record_sample(state, live)
    _atomic_write(state_path, _public_state(state))
    stop_sampler = threading.Event()
    threading.Thread(target=_sampler, args=(state, stop_sampler, live, dest), daemon=True).start()

    queue: list[dict[str, Any]] = []
    for item in pending:
        target = Path(item["target"])
        record = state["files"].get(str(target.as_posix()))
        if record and record.get("status") == "done" and target.exists():
            continue
        queue.append(item)

    # Identical payloads (same basename and declared size) are downloaded once
    # and hardlinked into the other targets: several library entries ship the
    # same checkpoint under different ids.
    aliases: dict[tuple[str, int], list[dict[str, Any]]] = {}
    unique: list[dict[str, Any]] = []
    for item in queue:
        key = (Path(item["target"]).name, int(item.get("size") or 0))
        if key in aliases and key[1] > 0:
            aliases[key].append(item)
        else:
            aliases.setdefault(key, [item])
            unique.append(item)
    queue = unique
    # Link payloads that were already fetched under another entry id (same
    # basename + declared size) instead of downloading them a second time.
    done_by_key: dict[tuple[str, int], Path] = {}
    for path_key, record in state["files"].items():
        if record.get("status") != "done":
            continue
        path = Path(path_key)
        if not path.exists():
            continue
        done_by_key[(path.name, int(record.get("size") or 0))] = path
    prelinked: list[tuple[Path, Path, dict[str, Any]]] = []
    remaining: list[dict[str, Any]] = []
    for item in queue:
        key = (Path(item["target"]).name, int(item.get("size") or 0))
        source = done_by_key.get(key)
        dest_path = Path(item["target"])
        if source is not None and key[1] > 0 and not dest_path.exists():
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(source, dest_path)
            except OSError:
                remaining.append(item)
            else:
                prelinked.append((dest_path, source, item))
        else:
            remaining.append(item)
    queue = remaining
    declared = sum(int(item.get("size") or 0) for item in queue)
    result: dict[str, Any] = {"action": "library_fetch_assets", "dest": str(dest),
                              "plan_id": plan.get("plan_id"), "entries": len(entries),
                              "files_total": len(pending), "files_pending": len(queue),
                              "bytes_pending": declared, "skipped": len(pending) - len(queue),
                              "fetched": 0, "failed": 0, "errors": [], "done": False}
    if dry_run or not queue:
        stop_sampler.set()
        result["done"] = dry_run or result["failed"] == 0
        return result

    try:
        free = shutil.disk_usage(dest).free
    except OSError:
        free = None
    # Space still needed: a partially written target already occupies its
    # bytes, so only the remainder of each file has to fit.
    needed = 0
    for item in queue:
        want = int(item.get("size") or 0)
        have = Path(item["target"]).stat().st_size if Path(item["target"]).exists() else 0
        needed += max(0, want - min(want, have))
    # A partially written target already occupies bytes that ``free`` no
    # longer counts, so the conservative check below only needs the physical
    # floor; the precise remainder is reported as ``bytes_pending``.  A
    # 25 GiB floor keeps the destination usable while long transfers run.
    floor = DISK_MARGIN + 25 * 1024**3
    if free is not None and free < floor:
        raise AssetError("asset_disk_full",
                         f"destination needs {needed} bytes, free {free}, floor {floor}")

    queue.sort(key=lambda item: int(item.get("size") or 0))

    # A host that is throttling or blocking this network (EBI answered
    # ConnectTimeout after a burst of parallel connections) starves the whole
    # queue: every retry is another new connection that keeps the block alive.
    # Operators can temporarily exclude hosts; the chunk ledger is untouched,
    # so resuming later simply continues where the transfer stopped.
    skip_hosts = _host_skip_list()
    if skip_hosts:
        kept = [item for item in queue
                if not _host_skipped(item.get("url") or "", skip_hosts)]
        result["skipped_hosts"] = len(queue) - len(kept)
        queue = kept
        if not queue:
            result["done"] = False
            result["note"] = "all queued files belong to skipped hosts"
            return result
    lock = threading.Lock()
    if prelinked:
        for dest_path, source, item in prelinked:
            record = {**item, "status": "done", "bytes": source.stat().st_size,
                      "sha256": "", "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                      "hardlink_of": str(source)}
            state["files"][dest_path.as_posix()] = record
        state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        _atomic_write(state_path, _public_state(state))
    timeout = httpx.Timeout(connect=20.0, read=STALL_TIMEOUT, write=30.0, pool=30.0)
    subranges = max(1, int(os.environ.get("OPERON_FETCH_SUBRANGES", 8)))
    limits = httpx.Limits(max_connections=max(4, concurrency) * subranges,
                          max_keepalive_connections=max(4, concurrency) * 2)
    client = httpx.Client(trust_env=False, follow_redirects=True, timeout=timeout, limits=limits)
    chunk_min = int(os.environ.get("OPERON_FETCH_CHUNK_MIN", CHUNK_MIN))

    plans: dict[str, dict[str, Any]] = {}
    tasks: list[tuple[str, Any]] = []
    for item in queue:
        size = int(item.get("size") or 0)
        target = Path(item["target"])
        count = (_chunk_count(size, chunk_min)
                 if _sparse_supported(dest) else 1)
        if count <= 1:
            tasks.append(("file", item))
            continue
        key = target.as_posix()
        done_chunks, chunk_parts = _resumable_chunk_progress(target, size)
        plans[key] = {"item": item, "total": size, "chunks": count, "done": 0,
                      "errors": [], "lock": threading.Lock(),
                      "chunk_done": set(done_chunks), "chunk_parts": chunk_parts}
        _ensure_chunk_file(target, size)
        step = (size + count - 1) // count
        for i in range(count):
            begin = i * step
            finish = min(size - 1, begin + step - 1)
            if i in done_chunks:
                plans[key]["done"] += 1
                continue
            tasks.append(("chunk", (key, i, begin, finish)))
        if plans[key]["done"] == count:
            _assemble(item, size, state=state, lock=lock, live=live, on_progress=on_progress)
            result["fetched"] += 1
            plans.pop(key, None)

    # Interleave work across files: submitting every chunk of the first file
    # before the second one starves the large archives behind it, because the
    # executor start order follows list order.  Round-robin keeps every file
    # advancing on the shared connection budget.
    grouped: dict[str, list[tuple[str, Any]]] = {}
    order: list[str] = []
    for task in tasks:
        key = task[1][0] if task[0] == "chunk" else "__file__:" + str(task[1].get("target"))
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(task)
    interleaved: list[tuple[str, Any]] = []
    while any(grouped.values()):
        for key in order:
            if grouped[key]:
                interleaved.append(grouped[key].pop(0))
    tasks = interleaved

    def _host(task: tuple[str, Any]) -> str:
        kind, payload = task
        item = payload if kind == "file" else plans[payload[0]]["item"]
        return urllib.parse.urlsplit(item.get("url") or "").netloc

    buckets: dict[str, list[tuple[str, Any]]] = defaultdict(list)
    for task in tasks:
        buckets[_host(task)].append(task)
    tasks = []
    while any(buckets.values()):
        for host in list(buckets):
            if buckets[host]:
                tasks.append(buckets[host].pop(0))
            if not buckets[host]:
                del buckets[host]

    def _link_aliases(record: dict[str, Any]) -> None:
        key = (Path(record["target"]).name, int(record.get("size") or 0))
        src = Path(record["target"])
        for other in aliases.get(key, []):
            if other["target"] == record["target"] or int(other.get("size") or 0) <= 0:
                continue
            dst = Path(other["target"])
            if dst.exists():
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(src, dst)
            except OSError:
                continue
            linked = {**other, "status": "done", "bytes": record.get("bytes"),
                      "sha256": record.get("sha256"),
                      "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                      "hardlink_of": str(src)}
            with lock:
                state["files"][dst.as_posix()] = linked
                state["updated_at"] = linked["finished_at"]
                _atomic_write(Path(state["_state_path"]), _public_state(state))

    def _record_file(item: dict[str, Any]) -> None:
        result["fetched"] += 1
        _link_aliases(item)
        if on_progress:
            on_progress({"event": "done", **item, "fetched": result["fetched"],
                         "total": len(queue)})

    def _record_failure(item: dict[str, Any], error: str) -> None:
        result["failed"] += 1
        result["errors"].append(f"{item['entry']}/{item['path']}: {error}")
        if on_progress:
            on_progress({"event": "failed", **item, "error": error})

    def worker(item: dict[str, Any]) -> dict[str, Any]:
        target = Path(item["target"])
        target.parent.mkdir(parents=True, exist_ok=True)
        declared = int(item.get("size") or 0)
        mirrors = list(item.get("mirrors") or [])
        candidates = [item["url"]] + mirrors
        last_error: Exception | None = None
        for index, url in enumerate(candidates):
            if index:
                declared = int(item.get("size") or 0)
                probed = _probe_size(client, url) if declared else None
                if declared and probed and probed != declared:
                    last_error = AssetError(
                        "asset_source_size_mismatch",
                        f"{url}: served {probed} bytes, plan declares {declared}")
                    continue
            attempt_item = dict(item)
            attempt_item["url"] = url
            for attempt in range(2 if index == 0 else 1):
                try:
                    result = _download_one(attempt_item, target, state=state, lock=lock,
                                           client=client, on_progress=on_progress, live=live)
                    if index:
                        with lock:
                            record = state["files"].get(target.as_posix())
                            if record is not None:
                                record["url"] = url
                    return result
                except AssetError as error:
                    last_error = error
                    time.sleep(min(10.0, 3.0 * (attempt + 1)))
        raise last_error or AssetError("asset_fetch_failed", item["url"])

    def chunk_worker(key: str, index: int, begin: int, finish: int) -> None:
        plan = plans[key]
        item = plan["item"]
        target = Path(item["target"])
        parts = plan["chunk_parts"].setdefault(index, {})

        def _save() -> None:
            _save_chunk_progress(target, plan["total"], plan["chunk_done"],
                                 plan["chunk_parts"])

        def _on_part(part: int) -> None:
            with plan["lock"]:
                parts[part] = -1
                _save()

        def _on_part_progress(part: int, offset: int) -> None:
            with plan["lock"]:
                parts[part] = int(offset)
                now = time.monotonic()
                if now - plan.get("last_save", 0.0) >= 2.0:
                    plan["last_save"] = now
                    _save()
        try:
            last: Exception | None = None
            for attempt in range(3):
                try:
                    _download_chunk(item, target, index, begin, finish, client=client,
                                    total=plan["total"], live=live, on_progress=on_progress,
                                    parts_done=parts, on_part=_on_part,
                                    on_part_progress=_on_part_progress)
                    last = None
                    break
                except (AssetError, httpx.HTTPError) as error:
                    last = error
                    time.sleep(min(15.0, 4.0 * (attempt + 1)))
            if last is not None:
                # A throttled or blocked host may still be reachable through a
                # mirror declared on the same entry: retry the chunk there
                # before reporting the file.
                for mirror in item.get("mirrors") or []:
                    try:
                        _download_chunk(item, target, index, begin, finish, client=client,
                                        total=plan["total"], live=live,
                                        on_progress=on_progress, url=mirror,
                                        parts_done=parts, on_part=_on_part,
                                    on_part_progress=_on_part_progress)
                        last = None
                        break
                    except (AssetError, httpx.HTTPError) as error:
                        last = error
                if last is not None:
                    with plan["lock"]:
                        plan["errors"].append(str(last))
                    return
            with plan["lock"]:
                plan["chunk_done"].add(index)
                plan["chunk_parts"].pop(index, None)
                plan["done"] += 1
                _save_chunk_progress(target, plan["total"], plan["chunk_done"],
                                     plan["chunk_parts"])
                finished = plan["done"] == plan["chunks"] and not plan["errors"]
            if finished:
                record = _assemble(item, plan["total"], state=state, lock=lock,
                                   live=live, on_progress=on_progress)
                _record_file(record)
        except Exception as error:  # noqa: BLE001 - reported per file
            with plan["lock"]:
                plan["errors"].append(str(error))

    def run(task: tuple[str, Any]) -> None:
        kind, payload = task
        if kind == "file":
            try:
                _record_file(worker(payload))
            except Exception as error:  # noqa: BLE001 - reported per file
                _record_failure(payload, str(error))
        else:
            chunk_worker(*payload)

    try:
        with ThreadPoolExecutor(max_workers=max(1, int(concurrency))) as pool:
            futures = [pool.submit(run, task) for task in tasks]
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as error:  # noqa: BLE001 - already reported
                    result["errors"].append(str(error))
        for plan in plans.values():
            # ``_assemble`` runs after the last chunk marks itself done, so a
            # failure there must also be reported rather than silently turning
            # into fetched==0, failed==0.
            if plan["errors"]:
                _record_failure(plan["item"], plan["errors"][0])
    finally:
        stop_sampler.set()
        client.close()

    state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    state["result"] = {key: result[key] for key in
                       ("fetched", "failed", "files_pending", "bytes_pending")}
    _atomic_write(state_path, _public_state(state))
    result["state_file"] = str(state_path)
    result["done"] = result["failed"] == 0 and result["fetched"] == len(queue)
    return result
