"""Namespaced protocol identifiers for Operon 1.0.0.

Every persisted format, wire format and public surface in this epoch is
versioned independently and starts at 1. See
``docs/design/OPERON-MODEL-1.0.0.md`` section 1.2 for the registry table.

There is deliberately no global protocol number: callers must name the
protocol they speak (``protocol_id("capsule")`` -> ``"capsule/1"``), so a
future revision of one protocol cannot be confused with a revision of
another.
"""

from __future__ import annotations

#: The single registry of protocols in Operon 1.0.0. Ordered as in the model.
PROTOCOLS = {
    "operator-sdk": 1,
    "slot-interpreter": 1,
    "slot-manifest": 1,
    "capsule": 1,
    "asset-requirements": 1,
    "asset-plan": 1,
    "asset-store": 1,
    "envelope": 1,
    "receipt": 1,
    "remote-handshake": 1,
    "mcp-token": 1,
    "ui": 1,
    "module": 1,
    "graph": 1,
    "env-lock": 1,
    "builtin": 1,
    "release": 1,
    "data": 1,
}

PROTOCOL_IDS = tuple(PROTOCOLS)


def protocol_id(name: str) -> str:
    """Return the canonical ``<name>/<major>`` identifier.

    Raises ``KeyError`` for an unregistered name: silently inventing a
    protocol is exactly the failure this registry exists to prevent.
    """

    return f"{name}/{PROTOCOLS[name]}"


def protocol_major(identifier: str) -> tuple[str, int]:
    """Split a canonical identifier into ``(name, major)``."""

    name, _, major = identifier.rpartition("/")
    if name not in PROTOCOLS or not major.isdigit():
        raise ValueError(f"unknown protocol identifier: {identifier!r}")
    return name, int(major)


def is_current(identifier: str) -> bool:
    """True when the identifier names a registered protocol at this epoch."""

    try:
        name, major = protocol_major(identifier)
    except ValueError:
        return False
    return PROTOCOLS[name] == major


__all__ = [
    "PROTOCOLS",
    "PROTOCOL_IDS",
    "protocol_id",
    "protocol_major",
    "is_current",
]
