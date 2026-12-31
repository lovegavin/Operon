"""Locate the optional, independently shipped reference library without imports.

The relative layout inside a seed is stable so v3 source hashes, entry points and
offline provider bundles remain portable. No operator code runs during discovery.
"""
import importlib.util
import os
from pathlib import Path

INDEX = Path('operonsi/builtin_packages.json')


_CHECKOUT_ROOT = None  # Cached: resolving the UNC checkout costs a syscall per document.

def source_root(root=None):
    global _CHECKOUT_ROOT
    if root is not None:
        root = Path(root).resolve()
        nested = root / 'library/seed'
        return nested if (nested / 'src/task/step/steps').is_dir() else root
    if _CHECKOUT_ROOT is not None and (_CHECKOUT_ROOT / 'src/task/step/steps').is_dir():
        return _CHECKOUT_ROOT
    checkout = Path(__file__).resolve().parents[1] / 'library/seed'
    if (checkout / 'src/task/step/steps').is_dir():
        _CHECKOUT_ROOT = checkout
        return checkout
    spec = importlib.util.find_spec('operonsi_builtin_library')
    if spec and spec.submodule_search_locations:
        installed = Path(next(iter(spec.submodule_search_locations)))
        if (installed / 'src/task/step/steps').is_dir():
            _CHECKOUT_ROOT = installed
            return installed
    libraries = os.environ.get('OPERONSI_LIBRARIES_ROOT')
    if libraries:
        seed_root = Path(libraries) / 'operonsi-seed'
        for candidate in sorted(seed_root.glob('*/operonsi_library/operonsi-seed')):
            if (candidate / 'src/task/step/steps').is_dir():
                _CHECKOUT_ROOT = candidate
                return candidate
    return None


def clear_source_root_cache():
    """Tests and library installs invalidate the checkout lookup."""
    global _CHECKOUT_ROOT
    _CHECKOUT_ROOT = None


def asset_path(relative):
    root = source_root()
    return (root if root is not None else Path(__file__).parent / '_no_library') / relative


def implementation_paths(relative):
    root = source_root()
    return [str(root / relative)] if root is not None else []
