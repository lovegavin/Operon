"""Operator library contracts (binding, discovery helpers) and installed libraries."""

from importlib import import_module as _import_module

from operonsi.libraries.installer import (
    deploy_assets,
    fetch_library_assets,
    search_library_asset,
    fetch_status,
    verify_library_assets,
    install_library,
    libraries_root,
    library_path,
    list_libraries,
    list_operators,
    resolve_library,
    show_operator,
    uninstall_library,
)
from operonsi.libraries.manifest import (
    LIBRARY_MANIFEST_FILE,
    SCHEMA_ID,
    LibraryError,
    canonical_library,
    load_manifest,
    read_manifest_document,
    validate_library_name,
    validate_library_version,
    validate_manifest,
)
from operonsi.libraries.package import (
    build_library_wheel,
    canonical_json_bytes,
    payload_digest,
    payload_files,
    read_library_wheel,
    wheel_filename,
)

# Only explicit access to these exports needs the historical graph models.
_BINDING_EXPORTS = (
    "BindingError",
    "OperatorBinding",
    "backfill_graph",
    "ensure_bindings_present",
    "ensure_bindings_valid",
    "installed_versions",
    "load_bindings",
    "resolve_operator_binding",
    "validate_graph_bindings",
)

__all__ = sorted([
    *_BINDING_EXPORTS,
    "LIBRARY_MANIFEST_FILE",
    "LibraryError",
    "SCHEMA_ID",
    "build_library_wheel",
    "canonical_json_bytes",
    "canonical_library",
    "deploy_assets",
    "install_library",
    "libraries_root",
    "library_path",
    "list_libraries",
    "list_operators",
    "load_manifest",
    "payload_digest",
    "payload_files",
    "read_library_wheel",
    "read_manifest_document",
    "resolve_library",
    "show_operator",
    "uninstall_library",
    "validate_library_name",
    "validate_library_version",
    "validate_manifest",
    "wheel_filename",
])


def __getattr__(name: str):
    if name != "binding" and name not in _BINDING_EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    binding = _import_module(".binding", __name__)
    value = binding if name == "binding" else getattr(binding, name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__, "binding"})
