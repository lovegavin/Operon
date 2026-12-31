"""Build the independent wheels and assets in docs/protocol/operator-library.md and asset-library.md."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operonsi.libraries import official
from operonsi.libraries.package import file_sha256, wheel_filename
from scripts import (
    build_agreement_library, build_alignment_library, build_annotation_library, build_association_library,
    build_binomial_library, build_bivariate_library, build_calibration_library, build_classification_library,
    build_diagnostics_library, build_forecast_library, build_glm_library, build_grayscale_library, build_influence_library,
    build_matrix_library,
    build_official_library, build_operator_runtime, build_partial_library, build_partition_library,
    build_posthoc_library, build_probability_library, build_similarity_library, build_spatial_library,
    build_statistics_library, build_twosample_library,
)
from scripts.verify_operator_assets import inventory

BUILDERS = (
    build_official_library, build_spatial_library, build_matrix_library, build_partition_library,
    build_statistics_library, build_classification_library, build_influence_library, build_twosample_library,
    build_association_library, build_diagnostics_library, build_agreement_library, build_calibration_library,
    build_grayscale_library, build_similarity_library, build_partial_library, build_probability_library,
    build_posthoc_library, build_binomial_library, build_alignment_library, build_annotation_library,
    build_glm_library, build_forecast_library, build_bivariate_library,
)


def builder_wheel(builder) -> str:
    name, version = builder.LIBRARY["name"], builder.LIBRARY["version"]
    filename = wheel_filename(name, version)
    if official.identity(filename) != (name, version):
        raise ValueError("Unexpected official library identity")
    return filename


def build(runtime: Path, out: Path) -> dict:
    if os.path.lexists(out):
        raise FileExistsError(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temporary:
        stage = Path(temporary) / "release"
        stage.mkdir()
        expected = {builder_wheel(builder): builder for builder in BUILDERS}
        if len(expected) != len(BUILDERS):
            raise ValueError("Conflicting library wheels")
        build_operator_runtime.publish(runtime, stage)
        for name, builder in expected.items():
            if builder.build(stage) != stage / name:
                raise ValueError("Unexpected library wheel path")
        files = sorted(stage.iterdir())
        if ({p.name for p in files} != expected.keys() | {build_operator_runtime.FILENAME}
                or any(p.is_symlink() or not p.is_file() for p in files)):
            raise ValueError("Missing or unexpected library files")
        reviewed = inventory(stage)
        if any(official.identity(row["wheel"]) != key[:2] for key, row in reviewed.items()):
            raise ValueError("Wheel name differs from library identity")
        manifest = {p.name: {"sha256": file_sha256(p), "bytes": p.stat().st_size} for p in files}
        sums = "".join(f"{v['sha256']}  {name}\n" for name, v in manifest.items())
        (stage / "SHA256SUMS.txt").write_bytes(sums.encode("utf-8"))
        stage.rename(out)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True, help="Verified operator runtime ZIP")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    print(json.dumps(build(args.runtime, args.out), sort_keys=True))
