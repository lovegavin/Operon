"""Acquire the files of a library asset plan (docs/protocol/asset-plan.md).

Transfer into private staging files. Publish only complete files matching
the declared lengths and digests. The ledger is a hint for resuming transfers.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import ssl
import stat
import statistics
import threading
import time
import urllib.parse
from uuid import uuid4
from collections import Counter, defaultdict
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Iterable

import httpx

from ..engine.fs import FileLock, atomic_json
from . import official
from .errors import AssetError
from .materialize import _file_sha256
from .sources import supply_files
from .store import AssetStore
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


def _private_file(path: Path) -> None:
    """Refuse to write bookkeeping or partial data through an existing link."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise AssetError("asset_path_denied", f"Not a private transfer file: {path.name}")


def _selector(entry):
    return entry["id"], entry.get("platform", "any"), entry.get("version", "")


def _download_layout(entries):
    """Resolve the entire plan before slicing so partial fetches use the same paths."""
    from ..graphs.bindings import _filename

    counts = Counter(entry["id"] for entry in entries)
    layout = {}
    seen = set()
    for entry in entries:
        key = _selector(entry)
        name = key[0] if counts[key[0]] == 1 else "@".join(key)
        try:
            _filename(key[0], "asset id")
            _filename(name, "transfer directory")
        except ValueError as exc:
            raise AssetError("asset_path_denied", "Invalid transfer directory") from exc
        if name.casefold() in seen:
            raise AssetError("asset_plan_conflict", "Multiple entries share a transfer directory")
        seen.add(name.casefold())
        layout[key] = name
    return layout


def _entry_files(entry: dict[str, Any], *, layout=None, single_file=False) -> list[dict[str, Any]]:
    return supply_files(entry, layout=layout, single_file=single_file)[0]


def _file_target(destination: Path, item: dict[str, Any]) -> Path:
    from ..graphs.bindings import _filename

    try:
        _filename(item["entry"], "asset id")
        _filename(item.get("directory", item["entry"]), "transfer directory")
        _filename(item["path"], "asset filename")
    except ValueError as exc:
        raise AssetError("asset_path_denied", "Invalid asset destination") from exc
    if item["entry"].casefold().startswith(".fetch-") or item["path"].casefold() == ".fetch-chunks":
        raise AssetError("asset_path_denied", "Reserved transfer filename")
    parent = destination / item.get("directory", item["entry"])
    AssetStore._check_directory(parent)
    target = parent / item["path"]
    if (target.is_symlink() or target.resolve() != target.absolute()
            or (target.exists() and not target.is_file())):
        raise AssetError("asset_path_denied", "Unexpected link in asset destination")
    return target


def _file_limits(plan):
    return {item["id"]: {key: value for key, value in item["selector"].items()
                          if key in ("min_bytes", "max_bytes")}
            for item in (plan.get("source") or {}).get("files", [])}


def _size_matches(item, observed):
    return (item.get("size") in (None, observed)
            and item.get("min_bytes", 0) <= observed <= item.get("max_bytes", observed))


