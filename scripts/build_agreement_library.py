"""Build isolated agreement and matched categorical tests under docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-agreement", "version": "1.0.0"}
SOURCES = ROOT / "library/agreement"
METHODS = {
    "bhapkar_test": "Bhapkar test of marginal homogeneity",
    "cochran_q": "Cochran’s Q test of paired binary outcomes",
    "cohens_kappa": "Cohen’s kappa for two raters",
    "fleiss_kappa": "Fleiss’ or Randolph’s kappa for multiple raters",
    "stuart_maxwell_test": "Stuart–Maxwell test of marginal homogeneity",
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown agreement method")
    parts = [SOURCES / "_counts.py"]
    if name in ("bhapkar_test", "stuart_maxwell_test", "cochran_q"):
        stats = SOURCES.parent / "statistics"
        parts.extend((stats / "_tails.py", stats / "_chi.py"))
    if name in ("bhapkar_test", "stuart_maxwell_test"):
        parts.append(SOURCES / "_margins.py")
    parts.append(SOURCES / (name + ".py"))
    return "\n\n".join(path.read_text(encoding="utf-8") for path in parts).encode()


def declaration(name, scratch, dest):
    path = scratch / (name + ".py")
    with path.open("xb") as stream:
        stream.write(source(name))
    fields = stage_operator(path, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="agreement." + name, title=METHODS[name], entry=name + ".operator.run",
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
