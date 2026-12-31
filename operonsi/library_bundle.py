"""Independent, transactional distribution of v3 operator/Reader libraries.

This is a transport envelope, not another operator protocol. The existing wheel
installer owns validation, dependency isolation, bytecode and generation locks.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import uuid
import zipfile

from packaging.version import Version

from operonsi_sdk.protocol import PROTOCOL_VERSION
from operonsi.bytecode import filesystem_path


LIBRARY_SUFFIXES = ('.operon-library.zip',)
# Oldest library line this branch of the application can install. The 2.0.0
# library is the first release that speaks the port-rule protocol; earlier
# 1.x seeds cannot be installed by this application.
MINIMUM_LIBRARY_VERSION = '2.0.0'


def is_library_bundle(path):
    return Path(path).name.lower().endswith(LIBRARY_SUFFIXES)


def _io_path(path):
    return Path(filesystem_path(path, resolve=False))


def sha256(path):
    with _io_path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def wheel_contents(path):
    """Map entry name to payload hash, ignoring container metadata.

    Provider wheels are rebuilt on the installing machine. Zip records the build
    platform in every entry's "version made by" field, RECORD order follows the
    filesystem's path collation, and RECORD itself merely restates the hashes of
    the other entries, so all three differ between Windows and Linux even when
    every payload byte is identical.
    """
    with zipfile.ZipFile(_io_path(path)) as archive:
        return {info.filename: hashlib.sha256(archive.read(info)).hexdigest()
                for info in archive.infolist()
                if not info.filename.endswith('.dist-info/RECORD')}


def build_bundle(root, output, version, minimum_application=None):
    """Compile declarations statically; never import author operator modules."""
    from operonsi.registry import scan_sources, package_manifest, read_json
    from operonsi.source_library import snapshot_sources, provider_wheel
    logical_output = Path(output).resolve()
    root, output = _io_path(root), _io_path(output)
    version = str(Version(version))
    release = {}
    for candidate in (Path(root) / "library/release.json", Path(root).parent / "release.json"):
        if candidate.is_file():
            release = read_json(candidate, {})
            break
    if minimum_application is None and str(release.get("version")) == version:
        minimum_application = release.get("minimum_application")
    if minimum_application is None:
        minimum_application = "2.0.1"
    minimum_application = str(Version(str(minimum_application)))
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="library-build-", dir=output) as temporary:
        staging = Path(temporary)
        source = staging / "sources"
        snapshot_sources(root, source)
        records, errors = scan_sources(source, require_plans=True)
        if errors:
            raise ValueError(json.dumps(errors, ensure_ascii=False))
        manifest = package_manifest(records, read_json(source / "operonsi/builtin_packages.json", {}), source)
        (source / "operonsi/builtin_packages.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        packages = []
        for package in manifest["packages"]:
            if not package["descriptors"]:
                continue
            wheel = provider_wheel(package, source, staging / "packages")
            packages.append({"name": package["name"], "version": package["version"],
                             "file": wheel.relative_to(staging).as_posix()})
        if not packages:
            raise ValueError("Library contains no operators or Readers")
        files = {p.relative_to(staging).as_posix(): sha256(p) for p in sorted(staging.rglob("*")) if p.is_file()}
        document = {"format": "operonsi.library", "version": version, "library_version": version, "protocol_version": PROTOCOL_VERSION,
                    # Bundled libraries declare the oldest application that
                    # carries the adapters they need; release builds take this
                    # value from library/release.json.
                    "minimum_application": minimum_application,
                    "packages": packages, "files": files}
        archive_path = staging / "library.zip"
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("library.json", json.dumps(document, indent=2))
            for relative in files:
                archive.write(staging / relative, relative)
        destination = output / f"OperonSI-Library-v{version}.operon-library.zip"
        os.replace(archive_path, destination)
    return {"bundle": str(logical_output / destination.name), "sha256": sha256(destination),
            "version": version, "packages": len(packages), "descriptors": sum(len(p['descriptors']) for p in manifest['packages'])}


def unpack_bundle(path, destination):
    from operonsi import __version__
    from operonsi.source_library import SOURCE_DIRS
    destination = _io_path(destination)
    with zipfile.ZipFile(_io_path(path)) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len({n.casefold() for n in names}) != len(names):
            raise ValueError("Duplicate library archive entries")
        for info in infos:
            name = info.filename
            parts = PurePosixPath(name).parts
            if (not parts or name.startswith('/') or '\\' in name or ':' in name
                    or any(p in {'.', '..'} or p.endswith(('.', ' ')) for p in parts)
                    or (info.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError(f"Invalid library archive path: {name}")
        document = json.loads(archive.read("library.json"))
        if document.get("format") != "operonsi.library" or document.get("protocol_version") != PROTOCOL_VERSION:
            raise ValueError("A protocol 1 OperonSI library bundle is required; migrate old declarations first")
        Version(document['version'])
        if Version(__version__) < Version(document['minimum_application']):
            raise ValueError(f"Library requires OperonSI {document['minimum_application']} or newer")
        files, packages = document['files'], document['packages']
        if not isinstance(files, dict) or not isinstance(packages, list) or not packages:
            raise ValueError("Invalid library manifest")
        if set(names) != {'library.json', *files}:
            raise ValueError("Library archive contents differ from its manifest")
        wheel_paths = [p['file'] for p in packages]
        if len(set(wheel_paths)) != len(wheel_paths) or len({p['name'] for p in packages}) != len(packages):
            raise ValueError("Duplicate library packages")
        prefixes = [f"sources/{relative}/" for relative in SOURCE_DIRS.values()]
        prefixes.append("sources/examples/")
        for name, expected in files.items():
            wheel = name in wheel_paths and PurePosixPath(name).parent == PurePosixPath('packages') and name.endswith('.whl')
            if (not wheel and name not in ('sources/operonsi/builtin_packages.json',
                                           'sources/operonsi/environments.json')
                    and not any(name.startswith(p) for p in prefixes)):
                raise ValueError(f"Unexpected library file: {name}")
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output)
            if sha256(target) != expected:
                raise ValueError(f"Library checksum mismatch: {name}")
        # Empty source directories are not representable as archive members,
        # but the source-tree contract addresses both kinds by a fixed path.
        for relative in SOURCE_DIRS.values():
            (destination / 'sources' / relative).mkdir(parents=True, exist_ok=True)
        from operonsi.dropins import wheel_name
        from operonsi.install_targets import wheel_entries
        from operonsi.source_library import provider_wheel
        manifest = json.loads((destination / 'sources/operonsi/builtin_packages.json').read_text(encoding='utf-8'))
        definitions = {p['name']: p for p in manifest['packages'] if p['descriptors']}
        if set(definitions) != {p['name'] for p in packages}:
            raise ValueError('Library sources and packages differ')
        for item in packages:
            wheel = destination / item['file']
            if wheel_name(wheel) != item['name'] or definitions[item['name']]['version'] != item['version']:
                raise ValueError('Library package identity mismatch')
            wheel_entries(wheel)  # Protocol and executable identity before invoking pip.
            rebuilt = provider_wheel(definitions[item['name']], destination / 'sources', destination / 'verified')
            if wheel_contents(rebuilt) != wheel_contents(wheel):
                raise ValueError(f"Library source does not match wheel: {item['name']}")
    return document


def install_bundle(manager, bundle, *, replace=False, library=False):
    """Install a verified bundle; ``replace`` also prunes stale bundled providers."""
    from operonsi.source_library import snapshot_sources
    manager.state()
    with manager.lock:
        current = manager.state()
        staging = _io_path(manager.directory / 'staging')
        staging.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='library-', dir=staging) as temporary:
            temporary = Path(temporary)
            document = unpack_bundle(bundle, temporary / 'incoming')
            from operonsi import __version__
            if Version(document['version']) < Version(MINIMUM_LIBRARY_VERSION):
                raise ValueError(
                    f"Operator library {document['version']} is too old for OperonSI Studio "
                    f"{__version__}; version {MINIMUM_LIBRARY_VERSION} or newer is required")
            # Do not hide unrefreshed author edits behind a new source pointer.
            previous = current.get('source_library') or {}
            if not replace and manager.managed_sources and manager.source_root.exists():
                fingerprint = snapshot_sources(manager.source_root, temporary / 'existing')
                seed = manager.source_root / '.seed.json'
                expected = previous.get('sha256') or (json.loads(seed.read_text(encoding='utf-8'))['sha256'] if seed.is_file() else None)
                if fingerprint != expected:
                    raise ValueError('Local library sources have unrefreshed edits; refresh or export them before importing an update')
            incoming = temporary / 'incoming'
            from operonsi.library_pins import receipt as source_pin_receipt
            manifest = json.loads((incoming / 'sources/operonsi/builtin_packages.json').read_text(encoding='utf-8'))
            source_pins = source_pin_receipt(manifest, incoming / 'sources', document, sha256(bundle))
            installed = {p['name']: p['sha256'] for p in current['packages']}
            if ((current.get('library_release') or {}).get('sha256') == sha256(bundle)
                    and all(installed.get(p['name']) == document['files'][p['file']] for p in document['packages'])):
                if current.get('library_source_pins') == source_pins:
                    return current
                # Backfill only after repeating the full source/wheel check.
                # Retained generations and archived jobs remain unchanged.
                from copy import deepcopy
                from operonsi.plugins import atomic_json
                state = deepcopy(current)
                state['generation'] = uuid.uuid4().hex
                state['library_source_pins'] = source_pins
                atomic_json(manager.directory / 'environments' / state['generation'] / 'lock.json', state)
                atomic_json(manager.registry, state)
                return state
            identifier = uuid.uuid4().hex
            relative = f'library/sources/{identifier}'
            target = _io_path(manager.directory / relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            fingerprint = snapshot_sources(incoming / 'sources', temporary / 'snapshot')
            from operonsi_sdk.declarations import code_hash
            manifest = json.loads((incoming / 'sources/operonsi/builtin_packages.json').read_text(encoding='utf-8'))
            first = next(d for p in manifest['packages'] for d in p['descriptors'])
            if replace:
                # A managed upgrade owns the complete builtin provider set.
                # Providers that disappeared from the new library must not
                # survive as wheel-installed overlays.
                families = ('core', 'readers', 'genetics', 'expression', 'plots', 'microbiome', 'hic')
                known = {f"operonsi-{family}" for family in families} | {f"biopipe-{family}" for family in families}
                keep = {package['name'] for package in document['packages']}
                stale = {package['name'] for package in current['packages']
                         if package['name'] in known and package['name'] not in keep}
                if stale:
                    from copy import deepcopy as _deepcopy
                    current = _deepcopy(current)
                    current['packages'] = [package for package in current['packages']
                                           if package['name'] not in stale]
            receipt = {'root': relative, 'sha256': fingerprint,
                       'code_sha': code_hash(first['entry_point'], incoming / 'sources'),
                       'packages': [p['name'] for p in document['packages']]}
            state = manager._install_many([incoming / p['file'] for p in document['packages']], current,
                                          source_library=receipt, publish=False, library=library)
            # The immutable environment and editable source revision both exist
            # before the single atomic registry pointer becomes visible.
            os.replace(incoming / 'sources', target)
            state['library_release'] = {'version': document['version'], 'sha256': sha256(bundle)}
            state['library_source_pins'] = source_pins
            from operonsi.plugins import atomic_json
            atomic_json(manager.directory / 'environments' / state['generation'] / 'lock.json', state)
            atomic_json(manager.registry, state)
            return state


def install_source(manager, root, version=None, *, replace=True):
    """Build the library carried by an application tree and install it whole."""
    from operonsi.build_identity import library_identity
    version = version or library_identity(root)['library_version']
    if not version:
        raise ValueError('The application does not carry a versioned library')
    staging = manager.directory / 'staging' / 'source-library'
    staging.mkdir(parents=True, exist_ok=True)
    built = build_bundle(root, staging, version)
    return install_bundle(manager, built['bundle'], replace=replace)
