"""Build the independent matrix library per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-matrix", "version": "1.3.2"}
SOURCES = ROOT / "library/matrix"
TITLES = {"read_mtx": "Read Matrix Market integers, feature IDs and barcodes",
          "to_mtx": "Write Matrix Market integers, feature IDs and barcodes",
          "cpm": "Counts per million using full sample totals",
          "select": "Select and reorder a matrix by IDs",
          "score_difference": "Compare standardized scores by sample ID and feature"}


def declaration(source, dest):
    name = source.stem
    fields = stage_operator(source, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="matrix." + name, title=TITLES[name], entry=name + ".operator.run",
                inputs=fields["INPUTS"], outputs=fields["OUTPUTS"], parameters=fields["PARAMETERS"],
                **runtime_declaration())


def build(out, *, version=LIBRARY["version"]):
    if version != LIBRARY["version"]:
        raise ValueError("Use the preserved original wheel for an earlier matrix release")
    library = dict(LIBRARY, version=version)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    operators = []
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp)
        for name in sorted(TITLES):
            source = SOURCES / (name + ".py")
            operators.append(declaration(source, dest))
            stage_files(source, dest, operators[-1], library)
        (dest / "library.json").write_bytes(canonical_json_bytes(dict(library=library, operators=operators)))
        return Path(build_library_wheel(dest, out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(inspect_wheel(build(parser.parse_args().out), index=None), sort_keys=True))
