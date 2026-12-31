"""Explicit, reproducible registry maintenance; never run during GUI startup.

Local source discovery imports trusted repository code. Upstream discovery only
reads Git blobs; it neither executes nor merges upstream implementations.
"""
from copy import deepcopy
from hashlib import sha256
import argparse
import ast
import importlib
import json
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys

import yaml

from operonsi.library_location import source_root
from operonsi.port_rules import check_descriptor
ROOT = source_root() or Path(__file__).resolve().parents[1]
PACKAGE_INDEX = Path("operonsi/builtin_packages.json")
ROUTE_INDEX = Path("src/web/builtin_routes.json")
REGISTRY_STATE = Path(".registry-state.json")
SOURCE_FOLDERS = ("src/task/step/steps", "src/reader/readers")


def _stat_entry(path, root):
    st = path.stat()
    return [path.relative_to(root).as_posix(), st.st_size, st.st_mtime_ns]


def source_fingerprint(root=ROOT):
    """Cheap stat-only identity of every file the generated indexes derive from.

    Rehashing descriptors imports every operator module; keeping the previous
    stat signature lets ``maintain('check')`` skip that work until a source,
    environment assignment or route file actually changes.
    """
    base = source_root(root)
    entries = []
    for folder in SOURCE_FOLDERS:
        for path in sorted((base / folder).glob('[!_]*.py')):
            entries.append(_stat_entry(path, base))
    for extra in ("operonsi/environment_assignments.json",):
        path = base / extra
        if path.is_file():
            entries.append(_stat_entry(path, base))
    for pattern in ("**/task.yaml", "**/task.yml"):
        for path in sorted(base.glob(pattern)):
            if path.is_file():
                entries.append(_stat_entry(path, base))
    return entries


def maintenance_lock_path(destination):
    """The maintenance lock lives in writable state, never in the source tree."""
    try:
        from operonsi.client import data_directory
        state = data_directory()
        state.mkdir(parents=True, exist_ok=True)
        return state / "registry-maintenance.lock"
    except Exception:
        return Path(destination) / ".registry-maintenance.lock"


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else deepcopy(default)


def verify_operator_asset_plan(root, path, descriptor):
    """Protocol 1 requires a sibling asset plan for every bundled operator."""

    from operonsi.assets import plan as asset_plan
    from operonsi.assets.errors import AssetError
    root = Path(root)
    doc_path = Path(path).relative_to(root)
    plan_path = asset_plan.operator_plan_path(root, doc_path)
    operator_id = descriptor['id']
    if not plan_path.is_file():
        raise AssetError(
            "asset_plan_incomplete",
            "missing protocol 1 asset plan {}; run scripts/build_builtin_packages.py --refresh".format(
                plan_path.relative_to(root).as_posix()))
    document = asset_plan.load_plan(plan_path)
    owner = (document.get('source') or {}).get('operator')
    if owner is not None and owner != operator_id:
        raise AssetError(
            "asset_plan_incomplete",
            "{} declares operator {} but the descriptor is {}".format(
                plan_path.relative_to(root).as_posix(), owner, operator_id))
    available = {entry.get('id') for entry in document.get('entries') or ()}
    missing = [asset for asset in descriptor.get('required_assets') or () if asset not in available]
    if missing:
        raise AssetError(
            "asset_plan_incomplete",
            "{} does not carry required_assets for {}".format(
                plan_path.relative_to(root).as_posix(), operator_id))
    return document


