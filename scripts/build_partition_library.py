"""Build self-contained partition comparisons per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-partition", "version": "1.1.1"}
SOURCES = ROOT / "library/partition"
PAIRS = {
    "pair_confusion_matrix": "Ordered pair confusion matrix",
    "adjusted_rand_index": "Adjusted Rand index",
    "rand_index": "Rand index",
    "fowlkes_mallows": "Fowlkes-Mallows index",
}
INFORMATION = {
    "mutual_info_score": "Mutual information between partitions",
    "normalized_mutual_info": "Arithmetic normalized mutual information",
    "homogeneity_completeness_v_measure": "Homogeneity, completeness and V-measure",
    "variation_of_information": "Variation of information",
}
TITLES = {**PAIRS, **INFORMATION}


def source(name):
    if name not in TITLES:
        raise ValueError("Unknown partition comparison")
    helper = "_pairs" if name in PAIRS else "_information"
    return "\n\n".join((SOURCES / (stem + ".py")).read_text(encoding="utf-8")
                       for stem in ("_inputs", helper, name)).encode()


def declaration(name, scratch, dest):
    path = scratch / (name + ".py")
    with path.open("xb") as out:
        out.write(source(name))
    fields = stage_operator(path, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="partition." + name, title=TITLES[name], entry=name + ".operator.run",
                inputs=fields["INPUTS"], outputs=fields["OUTPUTS"], parameters=fields["PARAMETERS"],
                **runtime_declaration())


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        scratch = Path(tmp)
        dest = scratch / "library"
        dest.mkdir()
        operators = []
        for name in sorted(TITLES):
            item = declaration(name, scratch, dest)
            stage_files(SOURCES / (name + ".py"), dest, item, LIBRARY)
            operators.append(item)
        (dest / "library.json").write_bytes(canonical_json_bytes(dict(library=LIBRARY, operators=operators)))
        return Path(build_library_wheel(dest, out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(inspect_wheel(build(parser.parse_args().out), index=None), sort_keys=True))