def _download_one(item: dict[str, Any], part: Path, *, client: httpx.Client,
                  on_progress: Callable[[dict[str, Any]], None] | None,
                  live: dict[str, int]) -> None:
    declared = item.get("size")
    have = part.stat().st_size if part.exists() else 0
    if declared is not None and have >= declared:
        have = 0
    for attempt in range(2):
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with official.stream(client, item, item["url"], headers) as response:
                if have and response.status_code == 416:
                    if attempt:
                        raise AssetError("asset_range_invalid", "Continuation refused")
                    have = 0
                    continue
                response.raise_for_status()
                length = response.headers.get("content-length", "")
                if response.status_code == 200:
                    have = 0
                elif response.status_code == 206 and have:
                    span = response.headers.get("content-range", "")
                    total = span.rsplit("/", 1)[-1]
                    if (not total.isdigit() or int(total) <= have
                            or span != f"bytes {have}-{int(total) - 1}/{total}"
                            or declared not in (None, int(total))):
                        raise AssetError("asset_range_invalid", "Wrong continuation range")
                    declared = int(total)
                else:
                    raise AssetError("asset_range_invalid", "Unexpected partial response")
                if length.isdigit() and (declared not in (None, have + int(length))
                                         or not _size_matches(item, have + int(length))):
                    raise AssetError("asset_size_mismatch", "Unexpected payload length")
                with part.open("ab" if have else "wb") as stream:
                    for piece in response.iter_bytes(CHUNK):
                        have += len(piece)
                        if (declared is not None and have > declared) or have > item.get("max_bytes", have):
                            raise AssetError("asset_size_mismatch", "Payload exceeds declared length")
                        stream.write(piece)
                        live["bytes"] += len(piece)
                        if on_progress and have % (64 * CHUNK) < CHUNK:
                            on_progress({"event": "bytes", **item, "bytes_done": have})
                if declared is not None and declared != have:
                    raise AssetError("asset_size_mismatch", "Incomplete payload")
                return
        except httpx.TransportError:
            if attempt:
                raise
            have = part.stat().st_size if part.exists() else 0


# ---------------------------------------------------------------------------
# chunked files


def _host_skip_list() -> list[str]:
    """Hosts excluded for this run via OPERONSI_FETCH_SKIP_HOSTS (comma list)."""
    raw = os.environ.get("OPERONSI_FETCH_SKIP_HOSTS", "")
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
    except (OSError, ValueError, TypeError, AttributeError):
        return set(), {}


