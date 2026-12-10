"""Setup identity and stable-root layout shared by desktop, CLI and headless starts.

A desktop installation keeps immutable application versions under
``<app>/versions``; a managed server installation replaces
``<root>/managed-v1/code-<digest>``.  Everything that must survive replacing
that code lives in ``<layout>/data``: the imported library, isolated
environments, the workspace and ``installation.json``.  ``operon-install.json``
at the application root is only a locator plus profile identity; the two files
deliberately do not share fields.
"""
import json
import os
import pathlib
from pathlib import Path
import re
import sys


def _native_library_directory(directory):
    if os.name == 'nt' and str(directory).startswith('\\\\?\\'):
        text = str(directory)
        directory = pathlib.Path('\\\\' + text[8:] if text.startswith('\\\\?\\UNC\\') else text[4:])
    return directory


def _layout_owner(start):
    """Return the directory that owns immutable code under ``start``, if any.

    A desktop install lays versions out as ``<app>/versions/<version>``; a
    managed server install replaces ``<root>/managed-v1/code-<digest>``.  Both
    keep mutable state in ``data/`` next to that code.
    """
    start = Path(start).resolve()
    for parent in (start, *start.parents):
        if parent.name == 'managed-v1':
            return parent
        if parent.name != 'versions' and (parent / 'versions').is_dir():
            return parent
    return None


def installed_root(code_root=None):
    """Return the layout root that owns ``versions``/``managed-v1`` or ``None``.

    Desktop: the application root (``<app>``).  Managed server: ``managed-v1``.
    The stable root is always ``<layout>/data``; see :func:`stable_root`.
    """
    candidates = []
    if code_root is not None:
        candidates.append(Path(code_root).resolve())
    try:
        import operon
        candidates.append(Path(operon.__file__).resolve())
    except Exception:  # pragma: no cover - import always succeeds in the app
        pass
    for start in candidates:
        owner = _layout_owner(start)
        if owner is not None:
            return owner
    return None


def _relocated_installation_root(start):
    """Model an installed tree that has no version directory (relocated copy)."""
    start = Path(start).resolve()
    if (start / 'operon-install.json').is_file() or (start / 'installation.json').is_file():
        return start
    return None


def stable_root(code_root=None):
    """Return the directory whose contents must outlive upgrades.

    It owns the imported library, isolated environments, the workspace and
    ``installation.json``.  Version directories are replaced on upgrade, so
    they must never store state that the next version still needs.
    """
    override = os.environ.get('OPERON_STABLE_ROOT')
    if override:
        return Path(override).expanduser().resolve()
    layout = installed_root(code_root)
    if layout is not None:
        return layout / 'data'
    start = code_root if code_root is not None else None
    if start is None:
        try:
            import operon
            start = Path(operon.__file__).resolve()
        except Exception:  # pragma: no cover
            return None
    relocated = _relocated_installation_root(start)
    if relocated is not None:
        return relocated / 'data'
    return None


def _library_has_code(root):
    libraries = Path(root) / 'libraries'
    try:
        return libraries.is_dir() and any(libraries.iterdir())
    except OSError:
        return False


def _migrate_library(legacy, stable):
    """Copy an imported library out of a legacy version directory once."""
    import shutil
    legacy, stable = Path(legacy), Path(stable)
    marker = stable / '.migrated-from'
    if marker.is_file() or _library_has_code(stable):
        return
    stable.mkdir(parents=True, exist_ok=True)
    for name in ('registry.json', 'libraries', 'resources', 'environments.json',
                 'route-collections'):
        source = legacy / name
        if not source.exists():
            continue
        target = stable / name
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True)
        else:
            shutil.copy2(source, target)
    marker.write_text(str(legacy), encoding='utf-8')


def _legacy_library(layout):
    """Locate the newest imported library left inside a version directory."""
    layout = Path(layout)
    if layout.name == 'managed-v1':
        candidates = [path for path in layout.glob('code-*') if path.is_dir()]
    else:
        candidates = [layout]
        versions = layout / 'versions'
        if versions.is_dir():
            candidates.extend(path for path in versions.iterdir() if path.is_dir())
    ordered = sorted((path for path in candidates
                      if path.is_dir() and path.name not in {'data', 'library'}),
                     key=lambda item: item.name, reverse=True)
    for child in ordered:
        candidate = child / 'library'
        if _library_has_code(candidate) or (candidate / 'registry.json').is_file():
            return candidate
    return None


def library_root(code_root=None):
    """Return the directory that stores the imported operator library.

    The imported registry, code roots and resource manifests belong to the
    stable root, so replacing a version can never discard them.  A legacy
    version directory is copied in once; source checkouts keep their existing
    layout.
    """
    layout = installed_root(code_root)
    stable = stable_root(code_root)
    if layout is not None and stable is not None:
        stable_library = stable / 'library'
        if not _library_has_code(stable_library):
            legacy = _legacy_library(layout)
            if legacy is not None:
                _migrate_library(legacy, stable_library)
        return _native_library_directory(stable_library)
    candidates = []
    if code_root is not None:
        candidates.append(Path(code_root).resolve())
    try:
        import operon
        candidates.append(Path(operon.__file__).resolve())
    except Exception:  # pragma: no cover - import always succeeds in the app
        pass
    for start in candidates:
        for parent in (start, *start.parents):
            candidate = parent / 'library'
            if (candidate / 'registry.json').is_file() or (candidate / 'libraries').is_dir():
                return _native_library_directory(candidate)
    return None


