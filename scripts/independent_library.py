"""Publication receipts for docs/protocol/operator-library.md. No runtime authority."""

from hashlib import sha256
import json

from operonsi.capsules import validation
from operonsi.libraries.package import file_sha256, wheel_filename
from scripts import build_ratings_library as ratings

RATINGS = wheel_filename("operonsi-ratings", "1.0.0")
# Hashes of the separate Windows and Linux replays of the formal wheel.
RECEIPTS = {
    RATINGS: dict(
        commit="ebc589be04a5cb7e515c175f33328118d726fc02",
        measurement_commit="6160a85c8e36c07ded0de691e0af99708f924081",
        branch="library/ratings-official",
        wheel_sha256="3520785c103be0e1bb11de518e03c592894811b3b2ee4f6cc3fa92ba8b878b82",
        runs=dict(linux="4e173b0b95e9d23a780c0f977db47a58c77efdd99814febb9e47a4b350df02b3",
                  win32="9e414dc894bc4deba664f568b01fb9ffcc7ba42c679407d27a389691653df042"),
        verification=dict(
            physical_machines=1, systems=["Windows x86_64", "WSL Ubuntu 24.04 x86_64"],
            independent_reference="irrCAC 1.4 on R 4.3.3 (Linux) and exact pair enumeration",
            studio="1.1.1", installation=True, capsule_build=True, capsule_execution=False,
            reason="invalid_plan / unapproved operator", complete_SEED_equivalence=False,
            primary_per_method=66, additional_author_examples_per_method=3,
            old_only_per_method=12, new_only_per_method=1,
        ),
    ),
}


def check_package(wheel):
    """Compare the entire archive to the byte-identical, independently replayed builds."""
    from scripts.verify_operator_assets import operators

    receipt = RECEIPTS[wheel.name]
    if file_sha256(wheel) != receipt["wheel_sha256"]:
        raise ValueError("Wheel differs from the independently measured release")
    reviewed = set()
    for meta, files in operators(wheel):
        method = meta["operator_id"].split(".")[-1]
        key = meta["library_id"], meta["library_version"], meta["operator_id"]
        if (method not in ratings.METHODS or method in reviewed or meta != ratings.metadata(method)
                or set(files) != {"operator.py", *validation.REQUIRED}
                or files["operator.py"] != ratings.source(method)
                or sha256(files["validation.json"]).hexdigest() != ratings.MEASUREMENTS[method]):
            raise ValueError("Unreviewed independent operator material")
        validation.check_files(key, (meta, files["operator.py"].decode()), files)
        cases = json.loads(files["validation.json"])["cases"]
        if len(cases) != receipt["verification"]["primary_per_method"] or any(
                case["conclusion"] != "pass" for case in cases):
            raise ValueError("Missing or failed independent science checks")
        reviewed.add(method)
    if reviewed != set(ratings.METHODS):
        raise ValueError("Incomplete independent package")
    return receipt


def check_batch(report, name):
    receipt = RECEIPTS[name]
    if (report.get("independent_library") != receipt or report.get("runs") != receipt["runs"]
            or set(report["regrouped"]) != {name}):
        raise ValueError("Missing or changed independent release receipts")
    rows = report["regrouped"][name]
    expected = receipt["verification"]["primary_per_method"]
    identities = {(ratings.LIBRARY["name"], ratings.LIBRARY["version"], "ratings." + k) for k in ratings.METHODS}
    if len(rows) != len(identities) or {tuple(r.get("candidate", [])) for r in rows} != identities:
        raise ValueError("Missing or repeated measured operator")
    for row in rows:
        if (row.get("fresh_execution") is not True or
                row.get("systems") != {k: dict(calls=expected, comparisons=expected) for k in receipt["runs"]}):
            raise ValueError("Incomplete independent comparison counts")
