"""Slot product: manifests, packages, installation and resolution (model section 3)."""

from .installer import (
    install_slot,
    list_slots,
    resolve_slot,
    slot_path,
    slots_root,
    uninstall_slot,
)
from .manifest import SlotError, validate_manifest
from .package import build_slot_package, read_slot_package

__all__ = [
    "SlotError",
    "build_slot_package",
    "install_slot",
    "list_slots",
    "read_slot_package",
    "resolve_slot",
    "slot_path",
    "slots_root",
    "uninstall_slot",
    "validate_manifest",
]
