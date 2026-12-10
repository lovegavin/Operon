"""Fixed-root tree registry (design 2.5, D19).

One fixed root holds every installed tree under
`versions/<APP_VERSION>-<tree_fp>/`; `trees.json` maps `<tree_fp>` to its
record and `run/<tree_fp>.json` publishes a live tree's endpoint.

The on-disk map is shared with the C# installer (`operon-trees/1`), so the
Python reader accepts both that map and an older list document and always
writes the map. Nothing deletes a tree except `forget(..., delete=True)`.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import time
import uuid
from pathlib import Path


TREE_FP_PREFIX = "tf-"


class TreeRegistryError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


def machine_id(root):
    """Stable per fixed root, created once and kept across reinstalls."""
    path = Path(root) / "data" / "machine_id"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    value = hashlib.sha256(os.urandom(32)).hexdigest()
    path.write_text(value + "\n", encoding="utf-8")
    return value


machine_fingerprint = machine_id


def compute_tree_fp(machine, install_uuid_value):
    raw = "tree-v1\n" + str(machine) + "\n" + str(install_uuid_value)
    return TREE_FP_PREFIX + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def tree_name(version, tree_fp):
    return f"{version}-{tree_fp}"


def install_uuid():
    return uuid.uuid4().hex


class TreeRegistry:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.path = self.root / "trees.json"

    def _load(self):
        if not self.path.is_file():
            return {}
        document = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise TreeRegistryError("tree_registry_invalid", "trees.json is not an object")
        trees = document.get("trees")
        if isinstance(trees, dict):
            return {key: dict(value) for key, value in trees.items()
                    if isinstance(value, dict)}
        if isinstance(trees, list):
            entries = {}
            for entry in trees:
                tree_fp = entry.get("tree_fp") or entry.get("id")
                if tree_fp:
                    entries[tree_fp] = dict(entry)
            return entries
        return {key: value for key, value in document.items()
                if key != "schema" and isinstance(value, dict)}

    def _save(self, entries):
        document = {
            "schema": "operon-trees/1",
            "fixed_root": str(self.root),
            "machine_id": machine_id(self.root),
            "trees": entries,
        }
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    def add(self, version, payload_sha256, install_uuid_value, state="active",
            app_root=None, install_path=None):
        entries = self._load()
        tree_fp = compute_tree_fp(machine_id(self.root), install_uuid_value)
        if tree_fp in entries:
            raise TreeRegistryError("tree_exists", tree_fp)
        name = tree_name(version, tree_fp)
        path = Path(install_path) if install_path else self.root / "versions" / name
        if not path.is_dir():
            raise TreeRegistryError("tree_missing", str(path))
        entries[tree_fp] = {
            "app_root": str(app_root or self.root),
            "version": str(version),
            "payload_sha256": str(payload_sha256),
            "install_uuid": str(install_uuid_value),
            "path": str(path),
            "state": state,
            "endpoint": None,
        }
        self._save(entries)
        return tree_fp

    def tree(self, tree_fp):
        entry = self._load().get(tree_fp)
        if entry is None:
            raise TreeRegistryError("tree_unknown", str(tree_fp))
        return dict(entry, tree_fp=tree_fp)

    def trees(self, state=None):
        entries = self._load()
        result = [dict(value, tree_fp=key) for key, value in entries.items()]
        if state is not None:
            result = [item for item in result if item.get("state") == state]
        return sorted(result, key=lambda item: item["tree_fp"])

    def set_public_key(self, tree_fp, public_key_b64):
        entries = self._load()
        if tree_fp not in entries:
            raise TreeRegistryError("tree_unknown", str(tree_fp))
        entries[tree_fp]["public_key_b64"] = str(public_key_b64)
        self._save(entries)
        return self.tree(tree_fp)

    def _tree_path(self, tree_fp, entry):
        raw = str(entry.get("path") or "")
        if raw:
            path = Path(raw)
        else:
            path = self.root / "versions" / tree_name(entry.get("version") or "", tree_fp)
        path = path.resolve()
        if path == self.root.resolve() or self.root.resolve() not in path.parents:
            raise TreeRegistryError("tree_path_invalid", str(path))
        return path

    def set_state(self, tree_fp, state):
        entries = self._load()
        if tree_fp not in entries:
            raise TreeRegistryError("tree_unknown", str(tree_fp))
        entries[tree_fp]["state"] = state
        self._save(entries)
        return self.tree(tree_fp)

    def forget(self, tree_fp, delete=False):
        entries = self._load()
        entry = entries.get(tree_fp)
        if entry is None:
            raise TreeRegistryError("tree_unknown", str(tree_fp))
        if delete:
            path = self._ensure_deletable(tree_fp, entry)
            if path.is_dir():
                shutil.rmtree(path)
            endpoint = self._endpoint_path(tree_fp)
            try:
                endpoint.unlink()
            except FileNotFoundError:
                pass
        entries.pop(tree_fp, None)
        self._save(entries)
        return entry

    def _endpoint_path(self, tree_fp):
        return self.root / "run" / (tree_fp + ".json")

    def _ensure_deletable(self, tree_fp, entry):
        """Only a retired tree, outside the caller's own run, may be deleted."""
        if str(entry.get("state") or "") != "retired":
            raise TreeRegistryError("tree_active", tree_fp + " is not retired")
        path = Path(entry.get("path") or "")
        try:
            resolved = path.resolve()
            root = self.root.resolve()
        except OSError as exc:
            raise TreeRegistryError("tree_path_invalid", str(exc)) from exc
        versions = (root / "versions").resolve()
        if resolved == versions or versions not in resolved.parents:
            raise TreeRegistryError("tree_path_invalid", str(resolved))
        current = root / "current"
        try:
            if current.exists() and current.resolve() == resolved:
                raise TreeRegistryError("tree_is_current", tree_fp)
        except OSError:
            pass
        if self._endpoint_path(tree_fp).exists():
            raise TreeRegistryError("tree_instance_running", tree_fp)
        lease = root / "run" / "trees" / (tree_fp + ".lock")
        if lease.exists():
            try:
                import fcntl
                handle = lease.open("a+")
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    handle.close()
            except ImportError:
                raise TreeRegistryError("tree_instance_running", tree_fp)
            except OSError as exc:
                raise TreeRegistryError("tree_instance_running", tree_fp) from exc
        return resolved

    def publish(self, tree_fp, port, capabilities, headroom, pid=None):
        entries = self._load()
        endpoint = {
            "tree_fp": tree_fp,
            "host": "127.0.0.1",
            "port": int(port),
            "capabilities": dict(capabilities or {}),
            "headroom": list(headroom or []),
            "pid": pid,
            "token": secrets.token_urlsafe(24),
            "updated_at": int(time.time()),
        }
        entry = entries.setdefault(tree_fp, {
            "app_root": str(self.root),
            "version": "",
            "payload_sha256": "",
            "install_uuid": "",
            "path": "",
            "state": "active",
            "endpoint": None,
        })
        if not str(entry.get("path") or ""):
            versions = self.root / "versions"
            matches = [item for item in versions.glob("*-" + tree_fp) if item.is_dir()] if versions.is_dir() else []
            if len(matches) != 1:
                raise TreeRegistryError("tree_path_invalid",
                                        "cannot derive a unique tree directory for " + tree_fp)
            entry["path"] = str(matches[0])
            if not entry.get("version"):
                entry["version"] = matches[0].name.rsplit("-" + tree_fp, 1)[0]
        entry["endpoint"] = endpoint
        self._save(entries)
        run = self.root / "run"
        run.mkdir(parents=True, exist_ok=True)
        target = run / f"{tree_fp}.json"
        target.write_text(json.dumps(endpoint, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return endpoint

    def unpublish(self, tree_fp):
        entries = self._load()
        if tree_fp not in entries:
            raise TreeRegistryError("tree_unknown", str(tree_fp))
        entries[tree_fp]["endpoint"] = None
        self._save(entries)
        try:
            (self.root / "run" / f"{tree_fp}.json").unlink()
        except FileNotFoundError:
            pass

    def endpoints(self):
        return [{"tree_fp": item["tree_fp"], **(item.get("endpoint") or {})}
                for item in self.trees() if item.get("endpoint")]
