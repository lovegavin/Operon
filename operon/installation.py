"""Setup identity shared by desktop, CLI and headless profile resolution."""
import json
import os
import pathlib
from pathlib import Path
import re
import sys


def isolated_root(code_root):
    root = Path(code_root).resolve()
    if (root / 'operon-install.json').is_file():
        return root
    executable = Path(sys.executable).resolve()
    if len(executable.parents) >= 3 and executable.parent.name == 'python' and executable.parent.parent.name == 'runtime':
        candidate = executable.parents[2]
        if root.is_relative_to(candidate) and (candidate / 'operon-install.json').is_file():
            return candidate
    return None


def _native_library_directory(directory):
    if os.name == 'nt' and str(directory).startswith('\\\\?\\'):
        text = str(directory)
        directory = pathlib.Path('\\\\' + text[8:] if text.startswith('\\\\?\\UNC\\') else text[4:])
    return directory


def installed_root(code_root=None):
    """Return the desktop install root that owns ``versions`` or ``None``.

    A desktop installation keeps only immutable application versions under
    ``<install>/versions``; everything that must survive an upgrade lives in
    the per-user stable root returned by :func:`stable_root`.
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
        for parent in (start, *start.parents):
            if parent.parent.name == 'versions':
                return parent.parent.parent
    return None


def stable_root(code_root=None):
    """Return the per-user directory whose contents must outlive upgrades.

    The stable root owns imported libraries, isolated interpreters, resources
    and the workspace.  Version directories are replaced on upgrade, so they
    must never store state that the next version still needs.
    """
    override = os.environ.get('OPERON_STABLE_ROOT')
    if override:
        return Path(override).expanduser().resolve()
    if installed_root(code_root) is None:
        return None
    if os.name == 'nt':
        base = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
        return Path(base) / 'Operon Studio' / 'data'
    base = os.environ.get('XDG_DATA_HOME') or str(Path.home() / '.local' / 'share')
    return Path(base) / 'operon-studio'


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


def library_root(code_root=None):
    """Return the directory that stores the imported operator library.

    Desktop installs keep code, runtime and the bundled seed inside
    ``<install>/versions/<version>`` but the imported registry, code roots and
    resource manifests belong to the stable root, so replacing a version can
    never discard them.  Managed server installs and source checkouts keep
    their existing layout.
    """
    install = installed_root(code_root)
    if install is not None:
        stable = stable_root(code_root)
        stable_library = stable / 'library'
        legacy = None
        versions = install / 'versions'
        try:
            candidates = sorted((p for p in versions.iterdir() if p.is_dir()),
                                key=lambda item: item.name, reverse=True)
        except OSError:
            candidates = []
        for version in candidates:
            candidate = version / 'library'
            if _library_has_code(candidate):
                legacy = candidate
                break
        if legacy is not None and not _library_has_code(stable_library):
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

def profile_id(root):
    value = json.loads((Path(root) / 'operon-install.json').read_text(encoding='utf-8'))
    if (value.get('schema_version') != 1 or value.get('isolated') is not True or
            not re.fullmatch(r'[a-f0-9]{32}', str(value.get('profile_id', '')))):
        raise ValueError('Invalid isolated installation identity; rerun Operon Setup.')
    return value['profile_id']


def profile_namespace(root):
    """New branded installs cannot attach to an older product's profile."""
    profile_id(root)
    value = json.loads((Path(root) / 'operon-install.json').read_text(encoding='utf-8'))
    product = value.get('product', 'operon')
    if not isinstance(product, str) or product not in {'operon', 'operon'}:
        raise ValueError('Unknown installation product; rerun Operon Setup.')
    return '.' + product


def home_root(root):
    """Optional install-owned home directory; absent keeps the OS user profile.

    Setup may record the home directory that was active when the profile was
    created (``home`` in ``operon-install.json``).  Later launches then resolve
    the same profile even when USERPROFILE differs, e.g. an installation that
    deliberately keeps all state on a non-system drive.
    """
    root = Path(root).resolve()
    value = json.loads((root / 'operon-install.json').read_text(encoding='utf-8'))
    raw = value.get('home')
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError('Invalid installation home; rerun Operon Setup.')
    candidate = Path(os.path.expandvars(raw))
    if not candidate.is_absolute():
        raise ValueError('Installation home must be absolute; rerun Operon Setup.')
    return candidate.resolve()


def workspace_root(root):
    """Optional install-owned workspace; absent markers keep the legacy profile path."""
    root = Path(root).resolve()
    value = json.loads((root / 'operon-install.json').read_text(encoding='utf-8'))
    raw = value.get('workspace')
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError('Invalid installation workspace; rerun Operon Setup.')
    base = root.parent.parent if root.parent.name == 'versions' else root
    candidate = Path(os.path.expandvars(raw))
    if not candidate.is_absolute():
        candidate = base / candidate
    candidate = candidate.resolve()
    if candidate == base or not candidate.is_relative_to(base):
        raise ValueError('Installation workspace must be inside the installation root; rerun Operon Setup.')
    return candidate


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
    python = root / 'runtime/python'
    windows = Path(os.environ.get('SystemRoot', str(Path(sys.executable).anchor)))
    os.environ['PATH'] = os.pathsep.join(map(str, (python, python / 'Scripts', windows / 'System32', windows)))
    os.environ['PYTHONNOUSERSITE'] = '1'
    os.environ['PIP_CONFIG_FILE'] = os.devnull
