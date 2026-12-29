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

from scripts import (
    build_agreement_library, build_alignment_library, build_annotation_library, build_association_library,
    build_binomial_library, build_calibration_library, build_classification_library,
    build_diagnostics_library, build_forecast_library, build_glm_library, build_grayscale_library, build_influence_library,
    build_matrix_library,
    build_official_library, build_operator_runtime, build_partial_library, build_partition_library,
    build_posthoc_library, build_probability_library, build_similarity_library, build_spatial_library,
    build_statistics_library, build_twosample_library,
)
from scripts.build_portable import digest, publish_table_files
from scripts.build_windows_setup import build_table_wheel
from scripts.verify_operator_assets import inventory

BUILDERS = (
    build_official_library, build_spatial_library, build_matrix_library, build_partition_library,
    build_statistics_library, build_classification_library, build_influence_library, build_twosample_library,
    build_association_library, build_diagnostics_library, build_agreement_library, build_calibration_library,
    build_grayscale_library, build_similarity_library, build_partial_library, build_probability_library,
    build_posthoc_library, build_binomial_library, build_alignment_library, build_annotation_library,
    build_glm_library, build_forecast_library,
)


def build(runtime: Path, out: Path) -> dict:
    if os.path.lexists(out):
        raise FileExistsError(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temporary:
        scratch = Path(temporary)
        stage = scratch / "release"
        stage.mkdir()
        build_operator_runtime.publish(runtime, stage)
        publish_table_files(stage, build_table_wheel(scratch))
        for builder in BUILDERS:
            wheel = builder.build(stage)
            build_official_library.inspect_wheel(wheel, index=None)
        if len(list(stage.glob("*.whl"))) != len(BUILDERS) + 1:
            raise ValueError("Missing or conflicting library wheels")
        inventory(stage)
        files = {p.name: {"sha256": digest(p), "bytes": p.stat().st_size} for p in sorted(stage.iterdir())}
        sums = "".join(f"{v['sha256']}  {name}\n" for name, v in files.items())
        (stage / "SHA256SUMS.txt").write_bytes(sums.encode("utf-8"))
        stage.rename(out)
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True, help="Verified operator runtime ZIP")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    print(json.dumps(build(args.runtime, args.out), sort_keys=True))
