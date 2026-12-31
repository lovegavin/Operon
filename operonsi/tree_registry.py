"""Fixed-root tree registry (design 2.5, D19).

One fixed root holds every installed tree under
`versions/<APP_VERSION>-<tree_fp>/`; `trees.json` maps `<tree_fp>` to its
record and `run/<tree_fp>.json` publishes a live tree's endpoint.

Each tree is identified by ``tree_fp = "tf-" + sha256("tree-v3\\n" + root_fp +
"\\n" + version + "\\n" + installed_at)[:32]``, where ``root_fp`` fingerprints the
installation root and ``installed_at`` is the UTC install time. The timestamp
keeps every install distinct, so one root may hold several trees of the same
version. The gateway and its trees share that one root identity.

Trees are **stateless and equal**: a record carries identity and installation
facts only. There is no ``state``, no ``current`` and no activation step, so any
tree may be listed, verified, run and deleted at any time, and several trees of
one version may run at the same time.

The on-disk map is shared with the C# installer (`operonsi-trees/1`), so the
Python reader accepts both that map and an older list document and always
writes the map. A legacy record may still carry ``state``/``current`` keys; they
are ignored on read, never interpreted and not migrated. Nothing deletes a tree
except `forget(..., delete=True)` or `remove(...)`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .paths import data_dir


TREE_FP_PREFIX = "tf-"
ROOT_FP_PREFIX = "root:"
ROOT_FP_DOMAIN = "root-v1"
TREE_FP_V3_DOMAIN = "tree-v3"


class TreeRegistryError(Exception):
    def __init__(self, code, message="", details=None):
        super().__init__(message or code)
        self.code = code
        self.details = details


def machine_id(root):
    """Legacy per-root random id, kept so pre-v3 trees stay readable.

    New installs derive identity from :func:`root_id`; this helper is retained
    only for records written before that migration and for ``verify()``.
    """
    path = Path(root) / "data" / "machine_id"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    value = hashlib.sha256(os.urandom(32)).hexdigest()
    path.write_text(value + "\n", encoding="utf-8")
    return value


def root_id(root):
    """Stable identity of one installation root, shared by gateway and trees.

    Stored at ``<root>/data/root_id``. A root that already has the legacy
    ``data/machine_id`` keeps that exact value, so upgrading never changes the
    identity of an existing gateway or its trees; a fresh root gets one random
    id that every tree installed there then shares.
    """
    return data_root_id(data_dir(root), root=root)


def data_root_id(directory, *, root=None):
    """Publish a complete identity once, even on concurrent first runs."""
    from .engine.fs import FileLock

    directory = Path(directory)
    path = directory / "root_id"

    def read(file):
        return file.read_text(encoding="utf-8").strip() if file.is_file() else ""

    if value := read(path):
        return value
    with FileLock(directory / "root_id.lock", timeout=15):
        if value := read(path):
            return value
        value = read(directory / "machine_id")
        parent = Path(root).expanduser() if root is not None else directory.parent
        if not value and directory.resolve() == (parent / "data").resolve():
            value = read(parent / "root" / "root_id")
        if not value:
            value = hashlib.sha256(os.urandom(32)).hexdigest()
        temporary = directory / (".root_id." + uuid.uuid4().hex)
        try:
            temporary.write_text(value + "\n", encoding="utf-8")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return value


def root_fingerprint(root=None):
    """Opaque fingerprint of the installation root.

    ``"root:" + sha256("root-v1\n" + normalized root path + "\n" + root_id)[:32]``.
    It reads no OS or hardware identifier: the gateway and every tree installed
    under the root share this one identity.
    """
    root = Path(root if root is not None else Path.cwd()).resolve()
    raw = ROOT_FP_DOMAIN + "\n" + os.path.normcase(str(root)) + "\n" + root_id(root)
    return ROOT_FP_PREFIX + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def installed_timestamp(now=None):
    """UTC ISO-8601 installation time with microsecond precision."""
    moment = now() if now is not None else datetime.now(timezone.utc)
    if not isinstance(moment, datetime):
        moment = datetime.fromisoformat(str(moment))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.isoformat(timespec="microseconds")


def compute_tree_fp(machine, install_uuid_value):
    """Legacy v1 identity, kept for reading records written before v2/v3."""
    raw = "tree-v1\n" + str(machine) + "\n" + str(install_uuid_value)
    return TREE_FP_PREFIX + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def compute_tree_fp_v2(machine, version, payload_sha256):
    """Legacy v2 identity, kept for reading content-addressed records."""
    raw = "tree-v2\n" + str(machine) + "\n" + str(version) + "\n" + str(payload_sha256)
    return TREE_FP_PREFIX + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def compute_tree_fp_v3(machine_fp, version, installed_at):
    """Current identity: installation root + version + install timestamp.

    ``"tf-" + sha256("tree-v3\n" + root_fp + "\n" + version + "\n" + installed_at)[:32]``.
    The timestamp makes every install distinct, so the same version and payload
    may be installed several times in one root; no content-based dedup happens.
    """
    raw = (TREE_FP_V3_DOMAIN + "\n" + str(machine_fp) + "\n" + str(version)
           + "\n" + str(installed_at))
    return TREE_FP_PREFIX + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def tree_name(version, tree_fp):
    return f"{version}-{tree_fp}"


def install_uuid():
    return uuid.uuid4().hex


class TreeRegistry:
    def __init__(self, root, now=None):
        self.root = Path(root).resolve()
        self.path = self.root / "trees.json"
        self._now = now

    def _timestamp(self):
        return installed_timestamp(self._now)

    def _unique_tree_identity(self, entries, version, machine_fp, installed_at):
        """Advance a colliding timestamp by microseconds so no install is lost.

        Two installs in the same microsecond (a frozen test clock, a very fast
        replay) still must be two trees; bumping the recorded install time keeps
        the fingerprint formula unchanged and stays monotonic.
        """
        try:
            moment = datetime.fromisoformat(str(installed_at))
        except ValueError:
            tree_fp = compute_tree_fp_v3(machine_fp, version, installed_at)
            if tree_fp in entries:
                raise TreeRegistryError("tree_exists", tree_fp)
            return installed_at, tree_fp
        for bump in range(100000):
            stamp = (moment + timedelta(microseconds=bump)).isoformat(
                timespec="microseconds")
            tree_fp = compute_tree_fp_v3(machine_fp, version, stamp)
            if tree_fp not in entries:
                return stamp, tree_fp
        raise TreeRegistryError("tree_exists", "install timestamp exhausted")

    def _read_document(self):
        if not self.path.is_file():
            return {}
        try:
            document = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise TreeRegistryError("tree_registry_invalid",
                                    "trees.json is unreadable: " + str(exc)) from exc
        if not isinstance(document, dict):
            raise TreeRegistryError("tree_registry_invalid", "trees.json is not an object")
        return document

    def _load(self):
        document = self._read_document()
        trees = document.get("trees")
        if isinstance(trees, dict):
            entries = {key: dict(value) for key, value in trees.items()
                       if isinstance(value, dict)}
        elif isinstance(trees, list):
            entries = {}
            for entry in trees:
                tree_fp = entry.get("tree_fp") or entry.get("id")
                if tree_fp:
                    entries[tree_fp] = dict(entry)
        else:
            entries = {key: value for key, value in document.items()
                       if key != "schema" and isinstance(value, dict)}
        # An older document may still carry "state"/"current"; a tree has
        # neither, so drop them on read and never let them reach a caller.
        for entry in entries.values():
            entry.pop("state", None)
            entry.pop("current", None)
        return entries

    def _save(self, entries):
        # The C# installer owns the same document and may add keys this module
        # does not model (host_id, current_tree_fp, ...); keep them on rewrite.
        document = self._read_document()
        document.update({
            "schema": document.get("schema") or "operonsi-trees/1",
            "fixed_root": str(self.root),
            "machine_id": root_id(self.root),
            "root_id": root_id(self.root),
            "root_fp": root_fingerprint(self.root),
            "trees": entries,
        })
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    def add(self, version, payload_sha256, install_uuid_value,
            app_root=None, install_path=None, tree_fp=None, source=None, size=None,
            installed_at=None, machine_fp=None):
        entries = self._load()
        if installed_at is None or not str(installed_at).strip():
            installed_at = self._timestamp()
        machine_fp = str(machine_fp or "").strip() or root_fingerprint(self.root)
        if tree_fp is None:
            installed_at, tree_fp = self._unique_tree_identity(
                entries, version, machine_fp, installed_at)
        else:
            tree_fp = str(tree_fp)
        if tree_fp in entries:
            raise TreeRegistryError("tree_exists", tree_fp)
        name = tree_name(version, tree_fp)
        path = Path(install_path) if install_path else self.root / "versions" / name
        if not path.is_dir():
            raise TreeRegistryError("tree_missing", str(path))
        # Identity and install facts only: a tree has no state and no owner.
        record = {
            "app_root": str(app_root or self.root),
            "name": name,
            "version": str(version),
            "payload_tag": str(payload_sha256)[:8],
            "payload_sha256": str(payload_sha256),
            "install_uuid": str(install_uuid_value),
            "machine_fp": machine_fp,
            "root_fp": machine_fp,
            "installed_at": installed_at,
            "path": str(path),
            "created_at": int(time.time()),
            "source": str(source or "payload"),
            "endpoint": None,
        }
        if size is not None:
            record["bytes"] = int(size)
        entries[tree_fp] = record
        self._save(entries)
        return dict(record, tree_fp=tree_fp)

    def tree(self, tree_fp):
        entry = self._load().get(tree_fp)
        if entry is None:
            raise TreeRegistryError("tree_unknown", str(tree_fp))
        return dict(entry, tree_fp=tree_fp)

    def trees(self):
        entries = self._load()
        result = [dict(value, tree_fp=key) for key, value in entries.items()]
        return sorted(result, key=lambda item: item["tree_fp"])

    def require(self, tree_fp=None):
        """Resolve the tree a run binds to; the only tree may stand in for it.

        A run always names its tree. With exactly one installed tree the name is
        unambiguous and may be omitted; with several the caller must choose and
        gets ``tree_required`` plus the list of installed tree fingerprints.
        No tree is privileged: nothing here consults a state or ``current``.
        """
        records = self.trees()
        wanted = str(tree_fp or "").strip()
        if wanted:
            for record in records:
                if record["tree_fp"] == wanted:
                    return record
            raise TreeRegistryError("tree_unknown", wanted,
                                    {"trees": [item["tree_fp"] for item in records]})
        if not records:
            raise TreeRegistryError("tree_required", "no tree is installed; install one first",
                                    {"trees": []})
        if len(records) > 1:
            available = [item["tree_fp"] for item in records]
            raise TreeRegistryError(
                "tree_required",
                "several trees are installed; pass --tree with one of: " + ", ".join(available),
                {"trees": available})
        return records[0]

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

    def forget(self, tree_fp, delete=False, force=False):
        """Drop one tree record; ``delete`` also removes its directory."""
        entries = self._load()
        entry = entries.get(tree_fp)
        if entry is None:
            raise TreeRegistryError("tree_unknown", str(tree_fp))
        if delete:
            path = self._ensure_deletable(tree_fp, entry, force=force)
            if path.is_dir():
                shutil.rmtree(path)
            self._drop_runtime_files(tree_fp)
        entries.pop(tree_fp, None)
        self._save(entries)
        return dict(entry, tree_fp=tree_fp)

    def _drop_runtime_files(self, tree_fp):
        for candidate in (self._endpoint_path(tree_fp), self._lease_path(tree_fp),
                          self._processes_path(tree_fp)):
            try:
                candidate.unlink()
            except FileNotFoundError:
                pass

    def _endpoint_path(self, tree_fp):
        return self.root / "run" / (tree_fp + ".json")

    def _lease_path(self, tree_fp):
        return self.root / "run" / "trees" / (tree_fp + ".lock")

    def _processes_path(self, tree_fp):
        return self.root / "run" / "processes" / (tree_fp + ".json")

    def runtime_uses(self, tree_fp):
        """What still runs from one tree right now: endpoint, lease, processes.

        No tree owns another and no tree blocks a sibling, so this never asks
        about state or ``current``; it only reports live execution from the
        tree, which is what a deletion has to weigh.
        """
        uses = []
        if self._endpoint_path(tree_fp).is_file():
            uses.append("endpoint")
        if self._lease_running(tree_fp):
            uses.append("lease")
        if self._process_count(tree_fp) > 0:
            uses.append("processes")
        return uses

    def _process_count(self, tree_fp):
        document = _read_json(self._processes_path(tree_fp))
        processes = document.get("processes") if isinstance(document, dict) else None
        if not isinstance(processes, dict):
            return 0
        try:
            from .processes import probe_process
        except Exception:  # pragma: no cover - a partial install has no processes module
            return len(processes)
        alive = 0
        for entry in processes.values():
            if not isinstance(entry, dict):
                continue
            if probe_process(int(entry.get("pid") or 0)).get("alive"):
                alive += 1
        return alive

    def _ensure_deletable(self, tree_fp, entry, force=False):
        """Every tree is deletable; only a live use blocks the default path."""
        try:
            resolved = self._tree_path(tree_fp, entry)
        except OSError as exc:
            raise TreeRegistryError("tree_path_invalid", str(exc)) from exc
        versions = (self.root / "versions").resolve()
        if resolved == versions or versions not in resolved.parents:
            raise TreeRegistryError("tree_path_invalid", str(resolved))
        uses = self.runtime_uses(tree_fp)
        if uses and not force:
            raise TreeRegistryError(
                "tree_in_use",
                tree_fp + " still has a live " + "/".join(uses) + "; stop it first or pass --force")
        return resolved

    def install(self, version, install_uuid_value, payload=None, source=None, app_root=None):
        """Materialize one tree under ``versions/`` and record it.

        ``payload`` is a zip archive extracted into the tree directory and hashed
        for ``payload_sha256``; ``source`` adopts a directory that is already
        staged inside this fixed root. Nothing outside the root is written, and
        an existing tree is never overwritten. Each call gets a fresh install
        timestamp, so installing the same archive twice creates two trees.
        """
        version = str(version or "").strip()
        if not re.fullmatch(r"\d+\.\d+\.\d+([-.][A-Za-z0-9.]+)?", version):
            raise TreeRegistryError("tree_invalid", "version must look like a semantic version: " + repr(version))
        install_uuid_value = str(install_uuid_value or "").strip()
        if not install_uuid_value:
            raise TreeRegistryError("tree_invalid", "an install uuid is required")
        if source is not None:
            staged = Path(source).resolve()
            if self.root not in staged.parents:
                raise TreeRegistryError("tree_path_invalid", str(staged))
            payload_sha = _tree_receipt_sha(staged) or ""
            if not payload_sha:
                raise TreeRegistryError(
                    "tree_invalid", "payload_sha256 is required when the tree has no receipt")
        elif payload:
            archive = Path(payload).resolve()
            if not archive.is_file():
                raise TreeRegistryError("tree_invalid", "payload is not a file: " + str(archive))
            payload_sha = _sha256_file(archive)
        else:
            raise TreeRegistryError("tree_invalid",
                                    "install needs a payload archive or a staged directory")
        installed_at = self._timestamp()
        machine_fp = root_fingerprint(self.root)
        entries = self._load()
        installed_at, tree_fp = self._unique_tree_identity(
            entries, version, machine_fp, installed_at)
        target = (self.root / "versions" / tree_name(version, tree_fp)).resolve()
        if self.root not in target.parents:
            raise TreeRegistryError("tree_path_invalid", str(target))
        if source is not None:
            if staged != target:
                if target.exists():
                    raise TreeRegistryError("tree_exists", str(target))
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    staged.rename(target)
                except OSError:
                    shutil.copytree(staged, target, symlinks=True)
                    shutil.rmtree(staged, ignore_errors=True)
            if not target.is_dir():
                raise TreeRegistryError("tree_missing", str(target))
        elif payload:
            if target.exists():
                raise TreeRegistryError("tree_exists", str(target))
            target.parent.mkdir(parents=True, exist_ok=True)
            _extract_archive(archive, target)
            if os.name != "nt":
                # POSIX mirrors of a Windows payload lose the executable bit in
                # zip extraction; restore it so verify keeps checking the entry.
                for relative in ("OperonSI Studio.exe", "operonsi.cmd"):
                    staged_entry = target / relative
                    if staged_entry.is_file():
                        staged_entry.chmod(0o755)
        else:
            raise TreeRegistryError("tree_invalid",
                                    "install needs a payload archive or a staged directory")
        receipt = target / "installation.json"
        declared = ""
        if receipt.is_file():
            try:
                declared = str((json.loads(receipt.read_text(encoding="utf-8")) or {}).get(
                    "payload_sha256") or "")
            except (OSError, ValueError):
                declared = ""
        if payload or declared != payload_sha:
            # A payload copied from another tree may carry that tree's receipt;
            # the archive digest is the only trustworthy source for this tree.
            receipt.write_text(json.dumps({
                "schema": "operonsi-tree/1",
                "tree_fp": tree_fp,
                "version": version,
                "install_uuid": install_uuid_value,
                "payload_sha256": payload_sha,
            }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.add(version, payload_sha, install_uuid_value, app_root=app_root,
                 install_path=target, tree_fp=tree_fp,
                 installed_at=installed_at, machine_fp=machine_fp,
                 source="payload" if payload else "adopted",
                 size=archive.stat().st_size if payload else None)
        return {"tree_fp": tree_fp, "version": version, "path": str(target),
                "payload_sha256": payload_sha, "machine_fp": machine_fp,
                "installed_at": installed_at}

    def remove(self, tree_fp, confirm, force=False):
        """Delete one installed tree; every tree is equally deletable.

        A live endpoint, run lease or registered process refuses the default
        path with one sentence; ``force`` deletes anyway and reports a warning.
        There is no state to check and no ``current`` to re-elect.
        """
        if str(confirm or "") != str(tree_fp):
            raise TreeRegistryError("invalid_request",
                                    "remove requires confirm equal to the tree_fp")
        entries = self._load()
        entry = entries.get(tree_fp)
        if entry is None:
            raise TreeRegistryError("tree_unknown", str(tree_fp))
        uses = self.runtime_uses(tree_fp)
        path = self._ensure_deletable(tree_fp, entry, force=force)
        if path.is_dir():
            shutil.rmtree(path)
        self._drop_runtime_files(tree_fp)
        entries.pop(tree_fp, None)
        self._save(entries)
        warnings = []
        if uses and force:
            warnings.append("removed " + tree_fp + " while still in use: " + ", ".join(uses))
        return {"tree_fp": tree_fp, "removed": str(path), "forced": bool(uses and force),
                "warnings": warnings, "record": dict(entry, tree_fp=tree_fp)}

    def _lease_running(self, tree_fp):
        """True when a live process still holds the tree run lease.

        ``run_lease.py`` locks the first byte with ``msvcrt`` on Windows and
        with ``fcntl`` elsewhere; probe the same byte so a lease left behind
        by a crash does not block a legitimate deletion forever.
        """
        lease = self._lease_path(tree_fp)
        if not lease.is_file():
            return False
        if os.name == "nt":
            try:
                import msvcrt
            except ImportError:
                return True
            try:
                handle = lease.open("r+b")
            except OSError:
                return True
            with handle:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    return True
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            return False
        try:
            import fcntl
        except ImportError:
            return True
        try:
            with lease.open("a+") as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            return True
        return False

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
            "machine_fp": root_fingerprint(self.root),
            "root_fp": root_fingerprint(self.root),
            "installed_at": self._timestamp(),
            "path": "",
            "created_at": int(time.time()),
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

    def verify(self, tree_fp, deep=False):
        """Audit one tree record against its directory, receipt and manifest.

        Integrity problems are returned as data instead of being raised so the
        CLI and the control API can show every failed check at once; only an
        unknown tree raises (``tree_unknown``).
        """
        entry = self.tree(tree_fp)
        checks = []

        def check(name, ok, detail=""):
            checks.append({"name": name, "ok": ok, "detail": detail})

        path = None
        try:
            path = self._tree_path(tree_fp, entry)
        except TreeRegistryError as exc:
            check("directory", False, exc.code + ": " + str(exc))
        else:
            check("directory", path.is_dir(), str(path))

        document = self._read_document()
        header = []
        fixed_root = document.get("fixed_root")
        if fixed_root is not None and Path(str(fixed_root)).resolve() != self.root:
            header.append("fixed_root=" + str(fixed_root))
        recorded_root_id = document.get("root_id")
        if recorded_root_id is not None and str(recorded_root_id) != root_id(self.root):
            header.append("root_id differs from this root")
        recorded_root_fp = document.get("root_fp")
        if recorded_root_fp is not None and str(recorded_root_fp) != root_fingerprint(self.root):
            header.append("root_fp differs from this root")
        recorded_machine = document.get("machine_id")
        if recorded_machine is not None and str(recorded_machine) != root_id(self.root):
            header.append("machine_id differs from this root")
        check("registry", not header, "; ".join(header) or "trees.json header matches")

        install_uuid_value = str(entry.get("install_uuid") or "")
        entry_machine = str(entry.get("machine_fp") or entry.get("root_fp") or "")
        entry_installed = entry.get("installed_at")
        entry_version = str(entry.get("version") or "")
        if (entry_machine and entry_installed is not None
                and compute_tree_fp_v3(entry_machine, entry_version, entry_installed) == tree_fp):
            check("fingerprint", True, entry_machine)
        elif install_uuid_value and compute_tree_fp(
                machine_id(self.root), install_uuid_value) == tree_fp:
            check("fingerprint", True, "install_uuid (legacy)")
        elif compute_tree_fp_v2(machine_id(self.root), entry_version,
                                str(entry.get("payload_sha256") or "")) == tree_fp:
            check("fingerprint", True, "payload_sha256 (legacy)")
        elif not install_uuid_value and not entry_machine:
            check("fingerprint", None, "install_uuid is empty")
        else:
            check("fingerprint", None,
                  "tree_fp does not derive from root fingerprint, install uuid or payload")

        if path is not None and path.is_dir():
            self._verify_contents(path, entry, check, deep)

        failed = [item for item in checks if item["ok"] is False]
        return {
            "tree_fp": tree_fp,
            "version": entry.get("version"),
            "path": str(path) if path is not None else None,
            "deep": bool(deep),
            "ok": not failed,
            "code": None if not failed else "tree_integrity_failed",
            "checks": checks,
            "warnings": [item["name"] for item in checks if item["ok"] is None],
        }

    def _verify_contents(self, path, entry, check, deep):
        expected = str(entry.get("payload_sha256") or "").strip().lower()
        digest_ok = len(expected) == 64 and all(char in "0123456789abcdef" for char in expected)
        check("payload_sha256", digest_ok, expected or "<empty>")
        declared, source = _tree_receipt_sha(path)
        if declared is None:
            check("receipt", None, "no tree-local receipt declares payload_sha256")
        else:
            check("receipt", declared == expected, source + "=" + declared)
        manifest = path / "package-manifest.json"
        document = _read_json(manifest)
        files = document.get("files") if isinstance(document, dict) else None
        if not isinstance(files, list):
            check("manifest", False, "package-manifest.json is missing or malformed")
        elif not deep:
            check("manifest", True, str(len(files)) + " files (deep hashing skipped)")
        else:
            problems = _manifest_problems(path, files)
            check("manifest", not problems, "; ".join(problems[:5]) or str(len(files)) + " files verified")
        _verify_entry(path, entry, check)


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _tree_receipt_sha(path):
    for relative in ("installation.json", "data/installation.json", "package-manifest.json"):
        document = _read_json(Path(path) / relative)
        if isinstance(document, dict):
            value = str(document.get("payload_sha256") or "").strip().lower()
            if value:
                return value, relative
    return None, None


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _manifest_problems(path, files):
    problems = []
    for item in files:
        if not isinstance(item, dict):
            problems.append("malformed manifest entry")
            continue
        relative = str(item.get("path") or "")
        parts = Path(relative).parts
        if not relative or Path(relative).is_absolute() or ".." in parts:
            problems.append("unsafe manifest path: " + repr(relative))
            continue
        target = Path(path) / relative
        if not target.is_file():
            problems.append("missing: " + relative)
            continue
        size = item.get("bytes")
        if isinstance(size, int) and target.stat().st_size != size:
            problems.append("size: " + relative)
            continue
        digest = str(item.get("sha256") or "").strip().lower()
        if digest and _sha256_file(target) != digest:
            problems.append("sha256: " + relative)
        if len(problems) >= 20:
            problems.append("...")
            break
    return problems


def _verify_entry(path, entry, check):
    relative = str(entry.get("entry") or entry.get("entry_file") or "OperonSI Studio.exe")
    parts = Path(relative).parts
    if Path(relative).is_absolute() or ".." in parts:
        check("entry", False, "unsafe entry path: " + repr(relative))
        return
    candidate = Path(path) / relative
    if not candidate.is_file():
        check("entry", False, relative + " is missing")
        return
    if os.name == "nt":
        check("entry", candidate.stat().st_size > 0,
              relative + " (" + str(candidate.stat().st_size) + " bytes)")
    else:
        executable = os.access(candidate, os.X_OK)
        check("entry", executable, relative + ("" if executable else " is not executable"))


def _extract_archive(archive, target):
    import zipfile
    try:
        with zipfile.ZipFile(archive) as bundle:
            members = [info for info in bundle.infolist() if not info.is_dir()]
            for info in members:
                name = info.filename
                parts = Path(name).parts
                if not name or Path(name).is_absolute() or ".." in parts or ":" in parts[0]:
                    raise TreeRegistryError("tree_invalid", "archive member escapes the tree: " + name)
            bundle.extractall(target)
    except zipfile.BadZipFile as exc:
        raise TreeRegistryError("tree_invalid", "payload is not a zip archive: " + str(exc)) from exc
