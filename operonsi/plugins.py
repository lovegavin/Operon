"""Versioned local plugin installations and metadata-only Studio discovery.

Only worker/probe processes import plugin Python. Each successful installation
creates a new environment generation; running jobs retain their original one.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid
import zipfile
import threading
import time

from packaging.utils import canonicalize_name
from operonsi_sdk.protocol import PROTOCOL_VERSION, catalog_entry
from src.web.storage import FileLock, atomic_json, io_path
from operonsi.packages import bundled_manifest, bundled_state, owns_builtin_id, provider_identity
from operonsi.bytecode import filesystem_path


def _legacy_library_state(value):
    """True when the registry was written by the pre-split 8.x library train."""
    release = value.get("library_release") or {}
    version = str(release.get("version") or "")
    source = value.get("source_library") or {}
    # Ordinary wheel installs retain an empty source-ownership receipt. Its
    # presence is not legacy provenance and must not erase the new generation.
    # A v3 library install writes a source receipt AND the release it came
    # from; only an 8.x release, or a receipt with no release at all, marks
    # the pre-split train that 5.x must drop.
    if version.startswith("8."):
        return True
    # A managed-source snapshot carries code_sha; only a pre-split receipt
    # without one is legacy provenance (8.x library train).
    return bool(source) and source != {"packages": []} and not version and not source.get("code_sha")


def require_current_state(value):
    if value.get("package_protocol_version") != PROTOCOL_VERSION:
        raise ValueError("This library uses an older protocol. Close Studio and run `operonsi migrate --profile-dir <profile> --apply`; old wheels must be rebuilt for v3.")
    if "bundled_seen" not in value:
        raise ValueError("incomplete legacy library: missing bundled_seen receipt")
    if any(d.get("protocol_version") != PROTOCOL_VERSION for d in value.get("descriptors", [])):
        raise ValueError("Library contains old descriptors; migrate it before loading")


def active_descriptors(state):
    enabled = {p["name"] for p in state["packages"] if p.get("enabled", True)}
    return [d for d in state["descriptors"] if d["distribution"] in enabled]

ROOT = Path(__file__).resolve().parents[1]
GROUPS = {"operonsi.operators": "operator", "operonsi.readers": "reader"}
process_context = threading.local()


def run_process(args, *, timeout=None, env=None):
    # JSON descriptors contain arbitrary Unicode. Parent and Python child must
    # agree on the wire encoding even on Windows with an ANSI/GBK console locale.
    child_env = dict(os.environ if env is None else env)
    child_env["PYTHONIOENCODING"] = "utf-8"
    cancel = getattr(process_context, 'cancel', None)
    options = dict(cwd=ROOT, env=child_env, stdin=subprocess.DEVNULL,
                   text=True, encoding='utf-8', errors='replace',
                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    if cancel is not None and cancel.is_set():
        raise ValueError('Dependency preparation cancelled: Studio is closing')
    from operonsi.processes import owned_process
    with owned_process(list(map(str, args)), stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options) as child:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if cancel is not None and cancel.is_set():
                raise ValueError('Dependency preparation cancelled: Studio is closing')
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                if cancel is not None:
                    raise ValueError('Dependency preparation cancelled or timed out')
                raise subprocess.TimeoutExpired(args, timeout)
            try:
                stdout, stderr = child.communicate(timeout=.2 if remaining is None else min(.2, remaining))
                result = subprocess.CompletedProcess(args, child.returncode, stdout, stderr)
                break
            except subprocess.TimeoutExpired:
                continue
    if result.returncode:
        # pip writes dependency-conflict details to stdout and its error to stderr.
        raise ValueError((result.stdout + "\n" + result.stderr).strip()[-6000:])
    return result.stdout


def _runtime_class(descriptor, lock):
    environment = (descriptor.get('resources') or {}).get('environment')
    if environment and descriptor.get('kind') == 'operator':
        from pathlib import Path
        from operonsi.environments import proxy_step
        base = Path(lock.get('_runtime_root') or '')
        relatives = [*lock.get('code_paths', []),
                     *((descriptor.get('execution') or {}).get('paths') or [])]
        paths = [str(base / value) for value in relatives if value] if base else []
        return proxy_step(descriptor, paths, lock=lock)
    if descriptor.get('execution', {}).get('mode') == 'isolated':
        from operonsi.isolation import proxy_step, proxy_reader
        return (proxy_step if descriptor['kind'] == 'operator' else proxy_reader)(descriptor, lock)
    from operonsi_sdk.declarations import load_class
    return load_class(descriptor)


def _bind_library_source(lock):
    receipt = lock.get("source_library") or {}
    relative = receipt.get("root")
    base = lock.get("_runtime_root")
    if not relative or not base:
        return
    path = Path(relative)
    if not path.is_absolute():
        path = Path(base) / path
    if (path / "operonsi/environments.json").is_file():
        os.environ["OPERONSI_LIBRARY_SOURCE"] = str(path)


def register_readers(lock):
    """Populate the reader table from a frozen lock without the pipeline runtime."""
    from src.reader import READERS
    from operonsi.lazy import reader_proxy
    READERS.clear()
    for descriptor in active_descriptors(lock):
        if descriptor.get('kind') != 'reader':
            continue
        factory = lambda d=descriptor: _runtime_class(d, lock)
        READERS.append(reader_proxy(descriptor, factory))


def load_runtime(lock, manifest=None):
    """Register task descriptors without importing their implementations."""
    from src.task.step import STEPS
    from src.reader import READERS
    from operonsi.lazy import reader_proxy
    require_current_state(lock)
    _bind_library_source(lock)
    STEPS.clear()
    READERS.clear()
    selected = {s['name'] for s in manifest['steps']} if manifest is not None else None
    for descriptor in active_descriptors(lock):
        factory = lambda d=descriptor: _runtime_class(d, lock)
        if descriptor['kind'] == 'operator':
            if selected is None or descriptor['id'] in selected:
                STEPS.register(descriptor['id'], factory, descriptor)
        else:
            READERS.append(reader_proxy(descriptor, factory))


_DEFAULT_SOURCES = object()


class PluginManager:
    def __init__(self, data_dir, *, source_root=_DEFAULT_SOURCES, manifest_only=None, python=None,
                 library_root=None):
        self.python = str(Path(python).expanduser().absolute()) if python else sys.executable
        self.directory = (Path(library_root) if library_root is not None
                          else Path(data_dir) / "plugins")
        self.managed_sources = source_root is _DEFAULT_SOURCES
        self._source_root = (None if self.managed_sources or source_root is None else Path(source_root).resolve())
        self.manifest_only = self.managed_sources if manifest_only is None else manifest_only
        self.registry = self.directory / "registry.json"
        self.lock = FileLock(self.directory / ".install.lock", timeout=600)

    @property
    def source_root(self):
        if not self.managed_sources:
            return self._source_root
        registry = io_path(self.registry)
        state = json.loads(registry.read_text(encoding="utf-8")) if registry.exists() else {}
        receipt = state.get("source_library") or {}
        relative = receipt.get("root", "library/sources/editable")
        root = (self.directory / relative).resolve()
        if not root.is_relative_to((self.directory / "library/sources").resolve()):
            raise ValueError("Library source directory must stay inside the profile")
        return root

    def ensure_source_root(self):
        """Seed editable sources only on an explicit folder/refresh operation."""
        from operonsi.source_library import seed_sources
        with self.lock:
            # 5.x installs immutable library branches; the application root has
            # no legacy builtin_packages.json seed. Never recreate an authoring
            # tree from a file that is not shipped.
            if self.managed_sources and (ROOT / "operonsi/builtin_packages.json").is_file():
                seed_sources(ROOT, self.source_root)
            return self.source_root

    def bundled_state(self):
        """Use one discovery policy for live, restored, and archived catalogs."""
        return bundled_state(manifest_only=True) if self.manifest_only else bundled_state()

    def catalog_stamp(self):
        """Cheap invalidation for metadata-only readers, including external writes.

        Source-aware developer instances keep their full existing detection policy.
        Worker code/pin validation is independent of this presentation cache.
        """
        if not self.manifest_only:
            return None
        from .library_location import asset_path
        paths = (self.registry, asset_path('operonsi/builtin_packages.json'))
        result = []
        for path in paths:
            try:
                info = io_path(path).stat()
                result.append((str(path), info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size))
            except FileNotFoundError:
                result.append((str(path), None))
        return tuple(result)

    def state(self):
        # atomic_json publishes a complete generation. Readers must NOT wait on
        # the installation lock while pip prepares a new environment.
        bundled = self.bundled_state()
        registry = io_path(self.registry)
        if not registry.exists():
            with self.lock:
                if not registry.exists():
                    self._publish({"protocol_version": PROTOCOL_VERSION, "package_protocol_version": PROTOCOL_VERSION,
                                   **deepcopy(bundled), "bundled_seen": sorted(p["name"] for p in bundled["packages"])})
        value = json.loads(registry.read_text(encoding="utf-8"))
        if _legacy_library_state(value):
            # 5.0.0 rejects 8.x libraries. A workspace carried over from 4.x
            # still points at those wheels and at paths inside the deleted
            # application version, so drop the stale catalog instead of
            # presenting it as the installed library.
            with self.lock:
                value = json.loads(registry.read_text(encoding="utf-8"))
                if _legacy_library_state(value):
                    value["packages"] = []
                    value["descriptors"] = []
                    value["bundled_seen"] = []
                    value["library_release"] = None
                    value["library_detached"] = False
                    value["legacy_library_reset"] = True
                    value["package_protocol_version"] = PROTOCOL_VERSION
                    for key in ("source_library", "library_source_pins", "library_pin_updates"):
                        value.pop(key, None)
                    self._publish(value)
        require_current_state(value)
        current = {p["name"]: p for p in bundled["packages"]}
        changed = {p["name"] for p in value["packages"] if p.get("origin") == "bundled"
                   and p["name"] in current and p.get("sha256") != current[p["name"]]["sha256"]}
        # Persisted receipt distinguishes new providers from deliberate removals.
        seen = set(value["bundled_seen"])
        additions = set() if value.get("library_detached") else set(current) - seen - {p["name"] for p in value["packages"]}
        if changed or additions:
            with self.lock:
                value = json.loads(registry.read_text(encoding="utf-8"))
                additions -= set(value.get("bundled_seen", [])) | {p["name"] for p in value["packages"]}
                value["packages"].extend(deepcopy(current[name]) for name in sorted(additions))
                # The first metadata-only read changes the package digest policy,
                # not its executable identity. Retain declaration overlays and
                # their original audit pins when the compiled code is unchanged.
                policy_only = {p["name"] for p in value["packages"] if self.manifest_only
                               and p["name"] in changed and not p.get("manifest_only")
                               and p.get("origin") == "bundled"
                               and p.get("version") == current[p["name"]]["version"]
                               and p.get("code_sha") == current[p["name"]]["code_sha"]}
                for package in value["packages"]:
                    if package["name"] in changed and package.get("origin") == "bundled":
                        enabled = package.get("enabled", True)
                        package.pop("manifest_only", None)
                        package.update(deepcopy(current[package["name"]]), enabled=enabled)
                installed = {p["name"] for p in value["packages"] if p.get("origin") == "bundled"}
                replacing = ((changed - policy_only) & installed) | additions
                value["descriptors"] = [d for d in value["descriptors"] if d["distribution"] not in replacing] + [deepcopy(d) for d in bundled["descriptors"] if d["distribution"] in replacing]
                value["bundled_seen"] = sorted(seen | set(value.get("bundled_seen", [])) | set(current))
                self._publish(value)
        value["_runtime_root"] = str(self.directory.resolve())
        return value

    def _publish(self, state):
        from operonsi.operator_docs import cache_state
        cache_state(self, state)
        state["generation"] = uuid.uuid4().hex
        atomic_json(self.directory / "snapshots" / (state["generation"] + ".json"), state)
        atomic_json(self.registry, state)
        return state

    def update_declarations(self, document):
        from operonsi_sdk.declarations import definitions
        from operonsi.metadata_updates import replace_declarations
        self.state()
        with self.lock:
            current = self.state()
            state = replace_declarations(current, definitions(document))
            if state == current:
                return current
            return self._publish(state)

    def manage(self, name, action):
        self.state()  # Initialize/migrate before the lifecycle transaction.
        with self.lock:
            value = self.state()
            package = next((p for p in value["packages"] if p["name"] == name), None)
            if action == "restore":
                bundled = deepcopy(self.bundled_state())
                original = next((p for p in bundled["packages"] if provider_identity(p["name"]) == provider_identity(name)), None)
                if original is None:
                    raise ValueError(f"No bundled package named {name}")
                value["packages"] = [p for p in value["packages"] if provider_identity(p["name"]) != provider_identity(name)] + [original]
                value["descriptors"] = [d for d in value["descriptors"] if provider_identity(d["distribution"]) != provider_identity(name)] + [d for d in bundled["descriptors"] if d["distribution"] == original['name']]
            elif package is None:
                raise ValueError(f"Package is not installed: {name}")
            elif action in {"enable", "disable"}:
                package["enabled"] = action == "enable"
            elif action == "remove":
                value["packages"] = [p for p in value["packages"] if p["name"] != name]
                value["descriptors"] = [d for d in value["descriptors"] if d["distribution"] != name]
            else:
                raise ValueError("Unknown package action")
            return self._publish(value)

    def extend_catalog(self, catalog):
        return self._catalog(self.state(), catalog)

    def _catalog(self, state, catalog):
        # Building the entry list deep-copies every descriptor and runs
        # catalog_entry ~1.2k times, and graph_catalog is requested dozens of
        # times during one UI start. Cache on the published generation: a new
        # generation means the catalog changed, so a rebuild is required.
        cache = getattr(self, "_catalog_cache", None)
        if cache is not None and cache[0] == state.get("generation") and cache[1] is catalog:
            return cache[2]
        value = {**catalog, "operators": [], "readers": []}
        versions = {package["name"]: package.get("version") for package in state.get("packages", [])}
        for descriptor in active_descriptors(state):
            entry = catalog_entry(descriptor)
            entry["library"] = descriptor.get("distribution")
            entry["library_version"] = versions.get(descriptor.get("distribution"))
            value["operators" if descriptor["kind"] == "operator" else "readers"].append(entry)
        value["plugin_generation"] = state["generation"]
        # Keep a strong reference to the catalog object: identity is the cache
        # key, so the entry must not survive long enough for its id() to be
        # reused by a different catalog.
        self._catalog_cache = (state.get("generation"), catalog, value)
        return value

    def snapshot(self, graph):
        state = self.state()
        from operonsi.pins import graphs, matches, requirements, resolve
        # Avoid opening the archive for an unpinned/current graph. Nested graphs
        # can contain different old builtin pins, so normalize before conflict checks.
        pins = [part.plugin_lock for part in graphs(graph)]
        if not any(pins):
            return state
        try:
            if matches(state, requirements(graph, state=state)):
                return state
        except ValueError:
            pass
        candidates = [state]
        for pattern in ("snapshots/*.json", "environments/*/lock.json"):
            for path in sorted(io_path(self.directory).glob(pattern)):
                try:
                    candidate = json.loads(path.read_text(encoding="utf-8"))
                except OSError:
                    # A generation can disappear between glob and read.  It is
                    # unavailable, not silently replaced by a different one.
                    continue
                except ValueError:
                    continue
                if not isinstance(candidate, dict):
                    continue
                if candidate.get("package_protocol_version") == PROTOCOL_VERSION:
                    candidate["_runtime_root"] = str(self.directory.resolve())
                    candidates.append(candidate)
        selected = resolve(graph, candidates, self.bundled_state())
        # A retained wheel can be combined with updated bundled metadata. Keep
        # that synthetic generation addressable for job provenance and exact
        # documentation retrieval without changing the active registry.
        snapshot = self.directory / 'snapshots' / (selected['generation'] + '.json')
        with self.lock:
            if not io_path(snapshot).exists():
                atomic_json(snapshot, selected)
        return selected

    def pin(self, graph, *, snapshot=None):
        state = self.snapshot(graph) if snapshot is None else snapshot
        descriptors = active_descriptors(state)
        graph = graph.model_copy(deep=True)
        selected = {d['id']: d['implementation'] for d in descriptors}
        graph.plugin_lock = {key: deepcopy(selected.get(key, pin)) for key, pin in graph.plugin_lock.items()}
        for node in graph.nodes:
            if node.kind == "route":
                node.route.graph = self.pin(node.route.graph, snapshot=state)
            elif node.kind == "operator":
                for descriptor in descriptors:
                    if descriptor["id"] == node.operator:
                        graph.plugin_lock[descriptor["id"]] = descriptor["implementation"]
            elif node.source and node.id not in graph.runtime.get('exchange_inputs', []):
                # An explicit Reader is part of the saved route identity. Auto
                # routing retains all suffix candidates until files disambiguate.
                from operonsi.reader_selection import candidates
                for descriptor in candidates([d for d in descriptors if d['kind'] == 'reader'], node.source.path, node.source.reader):
                    graph.plugin_lock[descriptor['id']] = descriptor['implementation']
        return graph

    def catalog_for(self, graph, base):
        return self._catalog(self.snapshot(graph), base)

    def install(self, wheel, *, remove=None):
        """Install a wheel transactionally (library zip archives are no longer accepted)."""
        if remove:
            return self.manage(canonicalize_name(remove), "remove")
        if str(wheel).lower().endswith('.zip'):
            raise ValueError("算子库 zip 安装已取消，请构建并使用 wheel（.whl）。")
        return self.install_many([wheel])

    @property
    def inbox(self):
        path = self.directory / "inbox"
        io_path(path).mkdir(parents=True, exist_ok=True)
        return path

    def refresh(self):
        """Explicit, incremental scan; publish the entire batch or nothing."""
        from operonsi.dropins import refresh
        state = self.state()
        with self.lock:
            root = self.source_root
            if self.managed_sources and not (root / "operonsi/builtin_packages.json").is_file():
                # Detached 5.x libraries are immutable archives, not an editable
                # source tree. A deleted branch must not resurrect a legacy seed.
                return {
                    "generation": state["generation"],
                    "updated": [],
                    "unchanged": ["No editable operator library is installed"],
                    "directory": str(self.inbox),
                    "operators": sum(d["kind"] == "operator" for d in state["descriptors"]),
                    "readers": sum(d["kind"] == "reader" for d in state["descriptors"]),
                }
            self.ensure_source_root()
            return refresh(self, state)

    def install_many(self, wheels):
        self.state()
        with self.lock:
            return self._install_many(wheels, self.state())

    def _install_many(self, wheels, current, *, receipts=None, source_library=None, dependencies=(), publish=True, library=False):
        # Caller owns the cross-process lock, including source snapshotting.
        packages = deepcopy(current["packages"])
        replacements = set()
        replacement_owners = set()
        for wheel in wheels:
            wheel = Path(filesystem_path(wheel)).resolve(strict=True)
            if wheel.suffix.lower() != ".whl":
                raise ValueError("Install a built .whl package; use plugin build for a source directory")
            with wheel.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            with zipfile.ZipFile(wheel) as archive:
                entries = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
                if len(entries) != 1:
                    raise ValueError("Invalid wheel metadata")
                from email.parser import BytesParser
                info = BytesParser().parsebytes(archive.read(entries[0]))
            name = canonicalize_name(info["Name"])
            if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", name):
                raise ValueError("Invalid package name")
            if name == "operonsi-builtin-library":
                from operonsi.library_install import LEGACY_MESSAGE, LegacyLibrary
                raise LegacyLibrary(LEGACY_MESSAGE)
            if provider_identity(name) in replacement_owners:
                raise ValueError(f"More than one input supplies package {name}; keep one version in the plugin folder")
            replacements.add(name)
            replacement_owners.add(provider_identity(name))
            cached = self.directory / "packages" / digest / wheel.name
            # Native Windows I/O needs the extended path; persisted wheel paths
            # stay relative to the logical profile so archives remain portable.
            cached_io = Path(filesystem_path(cached))
            cached_io.parent.mkdir(parents=True, exist_ok=True)
            if not cached_io.exists():
                shutil.copy2(wheel, cached_io)
            previous = next((item for item in packages if provider_identity(item["name"]) == provider_identity(name)), {})
            from operonsi.install_targets import execution_digest
            execution_sha = execution_digest(cached_io)
            from operonsi.operator_docs import cache_wheel
            cache_wheel(self, cached_io)
            packages = [item for item in packages if provider_identity(item["name"]) != provider_identity(name)]
            packages.append({"protocol_version": PROTOCOL_VERSION, "origin": "wheel", "enabled": previous.get("enabled", True),
                             "name": name, "version": info["Version"], "sha256": digest,
                             "execution_sha": execution_sha,
                             "wheel": str(cached.relative_to(self.directory))})
        generation = uuid.uuid4().hex
        from operonsi.install_targets import install
        old_packages = {p['name']: p for p in current['packages']}
        metadata_only = (bool(replacements) and not dependencies and not library
                         and current.get('runtime_protocol') == 1 and all(
            old_packages.get(p['name'], {}).get('version') == p['version'] and
            old_packages.get(p['name'], {}).get('execution_sha') == p.get('execution_sha') and p.get('execution_sha')
            for p in packages if p['name'] in replacements))
        if metadata_only:
            from operonsi.install_targets import wheel_entries
            from operonsi.metadata_updates import replace_declarations
            from operonsi_sdk.declarations import declaration_hash
            old = {d['id']: d for d in current['descriptors']}
            declarations = []
            for package in packages:
                if package['name'] not in replacements:
                    continue
                for entry in wheel_entries(self.directory / package['wheel']):
                    descriptor = deepcopy(entry['expected'])
                    descriptor['dependencies'] = deepcopy(old[descriptor['id']].get('dependencies', []))
                    descriptor['declaration_sha'] = declaration_hash(descriptor)
                    declarations.append(descriptor)
            state = replace_declarations(current, declarations)
            state.update(packages=packages, generation=generation)
            selected = {p['name']: p for p in packages if p['name'] in replacements}
            for descriptor in state['descriptors']:
                package = selected.get(descriptor['distribution'])
                if package:
                    descriptor['implementation'].update(sha256=package['sha256'], execution_sha=package['execution_sha'])
        else:
            state = install(self, current, packages, generation, dependencies=dependencies, library=library)
        environment = self.directory / "environments" / generation
        source_receipt = deepcopy(source_library if source_library is not None else current.get("source_library", {}))
        if source_library is None:
            # An explicitly installed provider takes precedence over local sources.
            source_receipt["packages"] = [name for name in source_receipt.get("packages", []) if provider_identity(name) not in replacement_owners]
        state.update(protocol_version=PROTOCOL_VERSION, package_protocol_version=PROTOCOL_VERSION,
                     dropin_receipts=receipts if receipts is not None else current.get("dropin_receipts", {}),
                     source_library=source_receipt)
        if source_receipt.get('root'):
            state['library_detached'] = True
        atomic_json(environment / "lock.json", state)
        if publish:
            atomic_json(self.registry, state)
        return state

    def python_for(self, state):
        # All v3 generations use the host interpreter with dependency targets.
        return self.python