def scan_sources(root=ROOT, sources=None, warnings_out=None, require_plans=True):
    """Read per-class definitions and parameter files without importing code."""
    from operonsi_sdk.declarations import DeclarationCompiler, source_declarations
    from operonsi_sdk.drift import check_source
    root = source_root(root)
    descriptors, errors, seen = [], [], set()
    compiler = DeclarationCompiler(root)
    for folder in ('src/task/step/steps', 'src/reader/readers'):
        for path in sorted((root / folder).glob('[!_]*.py')):
            source = path.relative_to(root).as_posix()
            if sources is not None and source not in sources:
                continue
            try:
                module = source[:-3].replace('/', '.')
                compiler.capture(module)
                for declaration in source_declarations(path, module):
                    if declaration['id'] in seen:
                        raise ValueError('Duplicate extension ID: ' + declaration['id'])
                    seen.add(declaration['id'])
                    descriptor = compiler.compile(declaration)
                    if descriptor['kind'] == 'operator' and require_plans:
                        verify_operator_asset_plan(root, path, descriptor)
                    issues, warnings = check_source(path.read_text(encoding='utf-8'), descriptor)
                    issues = [*issues, *check_descriptor(descriptor)]
                    if warnings_out is not None:
                        warnings_out.extend({'source': source, 'id': descriptor['id'], 'warning': w} for w in warnings)
                    if issues:
                        raise ValueError('; '.join(issues))
                    descriptors.append((descriptor, declaration.get('provider'), source))
            except Exception as exc:
                error = {'source': source, 'error': str(exc)}
                code = getattr(exc, 'code', None)
                if isinstance(code, str) and code:
                    error['code'] = code
                errors.append(error)
    try:
        compiler.verify()
    except (OSError, ValueError) as exc:
        errors.append({'source': '.', 'error': str(exc)})
    return descriptors, errors


def environment_owners(root=None):
    """Return ``{kind: {id: environment}}`` declared by the library manifest.

    Section 14.9 of the readiness handover makes the direction single: each
    environment lists the operators and readers it provides, and no descriptor
    names an environment back.  The manifest is therefore the only declaration
    a build reads; a descriptor that claims a different owner is an error.
    """

    from . import environments as _environments

    path = _environments.manifest_path(root)
    document = read_json(path, {})
    entries = document.get("environments") if isinstance(document, dict) else None
    if not isinstance(entries, dict) and isinstance(document, dict):
        entries = {key: value for key, value in document.items() if isinstance(value, dict)}
    entries = entries or {}
    owners = {"operator": {}, "reader": {}}
    for name, entry in entries.items():
        if not isinstance(entry, dict):
            continue
        for kind, field in (("operator", "operators"), ("reader", "readers")):
            for identifier in entry.get(field) or []:
                identifier = str(identifier)
                previous = owners[kind].get(identifier)
                if previous is not None and previous != str(name):
                    raise ValueError(
                        f"{base}/operonsi/environments.json: {kind} {identifier!r} is "
                        f"declared by both {previous!r} and {name!r}"
                    )
                owners[kind][identifier] = str(name)
    return owners


def environment_map(root=None):
    """Return the operator-to-environment map shipped with a legacy library tree."""

    base = source_root(root or ROOT)
    data = read_json(base / "operonsi/environment_assignments.json", {})
    mapping = data.get("operators") or {}
    default = str(data.get("default") or "core")
    return {str(key): str(value or default) for key, value in mapping.items()}, default


def stamp_environments(descriptors, root=None):
    """Check that every descriptor is owned by exactly one environment.

    The library manifest declares ownership (``operators`` / ``readers`` on each
    environment).  A tree that predates that declaration still supplies the
    legacy assignment file, and only in that case is the map written onto the
    descriptor so old bundles keep working.
    """

    base = source_root(root or ROOT)
    entries = read_json(base / "operonsi/environments.json", {}).get("environments") or {}
    known = set(entries)
    if not known:
        return descriptors
    owners = environment_owners(base)
    declared = bool(owners["operator"] or owners["reader"])
    from operonsi_sdk.declarations import declaration_hash
    for descriptor, _, source in descriptors:
        identifier = str(descriptor["id"])
        kind = "reader" if str(descriptor.get("kind") or "") == "reader" else "operator"
        resources = descriptor.setdefault("resources", {})
        claimed = str(resources.get("environment") or "")
        if declared:
            owner = owners[kind].get(identifier)
            if owner is None:
                raise ValueError(
                    f"{source}: {identifier} is not declared by any environment in "
                    f"{base}/operonsi/environments.json"
                )
            if claimed and claimed != owner:
                raise ValueError(
                    f"{source}: {identifier} declares environment {claimed!r} but "
                    f"{owner!r} owns it"
                )
            continue
        mapping, default = environment_map(base)
        owner = str(claimed or mapping.get(identifier) or default)
        if owner not in known:
            raise ValueError(f"{source}: {identifier} declares unknown environment {owner!r}")
        if claimed != owner:
            resources["environment"] = owner
            descriptor["declaration_sha"] = declaration_hash(descriptor)
    return descriptors