def _covered_chunk_bytes(done: set[int], parts: dict[int, dict[int, int]],
                         total: int) -> int:
    """Bytes covered by completed chunks and per-sub-range offsets."""
    if total <= 0:
        return 0
    count = _chunk_count(total, max(4, int(os.environ.get("OPERONSI_FETCH_CHUNK_MIN", CHUNK_MIN))))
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
        piece = max(1, min(int(os.environ.get("OPERONSI_FETCH_SUBRANGES", "8")), span // (8 * CHUNK) or 1))
        sub = (span + piece - 1) // piece
        for part in range(piece):
            seg_begin = begin + part * sub
            seg_end = min(finish, seg_begin + sub - 1)
            offset = chunk_parts.get(part)
            if offset is None:
                continue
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
    count = _chunk_count(total, max(4, int(os.environ.get("OPERONSI_FETCH_CHUNK_MIN", CHUNK_MIN))))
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
    atomic_json(path, payload)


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
        handle, name = tempfile.mkstemp(prefix=".operonsi-sparsecheck-", suffix=".tmp",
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
    """Create a sparse staging file without allocating its unwritten regions."""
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
    """Fetch one chunk range using several parallel sub-range connections."""
    url = url or item["url"]
    _ensure_chunk_file(target, total)
    size = end - start + 1
    parts = int(os.environ.get("OPERONSI_FETCH_SUBRANGES", "8"))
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
        with official.stream(client, item, url, headers) as response:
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
                if isinstance(error, AssetError) or attempt == 2:
                    break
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


def _assemble(item: dict[str, Any], part: Path, members=()) -> dict[str, Any]:
    """Check the completed staged file before replacing any existing target."""
    got = part.stat().st_size
    if members:
        eligible = next((member for member in members if _size_matches(member, got)), None)
        if eligible is None:
            raise AssetError("asset_size_mismatch", f"{item['path']}: unexpected length")
        item = {**eligible, "url": item["url"]}
    elif not _size_matches(item, got):
        raise AssetError("asset_size_mismatch", f"{item['path']}: unexpected length")
    digest = _file_sha256(part)
    if item.get("sha256") and item["sha256"] != digest:
        raise AssetError("asset_signature_invalid", f"{item['path']}: unexpected digest")
    target = Path(item["target"])
    target.parent.mkdir(parents=True, exist_ok=True)
    _file_target(target.parent.parent, item)
    previous = _chunk_progress_path(target)
    AssetStore._check_directory(previous.parent)
    _private_file(previous)
    previous.unlink(missing_ok=True)
    _replace_with_retry(part, target)
    return {**item, "status": "done", "bytes": got, "sha256": digest,
            "verified": bool(item.get("sha256")), "finished_at": _now()}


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
            handle.write(json.dumps({"t": int(time.time()), "bytes": int(total),
                                     "transfer": state["transfer"]}) + "\n")
    except OSError:
        pass


def _record_sample(state: dict[str, Any], live: dict[str, int] | None = None) -> None:
    _append_sample(state, _state_bytes(state, live))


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


def _sampler(state: dict, stop: threading.Event, live: dict) -> None:
    # Use a fixed starting count. Live already includes each resumed chunk's
    # new bytes, so adding the changing ledger here would double count them.
    while not stop.wait(60.0):
        _record_sample(state, live)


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


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _load_state(dest: Path, plan: dict) -> dict:
    path = dest / ".fetch-state.json"
    _private_file(path)
    try:
        state = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    if (not isinstance(state, dict) or not isinstance(state.get("files"), dict)
            or state.get("plan_id") != plan.get("plan_id")
            or state.get("content_sha256") != plan.get("content_sha256")):
        return {}
    return state


def _plan_files(entries: list[dict], dest: Path, *, layout=None, limits=None) -> tuple[list[dict], int]:
    if layout is None:
        layout = _download_layout(entries)
    items = []
    targets = set()
    link_files = 0
    for entry in entries:
        single_file = entry["id"] in (limits or {})
        if single_file and any(source["kind"] == "local" for source in entry.get("sources", ())):
            link_files += 1
            continue
        files, links = supply_files(entry, layout=layout, single_file=single_file)
        link_files += len(links)
        if not files and not links:
            raise AssetError("asset_source_missing", f"{entry['id']}: no download source")
        for item in files:
            target = _file_target(dest, item)
            key = target.as_posix().casefold()
            if key in targets:
                raise AssetError("asset_plan_conflict", "Multiple files share a transfer path")
            targets.add(key)
            if item.get("mirror_size_mismatch"):
                raise AssetError("asset_plan_conflict", "Mirrors disagree on the file length")
            items.append({**item, **(limits or {}).get(entry["id"], {}), "target": target.as_posix()})
    return items, link_files


def _payload_key(item: dict) -> tuple:
    # Without a pin only the very same source selection may share a download.
    if item.get("sha256"):
        return ("sha256", item["sha256"], item.get("size"))
    return ("urls", item["url"], tuple(item.get("mirrors", [])), item.get("size"))


def _intact(item: dict, record: dict) -> bool:
    if not isinstance(record, dict) or record.get("status") != "done":
        return False
    if not item.get("sha256") and record.get("url") not in [item["url"], *item.get("mirrors", [])]:
        return False
    target = Path(item["target"])
    try:
        if not target.is_file() or target.stat().st_size != record.get("bytes"):
            return False
        if not _size_matches(item, record["bytes"]):
            return False
        digest = record.get("sha256")
        return bool(digest and item.get("sha256") in (None, digest) and _file_sha256(target) == digest)
    except OSError:
        return False


def _stage(item: dict, chunks: int) -> Path:
    # Keep a pooled mirror's partial file with the entry that declared its URL.
    stage_target = item.get("source_targets", {}).get(item["url"], item["target"])
    target = Path(stage_target)
    directory = target.parent.parent / ".fetch-parts"
    AssetStore._check_directory(directory)
    AssetStore._check_directory(directory / ".fetch-chunks")
    identity = [stage_target, item["url"], item.get("sha256"), item.get("size"),
                chunks, os.environ.get("OPERONSI_FETCH_SUBRANGES", "8")]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    part = directory / (key + ".part")
    _private_file(part)
    _private_file(_chunk_progress_path(part))
    return part


def _partial_bytes(item: dict) -> int:
    total = item.get("size") or 0
    minimum = max(4, int(os.environ.get("OPERONSI_FETCH_CHUNK_MIN", CHUNK_MIN)))
    count = _chunk_count(total, minimum)
    progress = 0
    for url in (item["url"], *item.get("mirrors", [])):
        selected = {**item, "url": url}
        part = _stage(selected, 1)
        if part.is_file():
            progress = max(progress, part.stat().st_size)
        if count > 1:
            part = _stage(selected, count)
            if part.is_file():
                progress = max(progress, ledger_covered(part, total))
    limit = total if item.get("size") is not None else item.get("max_bytes", progress)
    return min(progress, limit)


def _chunked(item: dict, part: Path, count: int, workers: int, client: httpx.Client,
             live: dict, on_progress) -> None:
    total = item["size"]
    guard = threading.Lock()
    done, parts = _resumable_chunk_progress(part, total) if part.is_file() else (set(), {})
    _ensure_chunk_file(part, total)
    step = (total + count - 1) // count
    last_save = 0.0

    def download(index: int) -> None:
        with guard:
            offsets = parts.setdefault(index, {})

        def progress(number: int, offset: int = -1) -> None:
            nonlocal last_save
            with guard:
                offsets[number] = offset
                if offset == -1 or time.monotonic() - last_save > 2:
                    _save_chunk_progress(part, total, done, parts)
                    last_save = time.monotonic()

        begin = index * step
        try:
            _download_chunk(item, part, index, begin, min(total - 1, begin + step - 1),
                            client=client, total=total, live=live, on_progress=on_progress,
                            parts_done=offsets, on_part=progress, on_part_progress=progress)
        except Exception:
            with guard:
                _save_chunk_progress(part, total, done, parts)
            raise
        with guard:
            done.add(index)
            parts.pop(index, None)
            _save_chunk_progress(part, total, done, parts)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(download, i) for i in range(count) if i not in done]
        for future in as_completed(futures):
            future.result()


def _link(item: dict, record: dict) -> dict:
    """Publish a duplicate atomically, including when repairing a broken alias."""
    src = Path(record["target"])
    target = Path(item["target"])
    target.parent.mkdir(parents=True, exist_ok=True)
    _file_target(target.parent.parent, item)
    tmp = target.parent / (".fetch-" + uuid4().hex)
    try:
        try:
            os.link(src, tmp)
        except OSError:
            with src.open("rb") as reader, tmp.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
            mode = "copy_of"
        else:
            mode = "hardlink_of"
        result = _assemble({**item, "sha256": record["sha256"]}, tmp)
        result.update(verified=bool(item.get("sha256")), **{mode: src.as_posix()})
        return result
    finally:
        tmp.unlink(missing_ok=True)


def _pooled_sources(group: list[dict]) -> dict:
    if len(group) == 1:
        return group[0]
    # A pooled URL must still identify the member and mirror that provided it.
    origins = {}
    source_targets = {}
    for item in group:
        for index, url in enumerate((item["url"], *item.get("mirrors", ()))):
            source_targets.setdefault(url, item["target"])
            origins.setdefault(url, {"entry": item["entry"], "platform": item["platform"],
                                     "version": item["version"], "path": item["path"], "source": index})
    pooled = {**group[0], "mirrors": list(origins)[1:], "origins": list(origins.values()),
              "source_targets": source_targets}
    # A single verified digest may satisfy only some of the selected file lengths.
    pooled["min_bytes"] = min(member.get("min_bytes", 0) for member in group)
    if all("max_bytes" in member for member in group):
        pooled["max_bytes"] = max(member["max_bytes"] for member in group)
    else:
        pooled.pop("max_bytes", None)
    return pooled


def _discard_finished_parts(item: dict, count: int, on_progress) -> None:
    # Called under the destination lock, after a verified replacement. Never sweep
    # a directory; a different target may still need its own interrupted copy.
    for url in (item["url"], *item.get("mirrors", ())):
        for chunks in {1, count}:
            try:
                part = _stage({**item, "url": url}, chunks)
                _chunk_progress_path(part).unlink(missing_ok=True)
                part.unlink(missing_ok=True)
            except (AssetError, OSError):
                if on_progress:
                    on_progress({"event": "cleanup_failed", "entry": item["entry"], "path": item["path"]})


def _transfer(item: dict, client: httpx.Client, *, members, sparse: bool, workers: int, resume: bool,
              live: dict, on_progress, skipped: list[str], attempts: list[dict]) -> dict:
    size = int(item.get("size") or 0)
    minimum = max(4, int(os.environ.get("OPERONSI_FETCH_CHUNK_MIN", CHUNK_MIN)))
    count = _chunk_count(size, minimum) if sparse else 1
    error = AssetError("asset_source_skipped", "All sources were excluded")
    for index, url in enumerate([item["url"], *item.get("mirrors", [])]):
        origin = item["origins"][index] if "origins" in item else {"source": index}
        row = {**origin, "status": "failed"}
        attempts.append(row)
        if _host_skipped(url, skipped):
            row["status"] = "skipped"
            continue
        selected = {**item, "url": url}
        for chunks in ([count, 1] if count > 1 else [1]):
            part = _stage(selected, chunks)
            ledger = _chunk_progress_path(part)
            part.parent.mkdir(parents=True, exist_ok=True)
            if not resume:
                part.unlink(missing_ok=True)
                ledger.unlink(missing_ok=True)
            try:
                resuming = resume and part.is_file() and part.stat().st_size > 0
                if chunks > 1:
                    _chunked(selected, part, chunks, workers, client, live, on_progress)
                else:
                    _download_one(selected, part, client=client, live=live, on_progress=on_progress)
                try:
                    result = _assemble(selected, part, members)
                except AssetError as exc:
                    if not resuming or exc.code != "asset_signature_invalid":
                        raise
                    # A saved prefix can be corrupt even when the server resumes at the right offset.
                    part.unlink(missing_ok=True)
                    ledger.unlink(missing_ok=True)
                    _download_one(selected, part, client=client, live=live, on_progress=on_progress)
                    result = _assemble(selected, part, members)
                row["status"] = "downloaded"
                _discard_finished_parts(item, count, on_progress)
                return result
            except AssetError as exc:
                error = exc
                ledger.unlink(missing_ok=True)
                part.unlink(missing_ok=True)
                if chunks > 1 and exc.code == "asset_range_invalid":
                    # Servers without byte ranges can still serve the complete payload.
                    continue
            except httpx.HTTPError as exc:
                error = AssetError("asset_unreachable", type(exc).__name__)
            row.update(status="failed", code=error.code)
            break
    raise error


def fetch_assets(plan: dict[str, Any], dest: Path, *, concurrency: int = 8,
                 resume: bool = True, dry_run: bool = False,
                 only: Iterable[str] | None = None, max_entries: int | None = None,
                 installed_data: Path | None = None,
                 on_progress: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    from .plan import require_current_plan

    require_current_plan(plan)
    check_artifact_fields(plan)
    source = plan.get("source") or {}
    if not dry_run and "files" in source and source.get("type") == "capsule":
        raise AssetError("permission_denied", "Deploy capsule files with administrator approval")
    if not dry_run and "files" in source and source.get("packaged"):
        if installed_data is None:
            raise AssetError("permission_denied", "Deploy selected files with administrator approval")
        from .library_files import installed_selection

        # Only the current installed library can supply a complete, unsaved download list.
        current = installed_selection(installed_data, source["library_id"], source["library_version"], None, None)
        if current != {**plan, "created_at": current["created_at"]}:
            raise AssetError("asset_plan_changed", "The installed library changed before download")
        plan = current
    dest = Path(dest).resolve()
    entries = list(plan.get("entries") or [])
    wanted = set(only or ())
    if wanted - {item["id"] for item in entries}:
        raise AssetError("asset_source_missing", "Unknown entry in transfer selection")
    selected = [entry for entry in entries if not wanted or entry["id"] in wanted]
    if max_entries is not None:
        if max_entries < 1:
            raise AssetError("asset_plan_invalid", "Expected a positive entry count")
        selected = selected[:max_entries]
    layout = _download_layout(entries)
    limits = _file_limits(plan)
    items, link_files = _plan_files(selected, dest, layout=layout, limits=limits)
    if not items:
        raise AssetError("asset_plan_empty", "No downloadable files selected")
    lock = dest / ".fetch-lock"
    _private_file(lock)
    _private_file(dest / ".fetch-samples.jsonl")
    def notify(event: dict) -> None:
        if on_progress is not None:
            try:
                on_progress(event)
            except Exception:
                # Progress consumers cannot change the transfer outcome.
                pass

    with nullcontext() if dry_run else FileLock(lock, timeout=30):
        state = _load_state(dest, plan)
        records = state.setdefault("files", {})
        state.update(schema=STATE_SCHEMA, plan_id=plan.get("plan_id"), dest=str(dest),
                     content_sha256=plan.get("content_sha256"), started_at=_now())
        available = {}
        pending = defaultdict(list)
        for item in items:
            key = _payload_key(item)
            previous = records.get(item["target"])
            if resume and _intact(item, previous):
                available[key] = {**previous, "target": item["target"]}
            else:
                pending[key].append(item)
        if resume and len(selected) < len(entries):
            # Consider only current plan paths, never arbitrary paths from the ledger.
            for entry in entries:
                if entry in selected:
                    continue
                for other in _entry_files(entry, layout=layout, single_file=entry["id"] in limits):
                    other.update(limits.get(entry["id"], {}))
                    key = _payload_key(other)
                    if key not in pending or key in available:
                        continue
                    target = _file_target(dest, other).as_posix()
                    previous = records.get(target)
                    if _intact({**other, "target": target}, previous):
                        available[key] = {**previous, "target": target}
        queue = []
        for key, group in pending.items():
            if key in available:
                continue
            queue.append(_pooled_sources(group))
        declared = sum(int(item.get("size") or 0) for item in queue)
        result = {"action": "library_fetch_assets", "dest": str(dest), "plan_id": plan.get("plan_id"),
                  "entries": len(selected), "link_files": link_files,
                  "files_total": len(items), "files_pending": len(queue),
                  "bytes_pending": declared, "skipped": len(items) - len(queue), "linked": 0,
                  "fetched": 0, "failed": 0, "errors": [], "done": dry_run, "dry_run": dry_run}
        if dry_run:
            return result
        _run_transfers(items, pending, available, queue, dest, state, result,
                       max(1, concurrency), resume, notify, follow_redirects=installed_data is None)
        return result


def _run_transfers(items, pending, available, queue, dest, state, result, concurrency, resume, on_progress,
                   *, follow_redirects):
    path = dest / ".fetch-state.json"
    records = state["files"]
    result["state_file"] = str(path)
    skipped = _host_skip_list()
    downloaded, aliases = set(), set()
    if queue:
        free = shutil.disk_usage(dest).free
        partial = sum(_partial_bytes(item) for item in queue) if resume else 0
        required = max(0, result["bytes_pending"] - partial) + DISK_MARGIN
        if free < required:
            raise AssetError("asset_disk_full", f"Need {required} bytes including reserve, free {free}")
    for group in pending.values():
        for item in group:
            records[item["target"]] = {**item, "status": "pending"}
    state.pop("result", None)
    state.pop("samples", None)
    state["transfer"] = uuid4().hex

    def save() -> None:
        state["updated_at"] = _now()
        atomic_json(path, state)

    def failure(item: dict, error: Exception, attempts: list) -> None:
        message = str(error)
        result["failed"] += 1
        result["errors"].append(f"{item['directory']}/{item['path']}: {message}")
        records[item["target"]] = {**item, "status": "failed", "error": message, "attempts": attempts}
        if on_progress:
            on_progress({"event": "failed", **item, "error": message})

    def publish_aliases(source: dict, group: list) -> None:
        for item in group:
            try:
                linked = _link(item, source)
            except (OSError, AssetError) as exc:
                failure(item, exc, [])
            else:
                aliases.add(item["target"])
                result["linked"] += 1
                records[item["target"]] = linked

    for key, group in pending.items():
        if key in available:
            publish_aliases(available[key], group)
    save()
    if queue:
        def guard(request: httpx.Request) -> None:
            if request.url.scheme != "https" or _host_skipped(str(request.url), skipped):
                raise AssetError("asset_url_rejected", "Expected an allowed HTTPS source")

        bundle = os.environ.get("OPERONSI_ASSET_CA_BUNDLE")
        verify = ssl.create_default_context(cafile=bundle) if bundle else True
        timeout = httpx.Timeout(connect=20.0, read=STALL_TIMEOUT, write=30.0, pool=30.0)
        workers = min(len(queue), concurrency)
        sparse = _sparse_supported(dest)
        stop = threading.Event()
        live = {"bytes": partial}
        state_for_samples = {"_state_path": str(path), "transfer": state["transfer"], "files": dict(records)}
        sampler = threading.Thread(target=_sampler, args=(state_for_samples, stop, live), daemon=True)
        with httpx.Client(verify=verify, timeout=timeout, trust_env=False, follow_redirects=follow_redirects,
                          headers={"Accept-Encoding": "identity"}, event_hooks={"request": [guard]}) as client:
            _record_sample(state_for_samples, live)
            sampler.start()
            try:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = {}
                    for item in sorted(queue, key=lambda row: row.get("size") or 0):
                        attempts = []
                        task = pool.submit(_transfer, item, client, members=pending[_payload_key(item)],
                                           sparse=sparse,
                                           workers=max(1, concurrency // workers), resume=resume, live=live,
                                           on_progress=on_progress, skipped=skipped, attempts=attempts)
                        futures[task] = (item, attempts)
                    for task in as_completed(futures):
                        item, attempts = futures[task]
                        group = pending[_payload_key(item)]
                        try:
                            record = task.result()
                        except Exception as error:
                            for member in group:
                                failure(member, error, attempts if member is group[0] else [])
                        else:
                            record["attempts"] = attempts
                            records[record["target"]] = record
                            downloaded.add(record["target"])
                            result["fetched"] += 1
                            publish_aliases(record, [m for m in group if m["target"] != record["target"]])
                            records[item["target"]]["attempts"] = attempts
                            if on_progress:
                                on_progress({"event": "done", **record, "fetched": result["fetched"],
                                             "total": len(queue)})
                        save()
            finally:
                stop.set()
                sampler.join()
                _record_sample(state_for_samples, live)
    # Recheck all selected bytes after the last transfer, including reused aliases.
    for item in items:
        target = item["target"]
        record = records[target]
        if record["status"] != "done":
            continue
        try:
            _file_target(dest, item)
            if not _intact(item, record):
                raise AssetError("asset_mismatch", "Missing or changed after download")
        except (AssetError, OSError) as error:
            if target in downloaded:
                result["fetched"] -= 1
            if target in aliases:
                result["linked"] -= 1
            failure(item, error, record.get("attempts", []))
    result["done"] = result["failed"] == 0 and all(records[item["target"]]["status"] == "done" for item in items)
    result["verified"] = result["done"] and all(item.get("sha256") for item in items)
    result["transfers"] = [
        {"entry": item["entry"], "path": item["path"], "platform": item["platform"],
         "version": item["version"], "attempts": records[item["target"]].get("attempts", [])}
        for item in queue
    ]
    result["skipped_hosts"] = sum(
        attempt.get("status") == "skipped"
        for item in queue for attempt in records[item["target"]].get("attempts", []))
    state["result"] = {key: result[key] for key in ("fetched", "failed", "files_pending", "bytes_pending")}
    save()
