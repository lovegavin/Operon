"""Package two-sample tests under docs/protocol/operator-library.md."""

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
from scripts.build_statistics_library import SOURCES as STATISTICS


LIBRARY = {"name": "operonsi-twosample", "version": "1.0.1"}
SOURCES = ROOT / "library/twosample"
METHODS = {
    "ansari_bradley": ("Ansari-Bradley test of scale", ("_ranks", "_chi", "_normal_tail")),
    "mood_median_test": ("Mood's median test", ("_chi",)),
    "mood_scale": ("Mood's test of scale", ("_chi", "_normal_tail")),
    "yuen_test": ("Yuen's trimmed two-sample t-test", ("_beta", "_t")),
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown two-sample test")
    # Freeze the actual shared implementation into each independent operator.
    parts = [STATISTICS / (stem + ".py") for stem in ("_observations", "_tails", *METHODS[name][1])]
    parts.append(SOURCES / (name + ".py"))
    return "\n\n".join(p.read_text(encoding="utf-8") for p in parts).encode()


def declaration(name, scratch, dest):
    path = scratch / (name + ".py")
    with path.open("xb") as stream:
        stream.write(source(name))
    fields = stage_operator(path, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="twosample." + name, title=METHODS[name][0], entry=name + ".operator.run",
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