def package_manifest(descriptors, previous, root=None):
    from operonsi_sdk.protocol import PROTOCOL_VERSION
    stamp_environments(descriptors, root)
    owners = {(d["kind"], d["id"]): p["name"] for p in previous["packages"] for d in p["descriptors"]}
    packages = {p["name"]: {**deepcopy(p), "descriptors": []} for p in previous["packages"]}
    for descriptor, declared_owner, source in descriptors:
        key = (descriptor["kind"], descriptor["id"])
        name = declared_owner or owners.get(key) or ("operonsi-readers" if descriptor["kind"] == "reader" else "operonsi-core")
        if key in owners and name != owners[key]:
            raise ValueError(f"{source}: ownership of {descriptor['id']} cannot move from {owners[key]} to {name}")
        package = packages.setdefault(name, {"protocol_version": PROTOCOL_VERSION, "name": name, "title": name,
                                            "version": "1.0.0", "origin": "bundled", "descriptors": []})
        package["descriptors"].append(descriptor)
    from operonsi_sdk.protocol import PackageDescriptor
    for package in packages.values():
        package["protocol_version"] = PROTOCOL_VERSION
        package["descriptors"].sort(key=lambda d: (d["kind"], d["id"]))
        PackageDescriptor.model_validate(package)
    return {"protocol_version": PROTOCOL_VERSION, "packages": list(packages.values())}


