"""Build independent probability operators under docs/protocol/operator-library.md."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from operonsi.libraries.package import build_library_wheel, canonical_json_bytes
from scripts.build_official_library import inspect_wheel, stage_files, stage_operator
from scripts.build_operator_runtime import runtime_declaration


LIBRARY = {"name": "operonsi-probability", "version": "1.0.0"}
SOURCES = ROOT / "library/probability"
METHODS = {
    "correction": "Multiple testing on a results table",
    "storey_qvalue": "Storey q-values with a fixed lambda",
    "fisher_combined": "Fisher's combined probability test",
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown probability method")
    parts = ["_table"]
    if name != "fisher_combined":
        parts.append("_adjustment")
    return "\n\n".join((SOURCES / (p + ".py")).read_text(encoding="utf-8") for p in [*parts, name]).encode()


def declaration(name, dest):
    with tempfile.TemporaryDirectory() as scratch:
        entry = Path(scratch) / (name + ".py")
        entry.write_bytes(source(name))
        fields = stage_operator(entry, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="probability." + name, title=METHODS[name], entry=name + ".operator.run",
                inputs=fields["INPUTS"], outputs=fields["OUTPUTS"], parameters=fields["PARAMETERS"],
                **runtime_declaration())


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        dest = Path(temp) / "library"
        dest.mkdir()
        operators = []
        for name in sorted(METHODS):
            item = declaration(name, dest)
            stage_files(SOURCES / (name + ".py"), dest, item, LIBRARY)
            operators.append(item)
        (dest / "library.json").write_bytes(canonical_json_bytes(dict(library=LIBRARY, operators=operators)))
        return Path(build_library_wheel(dest, out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(inspect_wheel(build(parser.parse_args().out), index=None), sort_keys=True))
