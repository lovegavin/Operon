"""Gateway (pool) dispatch target resolution -- REMOTE-CAPSULE-v1 section 2.2.

A tree never talks to the network: the pool that launched it is its only exit.
Handing a capsule to that pool is an abstract step with no separate RPC,
channel or packet, so nothing in this module is a transport or a connection.

The pool's target set is flat: itself and every connected gateway.  Resolving a
target answers where a capsule goes and which tree has to execute it:

* ``None`` / ``"self"`` / ``"local"`` -- execute in this fixed root.  The pool
  picks the best installed tree for the slot ABI (and version) the capsule
  needs (:func:`select_local_tree`); ``egress`` is ``False`` because no packet
  leaves the machine.
* ``<profile id>`` -- forward to that remote gateway profile; ``egress`` is
  ``True``.  This function only resolves; connectivity and availability stay
  with the caller.

The local root is an ordinary member of that set, not a special case.  There
is no identity comparison in :func:`resolve_target`, and choosing the local
root is not a self-connection: transport-level peer registration is a separate
concern that this module neither duplicates nor pre-empts.

A tree only executes tasks the pool dispatches; it never runs a capsule on its
own.  :func:`dispatch_capsule` is that single entry: it resolves the target and
executes locally only through :func:`execute_capsule_on_tree` on a live pool.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from .tree_registry import TreeRegistry

# Reserved target words that mean "this pool's own root".  Parsed
# case-insensitively so gateway callers do not need to normalize first.
LOCAL_TARGETS = ("self", "local", "")

SLOT_ABI_UNAVAILABLE = "slot_abi_unavailable"
SLOT_REQUIREMENT_INVALID = "slot_requirement_invalid"


class DispatchError(RuntimeError):
    """A dispatch resolution failure: stable code plus JSON-safe details."""

    def __init__(self, code, message="", *, details=None):
        self.code = str(code or "dispatch_error")
        self.details = dict(details or {})
        super().__init__(message or self.code)

    def as_dict(self):
        return {"error": {"code": self.code, "message": str(self), "details": dict(self.details)}}


def _version_key(value):
    """Sort key for dotted versions such as ``6.0.9`` or ``2.0``.

    Numeric segments compare as integers, so ``6.0.10`` sorts above ``6.0.9``.
    A value with no digits sorts below everything numeric.
    """
    parts = re.findall(r"\d+", str(value or ""))
    return tuple(int(part) for part in parts) if parts else (-1,)


def _component(value, field):
    """Validate one path component used below ``slots/``."""
    text = str(value or "").strip()
    if not text or text in (".", "..") or "/" in text or "\\" in text:
        raise DispatchError(
            SLOT_REQUIREMENT_INVALID,
            f"{field} must be a single path component: {value!r}",
            details={field: str(value)},
        )
    return text


def _slot_versions(tree_path, slot_abi):
    """Installed slot versions for one ABI, newest first."""
    abi_dir = Path(tree_path) / "slots" / slot_abi
    try:
        entries = [entry for entry in abi_dir.iterdir() if entry.is_dir()]
    except OSError:
        return []
    return sorted((entry.name for entry in entries), key=_version_key, reverse=True)


def _candidates(root, required_slot_abi, required_slot_version):
    """Every installed tree that satisfies the slot requirement, best first.

    Returns ``(abi, version, candidates, installed)`` where ``installed`` lists
    the registry tree fingerprints for error details.
    """
    abi = None if required_slot_abi is None else _component(required_slot_abi, "required_slot_abi")
    version = None if required_slot_version is None else _component(
        required_slot_version, "required_slot_version")
    if version is not None and abi is None:
        raise DispatchError(
            SLOT_REQUIREMENT_INVALID,
            "required_slot_version needs required_slot_abi",
            details={"required_slot_version": version},
        )
    records = TreeRegistry(root).trees()
    candidates = []
    for record in records:
        tree_path = Path(str(record.get("path") or ""))
        slot_version = None
        if abi is not None:
            if version is not None:
                available = [version] if (tree_path / "slots" / abi / version).is_dir() else []
            else:
                available = _slot_versions(tree_path, abi)
            slot_version = available[0] if available else None
            if slot_version is None:
                continue
        candidates.append({
            "tree_fp": record["tree_fp"],
            "version": record.get("version"),
            "path": str(tree_path),
            "slot_abi": abi,
            "slot_version": slot_version,
        })
    # Best first: higher tree version, then smaller tree_fp for a stable tie.
    candidates.sort(key=lambda item: item["tree_fp"])
    candidates.sort(key=lambda item: _version_key(item["version"]), reverse=True)
    return abi, version, candidates, [record["tree_fp"] for record in records]


def _capability_choice(root, required_slot_abi, required_slot_version):
    """The tree the capability view picks for this requirement, if any.

    A tree declares ``SLOT_ABI``/``SLOT_MINORS`` in its own ``operon/version.py``;
    :func:`operon.tree_capability.select_executor` ranks those declarations.  It
    is a preference, not the whole answer: only a tree that also ships the slot
    under ``slots/`` can execute it, which the caller verifies.
    """
    from .tree_capability import select_executor

    try:
        chosen = select_executor(
            TreeRegistry(root),
            abi=required_slot_abi,
            minor_version=required_slot_version,
        )
    except (OSError, ValueError):
        return ""
    return str((chosen or {}).get("tree_fp") or "")


def select_local_tree(root, required_slot_abi=None, required_slot_version=None):
    """Pick the local tree that should execute a capsule in ``root``.

    A requirement of ``None`` does not filter: every installed tree qualifies.
    With a requirement the tree directory must contain
    ``slots/<slot_abi>/<slot_version>/``; an omitted version means "any
    installed version of this ABI", newest first.

    Among the trees that do ship the slot, the capability view
    (:func:`operon.tree_capability.select_executor`) decides which one runs it;
    trees that predate ``operon/version.py`` fall back to version order.

    Returns ``{"tree_fp", "version", "path", "slot_abi", "slot_version",
    "candidates"}`` where ``candidates`` is the ordered list the receipt can
    record.  Raises :class:`DispatchError` with code ``slot_abi_unavailable``
    when no installed tree satisfies the requirement.
    """
    abi, version, candidates, installed = _candidates(
        root, required_slot_abi, required_slot_version)
    if not candidates:
        raise DispatchError(
            SLOT_ABI_UNAVAILABLE,
            "no installed tree provides slot ABI "
            + str(required_slot_abi)
            + (f" version {version}" if version is not None else ""),
            details={
                "required_slot_abi": required_slot_abi,
                "required_slot_version": required_slot_version,
                "trees": installed,
            },
        )
    preferred = _capability_choice(root, required_slot_abi, required_slot_version)
    selected = next(
        (dict(candidate) for candidate in candidates if candidate["tree_fp"] == preferred),
        dict(candidates[0]),
    )
    selected["candidates"] = candidates
    return selected


def resolve_target(root, target=None, *, required_slot_abi=None, required_slot_version=None):
    """Resolve one pool target: where the capsule goes and whether it egresses.

    ``target`` is ``None``/``"self"``/``"local"`` for this pool's own root, or a
    remote gateway profile id.  The local branch selects the best tree for the
    capsule's slot requirement; the remote branch is resolution only (no
    connection is opened here).

    Both outcomes are ordinary members of the same target set: a local target
    is not rejected or special-cased, and there is no identity comparison.
    """
    name = "" if target is None else str(target).strip()
    if name.lower() in LOCAL_TARGETS:
        tree = select_local_tree(
            root,
            required_slot_abi=required_slot_abi,
            required_slot_version=required_slot_version,
        )
        return {"kind": "local", "tree": tree, "egress": False}
    return {"kind": "remote", "profile": name, "egress": True}


POOL_UNAVAILABLE = "pool_unavailable"
REMOTE_FORWARD_UNAVAILABLE = "remote_forward_unavailable"
TREE_UNKNOWN = "tree_unknown"


def pool_is_running(root=None):
    """True when this fixed root has a live gateway pool process."""
    from . import gateway

    try:
        return bool(gateway.status(root=root).get("running"))
    except Exception:  # noqa: BLE001 - an unreadable state file is "not running"
        return False


def _tree_record(root, tree_fp):
    """Describe one explicitly named tree; it must already be installed."""
    wanted = str(tree_fp)
    for record in TreeRegistry(root).trees():
        if str(record.get("tree_fp") or "") == wanted:
            return {
                "tree_fp": wanted,
                "version": str(record.get("version") or ""),
                "path": str(record.get("path") or ""),
                "slot_abi": None,
                "slot_version": None,
                "candidates": [],
            }
    raise DispatchError(
        TREE_UNKNOWN,
        f"no installed tree has fingerprint {wanted}",
        details={"tree_fp": wanted},
    )


def _selected_tree(tree, root=None):
    """Accept a tree the caller already selected instead of selecting again.

    A preselection is a record shaped like :func:`select_local_tree`'s answer
    (``tree_fp`` plus, optionally, ``version``/``path``/``slot_*``).  Dispatch
    executes on it as given and never re-runs a selector, so a caller that
    resolved a plan for one tree cannot have another tree substituted.
    """
    if isinstance(tree, Mapping):
        tree_fp = str(tree.get("tree_fp") or "").strip()
        if not tree_fp:
            raise DispatchError(
                TREE_UNKNOWN,
                "the selected tree names no fingerprint",
                details={"selected_tree": sorted(str(key) for key in tree)},
            )
        return {
            "tree_fp": tree_fp,
            "version": str(tree.get("version") or ""),
            "path": str(tree.get("path") or ""),
            "slot_abi": tree.get("slot_abi"),
            "slot_version": tree.get("slot_version"),
            "candidates": list(tree.get("candidates") or []),
        }
    return _tree_record(root, tree)


def execute_capsule_on_tree(
    pool,
    capsule_id,
    *,
    tree_fp,
    tree_root=None,
    required_slot_abi=None,
    required_slot_version=None,
    execute=True,
    runner=None,
    run_id=None,
    requested_by=None,
):
    """Run one capsule on the tree the pool selected.

    This is the tree-side execution seam and it is internal to dispatch: the
    tree never exposes a public run API or CLI.  ``pool`` is the live gateway's
    capsule service; ``tree_fp`` is the executor named by the pool's selection.
    """
    run = getattr(pool, "run", None)
    if not callable(run):
        raise DispatchError(
            POOL_UNAVAILABLE,
            "the gateway pool handle cannot run capsules",
            details={"pool": type(pool).__name__},
        )
    return run(
        capsule_id,
        execute=execute,
        runner=runner,
        run_id=run_id,
        requested_by=requested_by,
        target="self",
        tree_fp=str(tree_fp),
        tree_root=tree_root,
        need_slot_abi=required_slot_abi,
        need_slot_minor=required_slot_version,
    )


def dispatch_capsule(
    root,
    capsule_id,
    *,
    target=None,
    required_slot_abi=None,
    required_slot_version=None,
    tree_fp=None,
    selected_tree=None,
    execute=True,
    runner=None,
    pool=None,
    forward=None,
    run_id=None,
    requested_by=None,
):
    """The one execution entry: the pool dispatches every capsule run.

    ``target`` defaults to ``self``.  A local target executes without any
    packet (``egress`` is ``False``); a remote profile is handed to ``forward``
    (the pool's transport) and ``egress`` is ``True``.

    The executor is decided once, by the caller: when ``selected_tree`` (the
    record ``operon.instruction``/``operon.slot_select`` already resolved) or
    ``tree_fp`` is given, dispatch executes on exactly that tree and does not
    select again.  Only an unspecified executor falls back to
    :func:`select_local_tree` (the capability view).

    A local run needs the live pool: without it the call fails with
    ``pool_unavailable`` instead of executing the capsule in the caller's
    process.  A tree never runs a capsule on its own.
    """
    name = "" if target is None else str(target).strip()
    if name.lower() in LOCAL_TARGETS:
        if selected_tree is not None:
            tree = _selected_tree(selected_tree, root)
        elif tree_fp:
            tree = _tree_record(root, tree_fp)
        else:
            tree = select_local_tree(
                root,
                required_slot_abi=required_slot_abi,
                required_slot_version=required_slot_version,
            )
        resolution = {"kind": "local", "tree": tree, "egress": False}
    else:
        if tree_fp or selected_tree is not None:
            raise DispatchError(
                SLOT_REQUIREMENT_INVALID,
                "tree_fp only names a local executor; a remote target is a profile",
                details={"target": name, "tree_fp": str(tree_fp or "")},
            )
        resolution = resolve_target(
            root,
            target=name,
            required_slot_abi=required_slot_abi,
            required_slot_version=required_slot_version,
        )

    if resolution["kind"] == "remote":
        if forward is None:
            raise DispatchError(
                REMOTE_FORWARD_UNAVAILABLE,
                "the pool has no transport wired to forward this target",
                details={"profile": resolution["profile"]},
            )
        receipt = forward(resolution["profile"], capsule_id, execute=execute)
        return {
            "ok": True,
            "kind": "remote",
            "profile": resolution["profile"],
            "egress": True,
            "forwarded": True,
            "run": receipt,
            "resolution": resolution,
        }

    if pool is None:
        if not pool_is_running(root):
            raise DispatchError(
                POOL_UNAVAILABLE,
                "the gateway pool is not running for this root",
                details={"root": str(root)},
            )
        raise DispatchError(
            POOL_UNAVAILABLE,
            "a local execution needs the running pool's capsule service handle",
            details={"root": str(root)},
        )

    run = execute_capsule_on_tree(
        pool,
        capsule_id,
        tree_fp=resolution["tree"]["tree_fp"],
        tree_root=root,
        required_slot_abi=required_slot_abi,
        required_slot_version=required_slot_version,
        execute=execute,
        runner=runner,
        run_id=run_id,
        requested_by=requested_by,
    )
    return {
        "ok": True,
        "kind": "local",
        "egress": False,
        "tree": resolution["tree"],
        "run": run,
        "resolution": resolution,
    }
