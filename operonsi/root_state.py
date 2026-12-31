"""Read-only root state and landing-pad validation for the three-product split.

The install surface is three products (design
``docs/design/PRODUCT-SPLIT-2026-12-11.md``):

* **Root & gateway** - the install root's identity (``<root>/data/root_id``),
  the gateway process and its ``gateway.json``.  First installation creates the
  root, installs the first tree and starts the gateway; later tree installs
  never replace or restart it.
* **Tree** - a pure application tree.  Installing, upgrading or deleting a tree
  does not touch the gateway lifecycle; a tree finds its gateway through
  ``gateway.json``.
* **Landing pad** - the minimal managed host that the *user* prepares by hand on
  the target machine.  It produces ``landing-pad.json``; the gateway only
  connects to a declared landing pad and never performs a first login, creates
  a root or stores initial credentials.

Nothing here writes.  :func:`root_initialized`, :func:`first_run` and
:func:`landing_pad_validate` only read the filesystem, so they work while the
gateway is stopped, on a read-only mount, and before ``root_id`` exists.  In
particular this module never imports :mod:`operonsi.gateway` (whose
``gateway.json`` is a live process record that is removed when the gateway
stops) and never calls :func:`operonsi.tree_registry.root_id`, because that
helper creates the identity file when it is missing.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ROOT_FP_PREFIX = "root:"
ROOT_FP_DOMAIN = "root-v1"

GATEWAY_NAME = "gateway.json"
ROOT_ID_NAME = "root_id"

#: Where a root marker may live, relative to the install root.  The first entry
#: is the tree-local position, the second the stable-root position of design
#: D39, the third the stable-root position written by the current C# installer
#: (``<root>/data``).  Readers accept all of them; writers keep one position.
GATEWAY_CANDIDATES = ("gateway.json", "root/gateway.json", "data/gateway.json")
ROOT_ID_CANDIDATES = ("data/root_id", "root/root_id")

#: Action sequence the installer runs when the root is not initialized yet.
FIRST_INSTALL_ACTIONS = ("create_root", "install_tree", "start_gateway")
#: Action sequence for every later tree: the gateway is not restarted.
ADD_TREE_ACTIONS = ("install_tree",)

LANDING_PAD_SCHEMA = "landing-pad/1"
LANDING_PAD_FIELDS = ("root_fp", "username", "host", "port", "key_path",
                      "managed_root", "protocol")
LANDING_PAD_PROTOCOLS = ("ssh",)
LANDING_PAD_MISSING = "landing_pad_missing"
LANDING_PAD_INVALID = "landing_pad_invalid"
LANDING_PAD_UNREACHABLE = "landing_pad_unreachable"
LANDING_PAD_CODES = (LANDING_PAD_MISSING, LANDING_PAD_INVALID,
                     LANDING_PAD_UNREACHABLE)


def _as_path(root):
    return Path(root).expanduser()


def _candidate(root, relative):
    path = _as_path(root) / relative
    return path if path.is_file() else None


def _gateway_record(root=None, gateway_state=None):
    """The ``gateway.json`` that proves a root was initialized, if any.

    ``gateway_state`` is an explicit extra location for the live record that an
    existing gateway keeps outside the install root (today ``ensure_gateway``
    writes into the managed-pool root).  The installer passes it on an upgrade,
    so a machine that already ran a gateway is not mistaken for a fresh root.
    """
    if gateway_state is not None:
        explicit = Path(gateway_state).expanduser()
        explicit = explicit / GATEWAY_NAME if explicit.is_dir() else explicit
        if explicit.is_file():
            return explicit
    for relative in GATEWAY_CANDIDATES:
        found = _candidate(root, relative)
        if found is not None:
            return found
    return None


def _root_id_file(root):
    for relative in ROOT_ID_CANDIDATES:
        found = _candidate(root, relative)
        if found is not None:
            return found
    return None


def read_root_id(root):
    """The stored root identity, or ``None``; never creates the file.

    An empty or unreadable identity file counts as no identity, because the
    root writer would mint a fresh id for it.
    """
    return _read_identity(_root_id_file(root))


def read_data_root_id(directory, *, root=None):
    """Read the identity of this data directory without initializing a root."""
    directory = Path(directory)
    parent = Path(root).expanduser() if root is not None else directory.parent
    if directory.resolve() == (parent / "data").resolve():
        return read_root_id(parent)
    return _read_identity(directory / ROOT_ID_NAME)


def _read_identity(path):
    if path is None:
        return None
    try:
        value = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return value or None


def root_fingerprint(root):
    """``root:<sha256("root-v1\\n" + normcase(root) + "\\n" + root_id)[:32]``.

    Same formula as :func:`operonsi.tree_registry.root_fingerprint`, computed from
    the stored id without creating one; returns ``None`` when the root has no
    identity yet.
    """
    return _fingerprint(root, read_root_id(root))


def runtime_fingerprint(root, data):
    """Read the identity for an active installation, including a separate OPERONSI_DATA."""
    from .paths import data_dir

    directory = _as_path(data).resolve()
    if directory != data_dir(root).resolve():
        return None
    if directory == (_as_path(root) / "data").resolve():
        return root_fingerprint(root)
    return _fingerprint(root, _read_identity(directory / ROOT_ID_NAME))


def _fingerprint(root, root_id):
    if root_id is None:
        return None
    base = Path(root).expanduser().resolve()
    raw = ROOT_FP_DOMAIN + "\n" + os.path.normcase(str(base)) + "\n" + root_id
    return ROOT_FP_PREFIX + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def root_initialized(root, *, gateway_state=None):
    """True when ``gateway.json`` or ``root_id`` exists for this install root.

    First-run and already-used are decided by the root and gateway product
    only.  ``trees.json`` and the installer receipt are *not* consulted: they
    describe trees, and a root whose trees were all deleted is still an
    initialized root.
    """
    if _gateway_record(root, gateway_state) is not None:
        return True
    return read_root_id(root) is not None


def first_run(root, *, gateway_state=None):
    """The install decision for one explicit install root.

    ``mode`` is ``"first_install"`` (create the root, install the first tree,
    start the gateway) or ``"add_tree"`` (install one more tree, leave the
    gateway alone).  ``reason`` names the marker that decided it.
    """
    base = _as_path(root)
    gateway = _gateway_record(root, gateway_state)
    root_id_file = _root_id_file(root)
    root_id = read_root_id(root)
    if gateway is not None:
        reason = "gateway_present"
    elif root_id is not None:
        reason = "root_id_present"
    else:
        reason = "no_marker"
    initialized = reason != "no_marker"
    return {
        "root": str(base),
        "initialized": initialized,
        "mode": "add_tree" if initialized else "first_install",
        "reason": reason,
        "gateway": str(gateway) if gateway is not None else None,
        "root_id_file": str(root_id_file) if root_id is not None else None,
        "root_fp": root_fingerprint(root),
        "actions": list(ADD_TREE_ACTIONS if initialized else FIRST_INSTALL_ACTIONS),
    }


def _error(field, code, message):
    return {"field": field, "code": code, "message": message}


def _is_absolute_path(text):
    """Absolute on the target machine: POSIX root or a native absolute path.

    A landing pad may describe a Linux target while the checker runs on Windows,
    so a leading ``/`` counts even where :meth:`pathlib.Path.is_absolute` says
    otherwise for the current platform.
    """
    return text.startswith("/") or Path(text).is_absolute()


def _absolute_string(field, value, errors):
    if not isinstance(value, str) or not value.strip():
        errors.append(_error(field, "field_invalid", f"{field} must be a non-empty string"))
        return None
    text = value.strip()
    if not _is_absolute_path(text) or "\x00" in text:
        errors.append(_error(field, "field_invalid",
                             f"{field} must be an absolute path on the target machine"))
        return None
    return text


def _writable_directory(path):
    try:
        return path.is_dir() and os.access(path, os.W_OK | os.X_OK)
    except OSError:
        return False


def landing_pad_validate(path, *, check_paths=False):
    """Validate a ``landing-pad/1`` document without touching the target.

    The landing pad is written once, by hand, on the target machine; the gateway
    only reads it.  Structure is always validated (``root_fp``/``username``/
    ``host``/``port``/``key_path``/``managed_root``/``protocol``).  When
    ``check_paths`` is true the landing-pad producer also proves the local
    prerequisites: the authorized public key file exists and ``managed_root`` is
    a writable directory.  The gateway validates with ``check_paths=False``
    because those paths are on the far machine; it re-checks them after
    connecting, and reports ``landing_pad_unreachable`` when it cannot connect.

    Returns ``{"ok", "path", "schema", "code", "errors", "pad"}`` where ``code``
    is one of :data:`LANDING_PAD_CODES` or ``None``.  Extra keys are ignored so
    a newer landing-pad writer may add fields without breaking this reader.
    """
    document = Path(path).expanduser()
    result = {"ok": False, "path": str(document), "schema": None,
              "code": None, "errors": [], "pad": None}
    if not document.is_file():
        result["code"] = LANDING_PAD_MISSING
        result["errors"].append(_error(None, "file_missing",
                                       f"landing pad not found: {document}"))
        return result
    try:
        pad = json.loads(document.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        result["code"] = LANDING_PAD_INVALID
        result["errors"].append(_error(None, "file_unreadable", str(exc)))
        return result
    except ValueError as exc:
        result["code"] = LANDING_PAD_INVALID
        result["errors"].append(_error(None, "not_json", str(exc)))
        return result

    if not isinstance(pad, dict):
        result["code"] = LANDING_PAD_INVALID
        result["errors"].append(_error(None, "not_object",
                                       "landing pad must be a JSON object"))
        return result

    errors = result["errors"]
    schema = pad.get("schema")
    result["schema"] = schema
    if schema != LANDING_PAD_SCHEMA:
        errors.append(_error("schema", "schema_unsupported",
                             f"schema must be {LANDING_PAD_SCHEMA!r}, got {schema!r}"))

    missing = [name for name in LANDING_PAD_FIELDS if name not in pad]
    for name in missing:
        errors.append(_error(name, "field_missing", f"{name} is required"))

    root_fp = pad.get("root_fp")
    if "root_fp" not in missing:
        if not isinstance(root_fp, str) or not root_fp.startswith(ROOT_FP_PREFIX) or \
                len(root_fp) != len(ROOT_FP_PREFIX) + 32 or \
                any(char not in "0123456789abcdef" for char in root_fp[len(ROOT_FP_PREFIX):]):
            errors.append(_error("root_fp", "root_fp_invalid",
                                 "root_fp must be 'root:' plus 32 lowercase hex digits"))

    username = pad.get("username")
    if "username" not in missing:
        if not isinstance(username, str) or not username.strip():
            errors.append(_error("username", "field_invalid",
                                 "username must be a non-empty string"))
        elif any(char.isspace() for char in username) or "@" in username or ":" in username:
            errors.append(_error("username", "field_invalid",
                                 "username must not contain whitespace, '@' or ':'"))

    host = pad.get("host")
    if "host" not in missing:
        if not isinstance(host, str) or not host.strip():
            errors.append(_error("host", "field_invalid",
                                 "host must be a non-empty string"))
        elif any(char.isspace() for char in host) or "@" in host or "://" in host or \
                host.startswith("-"):
            errors.append(_error("host", "field_invalid",
                                 "host must be a bare internet host name or address"))

    port = pad.get("port")
    normalized_port = None
    if "port" not in missing:
        if isinstance(port, str) and port.strip().isdigit():
            port = int(port.strip())
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            errors.append(_error("port", "field_invalid",
                                 "port must be an integer between 1 and 65535"))
        else:
            normalized_port = port

    key_path = pad.get("key_path")
    normalized_key = None
    if "key_path" not in missing:
        normalized_key = _absolute_string("key_path", key_path, errors)

    managed_root = pad.get("managed_root")
    normalized_managed = None
    if "managed_root" not in missing:
        normalized_managed = _absolute_string("managed_root", managed_root, errors)

    protocol = pad.get("protocol")
    if "protocol" not in missing and protocol not in LANDING_PAD_PROTOCOLS:
        errors.append(_error("protocol", "protocol_unsupported",
                             f"protocol must be one of {list(LANDING_PAD_PROTOCOLS)}"))

    if check_paths:
        if normalized_key is not None and not Path(normalized_key).is_file():
            errors.append(_error("key_path", "key_missing",
                                 "authorized public key is missing on the target machine"))
        if normalized_managed is not None and not _writable_directory(
                Path(normalized_managed)):
            errors.append(_error("managed_root", "path_not_writable",
                                 "managed_root must be a writable directory on the target machine"))

    result["ok"] = not errors
    result["code"] = None if result["ok"] else LANDING_PAD_INVALID
    if result["ok"]:
        normalized = dict(pad)
        normalized["port"] = normalized_port
        normalized["key_path"] = normalized_key
        normalized["managed_root"] = normalized_managed
        result["pad"] = normalized
    return result
