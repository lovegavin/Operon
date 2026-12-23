"""Asset index (``index.json``): one record per verified, materialised entry."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .errors import AssetError
from .manifest import strict_loads

INDEX_SCHEMA = "asset-index/1"


class AssetIndex:
    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root)

    @property
    def path(self) -> Path:
        return self.root / "index.json"

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema": INDEX_SCHEMA, "updated_at": None, "entries": {}}
        document = strict_loads(self.path.read_text(encoding="utf-8"))
        if (not isinstance(document, dict) or document.get("schema") != INDEX_SCHEMA
                or not isinstance(document.get("entries"), dict)
                or not all(isinstance(entry, dict) for entry in document["entries"].values())):
            raise AssetError("asset_index_invalid", "asset index is corrupt")
        return document

    def save(self, document: Mapping[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = dict(document)
        payload["schema"] = INDEX_SCHEMA
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)

    def register(self, entry: Mapping[str, Any], path: Path, tree_sha256: str | None,
                 metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
        from .plan import _exclusive

        with _exclusive(self.root):
            return self._register(entry, path, tree_sha256, metadata)

    def _register(self, entry, path, tree_sha256, metadata):
        document = self.load()
        key = f"{entry['kind']}:{entry['id']}:{entry['version']}:{entry.get('platform', 'any')}"
        previous = document["entries"].get(key) or {}
        record = {
            "kind": entry["kind"],
            "id": entry["id"],
            "version": entry["version"],
            "platform": entry.get("platform", "any"),
            "sha256": entry.get("sha256") or tree_sha256 or "",
            "size": entry.get("size", 0),
            "path": str(path),
            "tree_sha256": tree_sha256,
        }
        for name, value in (metadata or {}).items():
            record[name] = value
        record["references"] = list(previous.get("references", []))
        record["last_used_at"] = previous.get("last_used_at") or _now()
        document["entries"][key] = record
        self.save(document)
        return record

    def lookup(self, sha256: str) -> dict[str, Any] | None:
        for record in self.load()["entries"].values():
            if record.get("sha256") == sha256:
                return record
        return None

    def remove(self, key: str) -> None:
        document = self.load()
        document["entries"].pop(key, None)
        self.save(document)

    def touch(self, sha256: str, workspace: str, now: str | None = None) -> dict[str, Any] | None:
        """Record that a workspace now references the entry (D5 refcount)."""
        document = self.load()
        for record in document["entries"].values():
            if record.get("sha256") != sha256:
                continue
            references = record.setdefault("references", [])
            if workspace not in references:
                references.append(workspace)
            record["last_used_at"] = now or _now()
            self.save(document)
            return record
        return None

    def release(self, sha256: str, workspace: str) -> bool:
        document = self.load()
        changed = False
        for record in document["entries"].values():
            if record.get("sha256") != sha256:
                continue
            references = record.setdefault("references", [])
            if workspace in references:
                references.remove(workspace)
                changed = True
        if changed:
            self.save(document)
        return changed


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