def default_route_roots(root=ROOT):
    """Return the route directory for source, installed and managed layouts."""
    import sys as _sys

    override = os.environ.get("OPERONSI_ROUTES")
    if override:
        return [Path(override).resolve()]
    root = source_root(root)
    candidates = [Path(root) / "routes"]
    prefix = Path(_sys.prefix)
    short = prefix.name[4:] if prefix.name.startswith("env-") else ""
    if short:
        candidates.append(prefix.parent / ("code-" + short) / "routes")
    candidates.append(prefix / "routes")
    for candidate in candidates:
        if candidate.is_dir():
            return [candidate.resolve()]
    managed = sorted(
        (path for path in prefix.parent.glob("code-*/routes") if path.is_dir()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return [managed[0].resolve()] if managed else [Path(root) / "routes"]


def route_sources(root, route_roots=None):
    roots = [Path(p) for p in route_roots] if route_roots else default_route_roots(root)
    if not roots:
        roots = [Path(root) / "routes"]
    paths = {}
    for directory in roots:
        directory = directory if directory.is_absolute() else root / directory
        if not directory.is_dir():
            raise ValueError(f"Route directory does not exist: {directory}")
        for path in sorted(set(directory.rglob("task.yaml")) | set(directory.rglob("task.yml"))):
            paths[path.resolve()] = path.parent.relative_to(directory).as_posix()
    return sorted(paths.items(), key=lambda pair: str(pair[0]))


def normalize_numbers(raw, catalog):
    """Normalize YAML 1.1 scientific notation only for declared numeric fields."""
    specs = {item["id"]: item for item in catalog["operators"]}
    for step in raw.get("steps", []):
        spec = specs.get(step.get("name"), {})
        for key, field in spec.get("parameters_schema", {}).get("properties", {}).items():
            params = step.get("params", {})
            value = params.get(key)
            if field.get("type") in ("number", "integer") and isinstance(value, str):
                number = float(value)
                params[key] = int(number) if field["type"] == "integer" and number.is_integer() else number


def build_routes(root, catalog, previous, route_roots=None):
    from src.web.graph import import_manifest
    from src.web.models import Graph, RouteDefinition
    from src.web.routes import prepare_interface, check_interface
    old = {r["id"]: r for r in previous.get("routes", [])}
    routes, sources, errors, ids, names = [], {}, [], set(), set()
    for path, relative in route_sources(root, route_roots):
        try:
            settings = read_json(path.with_name("route.json"), {})
            if settings.get("enabled", True) is False:
                continue
            key = settings.get("key", relative if relative != "." else path.parent.name)
            identifier = settings.get("id", "route_" + sha256(("operonsi/builtin/" + key).encode()).hexdigest()[:12])
            if identifier in ids:
                raise ValueError(f"Duplicate route ID: {identifier}")
            ids.add(identifier)
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Route YAML must be an object")
            parameter_hash = None
            if 'parameters_file' in raw:
                from operonsi.parameter_values import read_values, restore_task
                values = read_values(path.parent, raw['parameters_file'])
                parameter_hash = sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
                raw = restore_task(raw, values)
            normalize_numbers(raw, catalog)
            paths = [settings.get("base_dir", "."), *[s.get("path", "") for s in raw.get("sources", {}).values()]]
            if any(Path(p).is_absolute() or PureWindowsPath(p).is_absolute() for p in paths):
                raise ValueError("Bundled route paths must be relative so templates remain portable")
            name = settings.get("name", raw.get("name", key))
            if name in names:
                raise ValueError(f"Duplicate route name: {name}")
            names.add(name)
            graph = import_manifest(yaml.safe_dump(raw, allow_unicode=True),
                                    settings.get("base_dir", f".studio/builtin-inputs/{key}"), catalog, root,
                                    resolve_inputs=False)
            graph.name = name
            levels, rows = {}, {}
            for node in graph.nodes:
                parents = [edge.source for edge in graph.edges if edge.target == node.id]
                level = max((levels[parent] + 1 for parent in parents), default=0)
                levels[node.id] = level
                row = rows.get(level, 0)
                rows[level] = row + 1
                node.position.x, node.position.y = 70 + 290 * level, 100 + 210 * row
            graph = prepare_interface(graph, catalog, root)
            check_interface(graph, catalog)
            body = graph.model_dump(mode="json")
            before = old.get(identifier)
            if before:
                # Additive graph defaults must not rewrite a library produced by
                # an older compatible application or bump every route version.
                try:
                    equivalent = Graph.model_validate(before["graph"]).model_dump(mode="json") == body
                except ValueError:
                    equivalent = False
                if equivalent:
                    body = deepcopy(before["graph"])
            version = (before["version"] + int(before["graph"] != body)) if before else 1
            record = {"id": identifier, "version": version, "name": name, "graph": body}
            RouteDefinition.model_validate(record)
            sources[identifier] = {"path": path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name,
                                   "sha256": sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()}
            if parameter_hash:
                sources[identifier]['parameters_sha256'] = parameter_hash
            if settings.get("source_commit"):
                sources[identifier]["commit"] = settings["source_commit"]
            routes.append(record)
        except Exception as exc:
            errors.append({"source": str(path), "error": str(exc)})
    return {"schema_version": 1, "sources": sources, "routes": sorted(routes, key=lambda r: r["id"])}, errors


def inventory(root=ROOT, source_ref=None, route_roots=None):
    """Static discovery works even if a newly added module cannot be imported."""
    root = source_root(root)
    known = read_json(root / PACKAGE_INDEX, {"packages": []})
    ids = {d["id"] for p in known["packages"] for d in p["descriptors"]}
    known_routes = {r["id"] for r in read_json(root / ROUTE_INDEX, {"routes": []})["routes"]}
    result = {"source_ref": source_ref, "extensions": [], "routes": [], "errors": []}
    route_keys = {}
    if source_ref:
        commit = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options", source_ref + "^{commit}"], cwd=root, text=True, encoding='utf-8', errors='replace').strip()
        paths = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", commit], cwd=root, text=True, encoding='utf-8', errors='replace').splitlines()
        result["source_ref"] = commit
        def local_path(path):
            return path.removeprefix('library/seed/')
        selected = [p for p in paths if (local_path(p).startswith(("src/task/step/steps/", "src/reader/readers/")) and p.endswith(".py") and not Path(p).name.startswith("_"))
                    or (local_path(p).startswith(("routes/", "tasks/")) and Path(p).name in {"task.yaml", "task.yml"})]
        sources = [(local_path(p), subprocess.check_output(["git", "show", f"{commit}:{p}"], cwd=root).decode("utf-8")) for p in selected]
    else:
        paths = [*sorted((root / "src/task/step/steps").glob("[!_]*.py")), *sorted((root / "src/reader/readers").glob("[!_]*.py"))]
        found_routes = route_sources(root, route_roots)
        paths += [p for p, _ in found_routes]
        route_keys = {str(p): relative if relative != "." else p.parent.name for p, relative in found_routes}
        sources = [(p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p), p.read_text(encoding="utf-8")) for p in paths]
    for path, text in sources:
        try:
            if path.endswith((".yaml", ".yml")):
                raw = yaml.safe_load(text)
                required = sorted({s["name"] for s in raw.get("steps", [])})
                settings = read_json((root / path).with_name("route.json"), {}) if not source_ref else {}
                default_key = Path(path).parent.name.removesuffix("_demo")
                if source_ref:
                    sidecar = Path(path).with_name("route.json").as_posix()
                    if sidecar in paths:
                        settings = json.loads(subprocess.check_output(["git", "show", f"{commit}:{sidecar}"], cwd=root).decode("utf-8"))
                    if path.startswith("routes/"):
                        default_key = Path(path).parent.relative_to("routes").as_posix()
                else:
                    default_key = route_keys.get(str((root / path).resolve()), default_key)
                key = settings.get("key", default_key)
                identifier = settings.get("id", "route_" + sha256(("operonsi/builtin/" + key).encode()).hexdigest()[:12])
                result["routes"].append({"source": path, "name": settings.get("name", raw.get("name", Path(path).parent.name)),
                                         "indexed": identifier in known_routes,
                                         "operators": required, "missing_operators": sorted(set(required) - ids)})
                continue
            for cls in [n for n in ast.parse(text).body if isinstance(n, ast.ClassDef)]:
                bases = {ast.unparse(base).split(".")[-1] for base in cls.bases}
                if not bases & {"Step", "Operator", "Reader"}:
                    continue
                attributes = {}
                for assignment in cls.body:
                    if isinstance(assignment, (ast.Assign, ast.AnnAssign)):
                        for target in assignment.targets if isinstance(assignment, ast.Assign) else [assignment.target]:
                            if isinstance(target, ast.Name):
                                try:
                                    attributes[target.id] = ast.literal_eval(assignment.value)
                                except (ValueError, TypeError):
                                    pass
                identifier = attributes.get('definition', {}).get('id', attributes.get("name", cls.name))
                result["extensions"].append({"id": identifier, "source": path, "kind": "reader" if "Reader" in bases else "operator",
                                             "indexed": identifier in ids, "local_source": (root / path).is_file(),
                                             "source_differs": source_ref is not None and (root / path).is_file()
                                             and (root / path).read_text(encoding="utf-8") != text.replace("\r\n", "\n")})
        except Exception as exc:
            result["errors"].append({"source": path, "error": str(exc)})
    return result


def stale_indexes(root=ROOT, route_roots=None):
    """Generated index paths that no longer match the sources."""
    return list(maintain("check", root=root, route_roots=route_roots)["changed"])



def maintain(action="check", *, root=ROOT, route_roots=None, output_dir=None, scope="all"):
    from operonsi_sdk.protocol import PROTOCOL_VERSION, catalog_entry
    root = source_root(root)
    destination = Path(output_dir).resolve() if output_dir else root
    fingerprint = None if route_roots is not None else source_fingerprint(root)
    if action == "check" and scope == "all" and fingerprint is not None:
        cached = read_json(destination / REGISTRY_STATE, None)
        if (isinstance(cached, dict) and cached.get("source") == fingerprint
                and (destination / PACKAGE_INDEX).is_file()
                and (destination / ROUTE_INDEX).is_file()):
            return {"action": "check", "operators": cached.get("operators", 0),
                    "readers": cached.get("readers", 0), "packages": cached.get("packages", 0),
                    "routes": cached.get("routes", 0), "changed": [], "errors": [],
                    "route_errors": 0, "warnings": [], "written": []}
    previous = read_json(root / PACKAGE_INDEX, {"protocol_version": PROTOCOL_VERSION, "packages": []})
    warnings = []
    descriptors, errors = scan_sources(root, warnings_out=warnings, require_plans=True)
    if not errors:
        try:
            stamp_environments(descriptors, root)
        except ValueError as exc:
            errors.append({"source": "operonsi/environment_assignments.json", "error": str(exc)})
    candidate = package_manifest(descriptors, previous, root)
    catalog = {"schema_version": 1, "protocol_version": PROTOCOL_VERSION, "contract_version": 1,
               "operators": [catalog_entry(d) for d, _, _ in descriptors if d["kind"] == "operator"],
               "readers": [catalog_entry(d) for d, _, _ in descriptors if d["kind"] == "reader"]}
    outputs = {}
    if scope != "routes":
        outputs[PACKAGE_INDEX] = candidate
    route_errors = []
    if scope != "packages":
        routes, route_errors = build_routes(root, catalog, read_json(root / ROUTE_INDEX, {}), route_roots)
        errors += route_errors
        outputs[ROUTE_INDEX] = routes
    changed = [path.as_posix() for path, data in outputs.items() if read_json(destination / path, None) != data]
    package_errors = [item for item in errors if item not in route_errors]
    report = {"action": action, "operators": len(catalog["operators"]), "readers": len(catalog["readers"]),
              "packages": len(candidate["packages"]), "routes": len(outputs.get(ROUTE_INDEX, {}).get("routes", [])),
              "changed": changed, "errors": errors, "route_errors": len(route_errors),
              "warnings": warnings, "written": []}
    if package_errors:
        return report
    if action == "build":
        from src.web.storage import FileLock, atomic_json
        def write_indexes():
            for path, data in outputs.items():
                if path.as_posix() in changed:
                    atomic_json(destination / path, data)
                    report["written"].append(str(destination / path))

        try:
            with FileLock(maintenance_lock_path(destination)):
                write_indexes()
        except OSError as exc:
            # Windows advisory locks are unavailable on some UNC/network paths.
            # Writing stays atomic per file, so only serialization is lost.
            report["warnings"].append({
                "source": maintenance_lock_path(destination).as_posix(),
                "warning": f"file locking is unavailable on this path; concurrent index builds are not serialized: {exc}",
            })
            write_indexes()
        if route_errors:
            # A route that failed to build is absent from the route index. The
            # fingerprint only proves the sources are unchanged; caching it
            # would hide the failure from later checks, so leave the state file
            # alone and let the next check rescan and report it again.
            report["warnings"].append({
                "source": REGISTRY_STATE.as_posix(),
                "warning": "route errors prevented caching the source fingerprint",
            })
            return report
        try:
            atomic_json(destination / REGISTRY_STATE, {
                "schema_version": 1,
                "source": fingerprint if fingerprint is not None else source_fingerprint(root),
                "operators": report["operators"], "readers": report["readers"],
                "packages": report["packages"], "routes": report["routes"],
            })
        except OSError as exc:
            report["warnings"].append({"source": REGISTRY_STATE.as_posix(),
                                       "warning": f"registry fingerprint could not be cached: {exc}"})
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["discover", "check", "build"])
    parser.add_argument("--source-ref", help="Static discovery against a locally fetched Git ref (discover only)")
    parser.add_argument("--route-root", action="append", help="Repeatable directory containing task.yaml/task.yml; defaults to routes/")
    parser.add_argument("--output-dir", type=Path, help="Write/check generated indexes under an alternate directory")
    parser.add_argument("--scope", choices=["all", "packages", "routes"], default="all")
    args = parser.parse_args(argv)
    if args.route_root:
        args.route_root = [str(Path(path).resolve()) for path in args.route_root]
    if args.source_ref and args.action != "discover":
        parser.error("--source-ref is for discovery only; adapt reviewed code locally before building")
    os.environ["OPERONSI_REGISTRY_MAINTENANCE"] = "1"
    try:
        result = inventory(source_ref=args.source_ref, route_roots=args.route_root) if args.action == "discover" else maintain(
            args.action, route_roots=args.route_root, output_dir=args.output_dir, scope=args.scope)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return int(bool(result["errors"]) or (args.action == "check" and bool(result["changed"])))
    except Exception as exc:
        print(json.dumps({"errors": [{"error": str(exc)}]}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
