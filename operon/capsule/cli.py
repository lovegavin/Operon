"""``operon capsule``: thin adapter over :class:`CapsuleService`.

The CLI never owns capsule semantics.  Local actions call the service
directly; execution and anything that needs the engine go through the local
HTTP API so the CLI is not a second engine.
"""

from __future__ import annotations

import json
from pathlib import Path

from .service import CapsuleService


def _store(args) -> Path:
    if getattr(args, "store", None):
        return Path(args.store).expanduser()
    from ..client import data_directory

    return Path(data_directory(getattr(args, "profile_dir", None), getattr(args, "workspace", None), getattr(args, "data_dir", None))) / "capsules"


def _service(args) -> CapsuleService:
    return CapsuleService(_store(args), created_by=f"cli:{getattr(args, 'actor', '') or 'operon'}")


def _client(args):
    from ..client import Client, data_directory

    return Client(
        Path(data_directory(getattr(args, "profile_dir", None), getattr(args, "workspace", None), getattr(args, "data_dir", None))),
        name="capsule CLI",
        scopes=["context", "edit", "run"],
        auto_start=True,
        require_api=1,
    )


def _id(args) -> str:
    value = getattr(args, "capsule_id", None)
    if not value:
        raise SystemExit("a capsule id or a .capsule archive is required")
    return str(value)


def _install_root(args) -> Path:
    """The installation root that owns ``versions/`` (trees) and ``trees.json``."""

    from ..client import data_directory

    root = Path(data_directory(getattr(args, "profile_dir", None), getattr(args, "workspace", None),
                               getattr(args, "data_dir", None)))
    return root.parent if root.name == "data" else root


def _packing(args) -> dict | None:
    """Validate a pinned slot version for packaging and report the chosen tree.

    Only packaging may pin a slot version (PLAN-PUBLISH-v1 / INSTRUCTION-v1);
    runtime never names a version, it carries its requirements in the capsule.
    """

    version = getattr(args, "slot_version", None)
    if not version:
        return None
    from ..slot_select import select_for_pack

    selection = select_for_pack(_install_root(args), version, abi=getattr(args, "slot_abi", None))
    return {"tree_fp": selection["tree_fp"], "slots": selection["slots"],
            "available": selection.get("available")}


def execute_capsule(args) -> dict:
    action = getattr(args, "capsule_action", None)
    service = _service(args)
    if action in ("build", "pack"):
        packing = _packing(args)
        built = service.build(
            _id(args),
            results=bool(getattr(args, "keep_results", False)),
            created_by=getattr(args, "created_by", None) or None,
            overlay_dir=getattr(args, "overlay", None),
        )
        return {**built, "packing": packing} if packing else built
    if action == "list":
        return service.list()
    if action == "show":
        return service.inspect(_id(args))
    if action == "open":
        return service.open_preview(_id(args))
    if action == "export":
        return service.export(_id(args), getattr(args, "output", None))
    if action == "import":
        return service.import_archive(_id(args), source_name=getattr(args, "source_name", None))
    if action == "accept":
        return service.accept(_id(args), note=getattr(args, "note", "") or "")
    if action == "reject":
        return service.reject(_id(args), reason=getattr(args, "reason", "") or "")
    if action == "repack":
        return service.repack(
            _id(args),
            keep_results=bool(getattr(args, "keep_results", False)),
            overlay_dir=getattr(args, "overlay", None),
        )
    if action == "remove":
        return service.remove(_id(args))
    if action == "asset-plan":
        return service.asset_plan(_id(args))
    if action == "run":
        target = _id(args)
        if getattr(args, "remote", False):
            client = _client(args)
            payload = {"connection": getattr(args, "connection", None), "source": target,
                       "wait": True}
            plan_file = getattr(args, "plan", None)
            if plan_file:
                payload["plan"] = json.loads(Path(plan_file).read_text(encoding="utf-8"))
            return client.request("/v1/remote/capsules", payload)
        if getattr(args, "execute", False):
            client = _client(args)
            return client.request(f"/v1/capsules/{target}/run", {"execute": True,
                                                               "run_id": getattr(args, "run_id", None)})
        return service.run(target, execute=False)
    raise SystemExit(f"unknown capsule action {action!r}")