def _read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _identity_locator(root):
    """Locate the install identity only where a real installation can own one.

    Never walk every ancestor: a stray ``operon-install.json`` in a shared temp
    directory must not turn an unrelated tree into an isolated installation.
    """
    root = Path(root).resolve()
    candidate = root / 'operon-install.json'
    if candidate.is_file():
        return candidate
    layout = installed_root(root)
    if layout is not None:
        application = layout.parent if layout.name == 'managed-v1' else layout
        candidate = application / 'operon-install.json'
        if candidate.is_file():
            return candidate
    executable = Path(sys.executable).resolve()
    if (len(executable.parents) >= 3 and executable.parent.name == 'python'
            and executable.parent.parent.name == 'runtime'):
        prefix = executable.parents[2]
        candidate = prefix / 'operon-install.json'
        if root.is_relative_to(prefix) and candidate.is_file():
            return candidate
    return None


def _record_paths(root):
    """Ordered installation records, most authoritative first."""
    root = Path(root).resolve()
    layout = installed_root(root)
    stable = stable_root(root)
    paths = []
    if stable is not None:
        paths.append(stable / 'installation.json')
    if layout is not None:
        paths.append(layout / 'installation.json')
    paths.append(root / 'installation.json')
    locator = _identity_locator(root)
    if locator is not None:
        paths.append(locator)
    ordered, seen = [], set()
    for path in paths:
        try:
            key = path.resolve()
        except OSError:  # pragma: no cover - defensive
            continue
        if key in seen:
            continue
        seen.add(key)
        ordered.append(key)
    return ordered


def _record(root):
    """Merge the installation records without inventing missing fields."""
    merged = {}
    for path in _record_paths(root):
        value = _read_json(path)
        if not value:
            continue
        for key, item in value.items():
            if key not in merged:
                merged[key] = item
    return merged


def profile_id(root):
    value = _record(root)
    if (value.get('schema_version') != 1 or value.get('isolated') is not True or
            not re.fullmatch(r'[a-f0-9]{32}', str(value.get('profile_id', '')))):
        raise ValueError('Invalid isolated installation identity; rerun Operon Setup.')
    return value['profile_id']


def profile_namespace(root):
    """New branded installs cannot attach to an older product's profile."""
    profile_id(root)
    value = _record(root)
    product = value.get('product', 'operon')
    if not isinstance(product, str) or product.strip().lower() != 'operon':
        raise ValueError('Unknown installation product; rerun Operon Setup.')
    return '.operon'


def home_root(root):
    """Optional install-owned home directory; absent keeps the OS user profile.

    Setup may record the home directory that was active when the profile was
    created (``home`` in the installation identity).  Later launches then
    resolve the same profile even when USERPROFILE differs, e.g. an
    installation that deliberately keeps all state on a non-system drive.
    """
    raw = _record(root).get('home')
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError('Invalid installation home; rerun Operon Setup.')
    candidate = Path(os.path.expandvars(raw))
    if not candidate.is_absolute():
        raise ValueError('Installation home must be absolute; rerun Operon Setup.')
    return candidate.resolve()


def _application_root(root):
    layout = installed_root(root)
    if layout is not None:
        if layout.name == 'managed-v1':
            return layout.parent
        return layout
    return _relocated_installation_root(root)


def workspace_root(root):
    """Return the workspace that belongs to the installation, or ``None``.

    The workspace is a sibling of the application root: moving it inside
    ``data/`` would tie user data to the removable application tree (D16).
    A legacy marker may still name a workspace inside the application root;
    that path stays supported during migration.  Anything outside the sibling
    location and outside the application root is rejected.
    """
    root = Path(root).resolve()
    value = _record(root)
    raw = value.get('workspace')
    base = _application_root(root)
    sibling = (base.parent / 'workspace') if base is not None else None
    if raw is not None:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError('Invalid installation workspace; rerun Operon Setup.')
        base = base or root
        candidate = Path(os.path.expandvars(raw))
        if not candidate.is_absolute():
            candidate = base / candidate
        candidate = candidate.resolve()
        allowed = candidate == sibling or candidate.is_relative_to(base)
        if not allowed:
            raise ValueError('Installation workspace must be the sibling of the application root '
                             'or inside the installation root; rerun Operon Setup.')
        return candidate
    if base is not None:
        return sibling
    stable = stable_root(root)
    if stable is None:
        return None
    return stable / 'workspace'


def configure_environment(code_root):
    """Also isolate direct CLI/MCP starts, which do not pass through the EXE."""
    root = isolated_root(code_root)
    if root is None:
        return
    profile_namespace(root)  # Reject an invalid identity/product before changing the environment.
    for key in list(os.environ):
        upper = key.upper()
        if upper.startswith(('OPERON_', 'PYTHON', 'CONDA')) or upper in {
            'VIRTUAL_ENV', 'R_HOME', 'R_LIBS', 'R_LIBS_USER', 'R_PROFILE', 'R_ENVIRON',
            'PIP_TARGET', 'PIP_PREFIX', 'PIP_USER', 'PIP_REQUIRE_VIRTUALENV'}:
            del os.environ[key]
    code = Path(code_root).resolve()
    python = code / 'runtime/python'
    if not python.is_dir():
        python = root / 'runtime/python'
    windows = Path(os.environ.get('SystemRoot', str(Path(sys.executable).anchor)))
    os.environ['PATH'] = os.pathsep.join(map(str, (python, python / 'Scripts', windows / 'System32', windows)))
    os.environ['PYTHONNOUSERSITE'] = '1'
    os.environ['PIP_CONFIG_FILE'] = os.devnull


def isolated_root(code_root):
    locator = _identity_locator(code_root)
    return None if locator is None else locator.parent
