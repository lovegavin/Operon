"""Build a separate spatial statistics wheel per docs/protocol/operator-library.md."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from scripts.build_operator_runtime import runtime_declaration
from operonsi.libraries.package import build_library_wheel, canonical_json_bytes
from scripts.build_official_library import inspect_wheel, stage_files, stage_operator


LIBRARY = {"name": "operonsi-spatial", "version": "1.4.1"}
SOURCES = ROOT / "library/spatial"
TITLES = {"normalize": "Log-normalize by sample totals", "neighbors": "Hexagonal neighbors",
          "smooth": "Smooth neighboring observations", "partition": "Seeded k-means partition",
          "read_reference": "Read spatial reference labels",
          "agreement": "Compare partitions by spot ID"}


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    operators = []
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp)
        for name in sorted(TITLES):
            source = SOURCES / (name + ".py")
            fields = stage_operator(source, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
            operators.append(dict(id="spatial." + name, title=TITLES[name], entry=name + ".operator.run",
                                  inputs=fields["INPUTS"], outputs=fields["OUTPUTS"],
                                  parameters=fields["PARAMETERS"], **runtime_declaration()))
            stage_files(source, dest, operators[-1], LIBRARY)
        (dest / "library.json").write_bytes(canonical_json_bytes(dict(library=LIBRARY, operators=operators)))
        return Path(build_library_wheel(dest, out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(inspect_wheel(build(parser.parse_args().out), index=None), sort_keys=True))
