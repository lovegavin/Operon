"""Fixed-root tree registry and endpoint publication (design 2.5).

One fixed root holds several installed trees under ``versions/<version>-<tree_fp>/``.
``trees.json`` is the registry; ``run/<tree_fp>.json`` is the endpoint of a running
tree.  ``tree_fp`` is ``tf-`` + ``sha256(machine_id + install_uuid)[:32]``, exactly
as the Windows installer computes it, so Python and the installer agree on names.
There is no host-wide single-instance lease: concurrency is bounded per sandbox by
its lease, and any number of trees of any version may be active at once.
"""

import hashlib
import json
import os
import time

TREE_FP_PREFIX = "tf-"
TREE_FP_CHARS = 32
TREES_SCHEMA = "trees/1"
TREE_STATES = frozenset({"active", "retired", "revoked"})


class TreeRegistryError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


def machine_id(root):
    """Stable per fixed root; the installer creates it first and Python reuses it."""
    path = os.path.join(str(root), "data", "machine_id")
    if os.path.isfile(path):
        value = open(path, encoding="utf-8").read().strip()
        if value:
            return value
    os.makedirs(os.path.dirname(path), exist_ok=True)
    value = hashlib.sha256(os.urandom(32)).hexdigest()
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(value + "\n")
    return value


def compute_tree_fp(machine, install_uuid):
    """``tf-`` + first 32 hex of sha256(machine_id + install_uuid)."""
    if not machine or not install_uuid:
        raise TreeRegistryError("tree_bad_identifier", "machine id and install uuid are required")
    digest = hashlib.sha256((str(machine) + str(install_uuid)).encode("utf-8")).hexdigest()
    return TREE_FP_PREFIX + digest[:TREE_FP_CHARS]


def tree_name(version, tree_fp):
    """Directory name of one tree: ``<version>-<tree_fp>``."""
    if not version or not str(tree_fp).startswith(TREE_FP_PREFIX):
        raise TreeRegistryError("tree_bad_identifier", "version and tf- fingerprint are required")
    return f"{version}-{tree_fp}"


def install_uuid():
    return hashlib.sha256(os.urandom(32)).hexdigest()[:32]


class TreeRegistry:
    def __init__(self, root):
        self.root = str(root)
        self.data_root = os.path.join(self.root, "data")
        self.versions_root = os.path.join(self.root, "versions")
        self.run_root = os.path.join(self.root, "run")
        self.registry_path = os.path.join(self.root, "trees.json")

    # -- files -----------------------------------------------------------
    def _load(self):
        if not os.path.isfile(self.registry_path):
            return {"schema": TREES_SCHEMA, "machine_id": machine_id(self.root), "trees": []}
        document = json.load(open(self.registry_path, encoding="utf-8"))
        document.setdefault("trees", [])
        # The Windows installer writes the same registry as ``operon-trees/1``
        # (flat entries with tree_fp/version/path/state); accept both schemas and
        # never rewrite the schema tag, so Python additions keep the file readable
        # by the installer.
        if document.get("schema") not in (TREES_SCHEMA, "operon-trees/1"):
            document["schema"] = TREES_SCHEMA
        document.setdefault("machine_id", machine_id(self.root))
        return document

    def _save(self, document):
        os.makedirs(self.root, exist_ok=True)
        temp = self.registry_path + ".new"
        with open(temp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(document, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp, self.registry_path)

    # -- installation ----------------------------------------------------
    def add(self, version, payload_sha256, install_uuid_value, state="active",
            exposed_port=None, capabilities=None):
        tree_fp = compute_tree_fp(machine_id(self.root), install_uuid_value)
        directory = tree_name(version, tree_fp)
        path = os.path.join(self.root, "versions", directory)
        if not os.path.isdir(path):
            raise TreeRegistryError("tree_missing", f"version tree {directory} is not installed")
        document = self._load()
        if any(item["tree_fp"] == tree_fp for item in document["trees"]):
            raise TreeRegistryError("tree_exists", f"tree {tree_fp} is already registered")
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        document["trees"].append({
            "tree_fp": tree_fp, "version": version, "path": directory,
            "payload_sha256": payload_sha256, "install_uuid": install_uuid_value,
            "state": state, "platform": "windows-x86_64",
            "exposed_port": exposed_port, "capabilities": capabilities or {},
            "node_ids": [], "headroom": [], "registered_at": now, "last_used_at": None,
        })
        self._save(document)
        return tree_fp

    def tree(self, tree_fp):
        for item in self._load()["trees"]:
            if item["tree_fp"] == tree_fp:
                return dict(item)
        raise TreeRegistryError("tree_unknown", f"tree {tree_fp} is not registered")

    def trees(self, state=None):
        values = [dict(item) for item in self._load()["trees"]]
        if state is not None:
            values = [item for item in values if item["state"] == state]
        return values

    def set_state(self, tree_fp, state):
        if state not in TREE_STATES:
            raise ValueError(f"unknown tree state {state}")
        document = self._load()
        found = False
        for item in document["trees"]:
            if item["tree_fp"] == tree_fp:
                item["state"] = state
                found = True
        if not found:
            raise TreeRegistryError("tree_unknown", f"tree {tree_fp} is not registered")
        self._save(document)
        return self.tree(tree_fp)

    def forget(self, tree_fp):
        document = self._load()
        kept = [item for item in document["trees"] if item["tree_fp"] != tree_fp]
        if len(kept) == len(document["trees"]):
            raise TreeRegistryError("tree_unknown", f"tree {tree_fp} is not registered")
        document["trees"] = kept
        self._save(document)

    # -- running endpoints ----------------------------------------------
    def publish(self, tree_fp, port, capabilities, headroom, pid=None):
        os.makedirs(self.run_root, exist_ok=True)
        path = os.path.join(self.run_root, tree_fp + ".json")
        payload = {"tree_fp": tree_fp, "port": int(port), "pid": pid,
                   "capabilities": capabilities, "headroom": list(headroom or []),
                   "published_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        temp = path + ".new"
        with open(temp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp, path)
        return payload

    def unpublish(self, tree_fp):
        path = os.path.join(self.run_root, tree_fp + ".json")
        if os.path.isfile(path):
            os.remove(path)

    def endpoints(self):
        if not os.path.isdir(self.run_root):
            return []
        values = []
        for name in sorted(os.listdir(self.run_root)):
            if not name.endswith(".json"):
                continue
            try:
                values.append(json.load(open(os.path.join(self.run_root, name), encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return values
