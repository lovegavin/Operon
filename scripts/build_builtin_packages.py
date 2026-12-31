"""Refresh the builtin index, or build an independently installable builtin wheel.

python scripts/build_builtin_packages.py --refresh
python scripts/build_builtin_packages.py --package operonsi-core --output .tmp/packages
"""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def build_examples():
    """Expand the seed example routes before the library is packaged."""
    from operonsi.examples.build import build_examples as generate

    report = generate()
    if report["failures"]:
        raise ValueError(json.dumps(report["failures"], ensure_ascii=False))
    return report


def refresh():
    from operonsi.registry import maintain
    previous = os.environ.get("OPERONSI_REGISTRY_MAINTENANCE")
    os.environ["OPERONSI_REGISTRY_MAINTENANCE"] = "1"
    try:
        report = maintain("build", scope="packages")
    finally:
        if previous is None:
            os.environ.pop("OPERONSI_REGISTRY_MAINTENANCE", None)
        else:
            os.environ["OPERONSI_REGISTRY_MAINTENANCE"] = previous
    if report["errors"]:
        from operonsi.assets.errors import AssetError
        plan_errors = [item for item in report["errors"] if item.get("code") == "asset_plan_incomplete"]
        if plan_errors:
            raise AssetError("asset_plan_incomplete",
                             json.dumps(plan_errors, ensure_ascii=False))
        raise ValueError(json.dumps(report["errors"], ensure_ascii=False))
    from operonsi.packages import bundled_manifest, bundled_state
    from operonsi.assets.plan import verify_operator_plans, write_library_plan

    build_examples()

    library_root = ROOT / "library" / "seed"
    verify_operator_plans(library_root)
    union = write_library_plan(library_root)
    print(json.dumps({"library_plan": union["plan_id"], "entries": len(union["plan"]["entries"])},
                     ensure_ascii=False))
    return bundled_manifest()


def build_package(name, output):
    from operonsi.packages import bundled_manifest
    from operonsi.source_library import provider_wheel
    package = next((p for p in bundled_manifest()['packages'] if p['name'] == name), None)
    if package is None:
        raise ValueError(f'Unknown bundled package: {name}')
    return {'wheels': [str(provider_wheel(package, ROOT, Path(output).resolve()))]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--package")
    parser.add_argument("--library-version", help="Build a separate complete .operon-library.zip")
    parser.add_argument("--output", type=Path, default=Path("build/packages"))
    args = parser.parse_args()
    if args.refresh:
        refresh()
        print("Builtin package index refreshed")
    if args.package:
        print(json.dumps(build_package(args.package, args.output), indent=2))
    if args.library_version:
        from operonsi.assets.plan import verify_operator_plans, write_library_plan
        from operonsi.library_bundle import build_bundle

        library_root = ROOT / "library" / "seed"
        build_examples()
        verify_operator_plans(library_root)
        write_library_plan(library_root)
        print(json.dumps(build_bundle(ROOT, args.output, args.library_version), indent=2))
