"""Fixed-root tree registry and endpoint publication (design 2.5).

One fixed root holds several installed trees under `versions/<version>-<tree_fp>/`.
`trees.json` is the registry; `run/<tree_fp>.json` is the endpoint of a running
tree. Install adds a tree, upgrade switches `current`, and no tree is deleted
unless `forget` is explicit. There is no host-wide single-instance lease.
"""

import hashlib
import json
import os
import time


class TreeRegistryError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


def machine_fingerprint(root):
    """Stable per fixed root; created once and kept across reinstalls."""
    path = os.path.join(str(root), "data", "machine_id")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.isfile(path):
        return open(path, encoding="utf-8").read().strip()
    value = hashlib.sha256(os.urandom(32)).hexdigest()
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(value + "\n")
    return value


def compute_tree_fp(version, payload_sha256, machine_id):
    return hashlib.sha256(
        ("tree-v1\n" + version + "\n" + payload_sha256 + "\n" + machine_id).encode()
    ).hexdigest()


def tree_name(version, tree_fp):
    return version + "-" + tree_fp


class TreeRegistry:
    def __init__(self, fixed_root):
        self.root = str(fixed_root)
        self.path = os.path.join(self.root, "trees.json")

    def _load(self):
        if not os.path.isfile(self.path):
            return {"schema": "trees/1", "fixed_root": self.root, "trees": {}}
        return json.load(open(self.path, encoding="utf-8"))

    def _save(self, payload):
        self.path and os.makedirs(self.root, exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, self.path)

    def trees(self):
        return dict(self._load()["trees"])

    def get(self, tree_fp):
        tree = self._load()["trees"].get(tree_fp)
        if tree is None:
            raise TreeRegistryError("unknown_tree", tree_fp)
        return tree

    def register(self, version, payload_sha256, app_root, exposed_port=0,
                 capabilities=None, headroom=None, state="active", now=None):
        payload = self._load()
        tree_fp = compute_tree_fp(version, payload_sha256, payload.get("machine_id") or machine_fingerprint(self.root))
        if tree_fp in payload["trees"]:
            raise TreeRegistryError("tree_exists", tree_fp)
        payload["trees"][tree_fp] = {
            "tree_fp": tree_fp,
            "version": version,
            "payload_sha256": payload_sha256,
            "app_root": str(os.path.abspath(app_root)),
            "state": state,
            "installed_at": now or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "exposed_port": int(exposed_port),
            "capabilities": dict(capabilities or {}),
            "headroom": list(headroom or []),
        }
        payload.setdefault("machine_id", machine_fingerprint(self.root))
        self._save(payload)
        self._publish_endpoint(payload["trees"][tree_fp])
        return payload["trees"][tree_fp]

    def retire(self, tree_fp):
        payload = self._load()
        self._require(payload, tree_fp)
        payload["trees"][tree_fp]["state"] = "retired"
        payload["trees"][tree_fp]["retired_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._save(payload)
        self._write_run(tree_fp)
        return payload["trees"][tree_fp]

    def activate(self, tree_fp):
        payload = self._load()
        self._require(payload, tree_fp)
        payload["trees"][tree_fp]["state"] = "active"
        self._save(payload)
        return payload["trees"][tree_fp]

    def forget(self, tree_fp, active_leases=0):
        if active_leases:
            raise TreeRegistryError("tree_busy", "tree has an active lease")
        payload = self._load()
        self._require(payload, tree_fp)
        payload["trees"].pop(tree_fp)
        self._save(payload)
        try:
            os.remove(self._run_path(tree_fp))
        except OSError:
            pass
        return "unregistered"

    def _require(self, payload, tree_fp):
        if tree_fp not in payload["trees"]:
            raise TreeRegistryError("unknown_tree", tree_fp)

    def _run_path(self, tree_fp):
        return os.path.join(self.root, "run", tree_fp + ".json")

    def _publish_endpoint(self, tree):
        directory = os.path.join(self.root, "run")
        os.makedirs(directory, exist_ok=True)
        endpoint = {
            "schema": "tree-endpoint/1",
            "tree_fp": tree["tree_fp"],
            "version": tree["version"],
            "app_root": tree["app_root"],
            "exposed_port": tree["exposed_port"],
            "state": tree["state"],
            "capabilities": tree["capabilities"],
            "headroom": tree["headroom"],
            "compute_score": float(min(tree["headroom"])) if tree["headroom"] else 0.0,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        temporary = self._run_path(tree["tree_fp"]) + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(endpoint, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, self._run_path(tree["tree_fp"]))

    def _write_run(self, tree_fp):
        self._publish_endpoint(self._load()["trees"][tree_fp])
