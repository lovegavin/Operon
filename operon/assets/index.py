"""Asset index (``index.json``): one record per verified, materialised entry."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from ..engine.fs import FileLock, atomic_json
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
        return self.decode(self.path.read_bytes())

    @staticmethod
    def decode(raw: bytes) -> dict[str, Any]:
        document = strict_loads(raw)
        if (not isinstance(document, dict) or document.get("schema") != INDEX_SCHEMA
                or not isinstance(document.get("entries"), dict)
                or not all(isinstance(entry, dict) for entry in document["entries"].values())):
            raise AssetError("asset_index_invalid", "asset index is corrupt")
        return document

    def lock(self):
        return FileLock(self.root / ".index.lock", timeout=30)

    def save(self, document: Mapping[str, Any]) -> None:
        with self.lock():
            payload = dict(document)
            payload["schema"] = INDEX_SCHEMA
            payload["updated_at"] = _now()
            atomic_json(self.path, payload)

    def register(self, entry: Mapping[str, Any], path: Path, tree_sha256: str | None,
                 metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
        with self.lock():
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
        if record.keys() & (metadata or {}).keys():
            raise AssetError("asset_index_invalid", "Metadata cannot replace the verified identity")
        record.update(metadata or {})
        location = os.path.normcase(os.path.abspath(path))
        references = set(previous.get("references", []))
        if references and previous.get("sha256") != record["sha256"]:
            raise AssetError("asset_in_use", "Release the referenced artifact before replacing its contents")
        for other_key, other in document["entries"].items():
            if other_key == key:
                continue
            other_path = other.get("path")
            if isinstance(other_path, str) and os.path.normcase(os.path.abspath(other_path)) == location:
                raise AssetError("asset_install_target_exists", "Another asset already owns this location")
            if record["sha256"] and other.get("sha256") == record["sha256"]:
                references.update(other.get("references", []))
        record["references"] = sorted(references)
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
        with self.lock():
            document = self.load()
            if (document["entries"].get(key) or {}).get("references"):
                raise AssetError("asset_in_use", "Cannot remove a referenced artifact")
            if document["entries"].pop(key, None) is not None:
                self.save(document)

    def touch(self, sha256: str, workspace: str, now: str | None = None) -> dict[str, Any] | None:
        """Keep all installed copies of the referenced digest until release."""
        with self.lock():
            document = self.load()
            matches = [row for row in document["entries"].values() if row.get("sha256") == sha256]
            if not matches:
                return None
            stamp = now or _now()
            for record in matches:
                references = record.setdefault("references", [])
                if workspace not in references:
                    references.append(workspace)
                record["last_used_at"] = stamp
            self.save(document)
            return matches[0]

    def release(self, sha256: str, workspace: str) -> bool:
        with self.lock():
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