def capsule_parser(subparsers):
    """Register ``operon capsule ...`` on an argparse subparsers object."""

    capsule = subparsers.add_parser("capsule", help="Build, inspect, export, import and run capsules")
    commands = capsule.add_subparsers(dest="capsule_action", required=True)
    common = {"help": "Local capsule store (defaults to the profile data directory)"}

    build = commands.add_parser("build", help="Build a capsule from a prepared plan directory")
    build.add_argument("capsule_id", metavar="SOURCE", help="Plan directory containing graph.json")
    build.add_argument("--overlay", help="Optional directory with params/, graph.json or inputs/ overrides")
    build.add_argument("--created-by", default=None)
    build.add_argument("--keep-results", action="store_true", help="Carry the source results tree into the capsule")
    build.add_argument("--slot-version", default=None,
                       help="Packaging may pin a slot version; an uninstallable pin fails with no_capable_tree")
    build.add_argument("--store", **common)
    build.add_argument("--profile-dir")
    build.add_argument("--workspace")
    build.add_argument("--data-dir")

    pack = commands.add_parser("pack", help="Pack a capsule (initialization); may pin a slot version, never a tree")
    pack.add_argument("capsule_id", metavar="SOURCE", help="Plan directory containing graph.json")
    pack.add_argument("--slot-version", default=None, help="Slot version the package must be able to run on")
    pack.add_argument("--slot-abi", default=None, help="Slot ABI when several are installed")
    pack.add_argument("--overlay", help="Optional directory with params/, graph.json or inputs/ overrides")
    pack.add_argument("--created-by", default=None)
    pack.add_argument("--keep-results", action="store_true", help="Carry the source results tree into the capsule")
    pack.add_argument("--store", **common)
    pack.add_argument("--profile-dir")
    pack.add_argument("--workspace")
    pack.add_argument("--data-dir")
    commands.add_parser("list", help="List local capsules").add_argument("--store", **common)

    show = commands.add_parser("show", help="Inspect one capsule")
    show.add_argument("capsule_id")
    show.add_argument("--store", **common)

    open_ = commands.add_parser("open", help="Check a capsule or archive and show what would open")
    open_.add_argument("capsule_id")
    open_.add_argument("--store", **common)

    export = commands.add_parser("export", help="Write a deterministic .capsule archive")
    export.add_argument("capsule_id")
    export.add_argument("--output")
    export.add_argument("--store", **common)

    import_ = commands.add_parser("import", help="Import a .capsule archive into the local store")
    import_.add_argument("capsule_id", metavar="ARCHIVE")
    import_.add_argument("--source-name", default=None)
    import_.add_argument("--store", **common)

    for name, text in (("accept", "Record acceptance of a capsule"), ("reject", "Record rejection of a capsule")):
        parser = commands.add_parser(name, help=text)
        parser.add_argument("capsule_id")
        parser.add_argument("--note", default="")
        parser.add_argument("--reason", default="")
        parser.add_argument("--store", **common)

    repack = commands.add_parser("repack", help="Export a runnable capsule carrying results")
    repack.add_argument("capsule_id")
    repack.add_argument("--keep-results", action="store_true", help="Keep the returned runs tree")
    repack.add_argument("--overlay")
    repack.add_argument("--store", **common)

    remove = commands.add_parser("remove", help="Remove one local capsule")
    remove.add_argument("capsule_id")
    remove.add_argument("--store", **common)

    asset_plan = commands.add_parser("asset-plan", help="Read the stored asset plan")
    asset_plan.add_argument("capsule_id")
    asset_plan.add_argument("--store", **common)

    run = commands.add_parser("run", help="Check or run a capsule")
    run.add_argument("capsule_id")
    run.add_argument("--execute", action="store_true", help="Actually run through the local API")
    run.add_argument("--remote", action="store_true", help="Submit to a connected peer instead")
    run.add_argument("--connection")
    run.add_argument("--run-id")
    run.add_argument("--plan", help="Asset plan JSON to upload before submitting to a peer")
    run.add_argument("--store", **common)
    run.add_argument("--profile-dir")
    run.add_argument("--workspace")
    run.add_argument("--data-dir")
    return capsule
