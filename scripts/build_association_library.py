"""Build isolated contingency-table operators under docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-association", "version": "1.0.1"}
SOURCES = ROOT / "library/association"
METHODS = {
    "cramer_v": ("Cramér’s V", "_nominal"),
    "kendall_tau_b": ("Kendall’s tau-b", "_ordinal"),
    "pearson_contingency": ("Pearson contingency coefficient", "_nominal"),
    "somers_d": ("Somers’ D", "_ordinal"),
    "tschuprow_t": ("Tschuprow’s T", "_nominal"),
}


def source(name):
    parts = ("_table", METHODS[name][1], name)
    return "\n\n".join((SOURCES / (stem + ".py")).read_text(encoding="utf-8") for stem in parts).encode()


def declaration(name, scratch, dest):
    path = scratch / (name + ".py")
    with path.open("xb") as stream:
        stream.write(source(name))
    fields = stage_operator(path, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="association." + name, title=METHODS[name][0], entry=name + ".operator.run",
                inputs=fields["INPUTS"], outputs=fields["OUTPUTS"], parameters=fields["PARAMETERS"],
                **runtime_declaration())


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        scratch = Path(temp)
        dest = scratch / "library"
        dest.mkdir()
        operators = []
        for name in sorted(METHODS):
            item = declaration(name, scratch, dest)
            stage_files(SOURCES / (name + ".py"), dest, item, LIBRARY)
            operators.append(item)
        (dest / "library.json").write_bytes(canonical_json_bytes(dict(library=LIBRARY, operators=operators)))
        return Path(build_library_wheel(dest, out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(inspect_wheel(build(parser.parse_args().out), index=None), sort_keys=True))
