"""Synthetic on-disk records, created independently of the retired publisher."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

BASE = datetime(2026, 12, 11, 10, 0, 0, tzinfo=timezone.utc)


def history(root, tree, scope, payload, *, created=BASE, expires=None, revoked=None, latest=True):
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    digest = hashlib.sha256(body).hexdigest()
    identity = {"schema": "plan/1", "tree_fp": tree, "scope": scope, "plan_sha256": digest,
                "plan_id": f"{tree}/{scope}/{digest[:16]}"}
    record = {**identity, "created_at": created.isoformat(), "created_by": "sensitive owner",
              "expires_at": expires.isoformat() if expires else None, "notes": "sensitive note",
              "revoked_at": revoked.isoformat() if revoked else None, "payload": payload}
    if revoked:
        record.update(stale=False, latest=True)
    directory = Path(root) / "pool" / "plans" / tree / scope
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{digest[:16]}.json").write_text(json.dumps(record), encoding="utf-8")
    if latest:
        pointer = {**identity, "updated_at": created.isoformat()}
        (directory / "latest.json").write_text(json.dumps(pointer), encoding="utf-8")
    return record


def token_at(directory, value="temporary-pool-token"):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "token").write_bytes(value.encode("ascii") + b"\n")
    return {"x-pool-token": value}


def snapshot(root):
    return {path.relative_to(root): (path.lstat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
            for path in root.rglob("*")}
