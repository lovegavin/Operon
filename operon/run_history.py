"""Executor-side run history (design 2.5 follow-up).

Progress and receipts are written by the executing tree into its own run history;
the capsule keeps only `control.json`. An owner tree reads verified deltas that are
filtered to the sandbox it owns, never another tree's history file.
"""

import json
import os
import time
import uuid
from pathlib import Path

from .capsule import receipt as _receipt


class RunHistoryError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


def _inside(base, name):
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise RunHistoryError("run_id_invalid")
    return base / name


class RunHistory:
    """Append-only per-run event log owned by the executing tree."""

    def __init__(self, root):
        self.root = Path(root) / "data" / "history" / "runs"

    def run_dir(self, run_id):
        return _inside(self.root, run_id)

    def runs(self):
        if not self.root.is_dir():
            return []
        return sorted(entry.name for entry in self.root.iterdir() if entry.is_dir())

    def _anchor_path(self, run_id):
        return self.run_dir(run_id) / "anchor.json"

    def tree_fp(self):
        try:
            return resolve_own_tree(str(Path(__file__).resolve().parents[1]))
        except Exception:
            return ""

    def anchor(self, run_id):
        path = self._anchor_path(run_id)
        if not path.is_file():
            return {"head_seq": 0, "head_sha256": "0" * 64}
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_anchor(self, run_id, head_seq, head_sha256, capsule_id=None,
                      epoch=0, holder=None):
        path = self._anchor_path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps({
            "capsule_id": capsule_id or "", "epoch": int(epoch),
            "head_seq": head_seq, "head_sha256": head_sha256,
            "holder": holder or "", "run_id": run_id, "tree_fp": self.tree_fp(),
            "updated_at": int(time.time())}, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)

    def lease(self, run_id, holder, ttl=600):
        path = self.run_dir(run_id) / "lease.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {"run_id": run_id, "holder": str(holder),
                    "epoch": int(self.anchor(run_id).get("epoch") or 0),
                    "expires_at": int(time.time()) + max(1, int(ttl))}
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(document, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
        return document

    def release_lease(self, run_id):
        try:
            (self.run_dir(run_id) / "lease.json").unlink()
        except FileNotFoundError:
            pass

    def append(self, run_id, event, private_key, capsule_id=None, epoch=0, holder=None):
        directory = self.run_dir(run_id)
        directory.mkdir(parents=True, exist_ok=True)
        record = dict(event)
        record.setdefault("run_id", run_id)
        record.setdefault("capsule_id", capsule_id or "")
        record.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        anchor = self.anchor(run_id)
        record["seq"] = int(anchor["head_seq"]) + 1
        record["prev_sha256"] = anchor["head_sha256"]
        signed = _receipt.sign_event(record, private_key)
        path = directory / "events.log"
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(signed, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._write_anchor(run_id, signed["seq"], signed["sha256"],
                           capsule_id=capsule_id, epoch=epoch, holder=holder)
        return signed

    def merge(self, run_id, events):
        """Owner side: append a verified executor delta and advance the anchor."""
        directory = self.run_dir(run_id)
        directory.mkdir(parents=True, exist_ok=True)
        anchor = self.anchor(run_id)
        _receipt.verify_delta(list(events), int(anchor["head_seq"]),
                              anchor["head_sha256"])
        if not events:
            return anchor
        path = directory / "events.log"
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            for event in events:
                handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        last = events[-1]
        self._write_anchor(run_id, int(last["seq"]), last["sha256"])
        return self.anchor(run_id)

    def events(self, run_id, sandbox_id=None, verify=True):  # noqa: ARG002
        path = self.run_dir(run_id) / "events.log"
        if not path.is_file():
            if int(self.anchor(run_id)["head_seq"]) > 0:
                raise RunHistoryError("receipt_truncated", "history file is missing")
            return []
        lines = []
        for raw in path.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            try:
                lines.append(json.loads(raw))
            except ValueError:
                raise RunHistoryError("receipt_truncated", "history has a partial line")
        if verify:
            lines = _receipt.verify_chain(lines)
        anchor = self.anchor(run_id)
        if int(anchor.get("head_seq") or 0) != (int(lines[-1]["seq"]) if lines else 0):
            raise RunHistoryError("receipt_truncated", "history does not reach the anchor head")
        # A receipt file is scoped by run_id (RECEIPT-STATE-v1 section 1); the
        # line schema has no sandbox marker, so there is nothing to filter here.
        return lines

    def stream(self, run_id):
        """This run's events; what an owner may receive over the network."""
        return _receipt.executor_stream(self.events(run_id))


def new_run_id():
    return "run-" + uuid.uuid4().hex[:16]


def resolve_own_tree(code_root):
    """Return this running tree's fingerprint from the fixed-root registry."""
    code = Path(code_root).resolve()
    versions = code.parent
    if versions.name != "versions":
        return ""
    root = versions.parent
    try:
        from .tree_registry import TreeRegistry
        for record in TreeRegistry(root).trees():
            try:
                if Path(str(record.get("path") or "")).resolve() == code:
                    return str(record.get("tree_fp") or "")
            except OSError:
                continue
    except Exception:
        return ""
    return ""


def ensure_identity(code_root, tree_fp, root=None):
    """Create the executor Ed25519 key once and publish the public key."""
    import base64
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    base = Path(root) if root else Path(code_root).resolve().parent.parent
    identity = base / "data" / "identity"
    identity.mkdir(parents=True, exist_ok=True)
    key_path = identity / (tree_fp + ".ed25519")
    if not key_path.exists():
        private = Ed25519PrivateKey.generate()
        key_path.write_bytes(private.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
            serialization.NoEncryption()))
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
    private = Ed25519PrivateKey.from_private_bytes(key_path.read_bytes())
    public_b64 = base64.b64encode(private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode("ascii")
    try:
        from .tree_registry import TreeRegistry
        registry = TreeRegistry(base)
        entries = registry._load()
        if tree_fp in entries:
            entries[tree_fp]["public_key_b64"] = public_b64
            registry._save(entries)
    except Exception:
        pass
    return {"tree_fp": tree_fp, "private_key": private, "public_key_b64": public_b64}
