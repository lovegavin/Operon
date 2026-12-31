"""Build independently runnable OLS diagnostics under docs/protocol/operator-library.md."""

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

LIBRARY = {"name": "operonsi-influence", "version": "1.0.1"}
SOURCES = ROOT / "library/influence"
TITLES = {
    "cooks_distance": "Cook's distance",
    "covratio": "Deletion covariance ratio",
    "dfbetas": "Standardized change in regression coefficients",
    "dffits": "Standardized change in fitted values",
    "leverage": "Leverage of each observation",
    "press": "Leave-one-out prediction error",
    "standardized_residuals": "Internally studentized residuals",
    "studentized_residuals": "Externally studentized residuals",
}


def source(name):
    if name not in TITLES:
        raise ValueError("Unknown OLS diagnostic")
    return "\n\n".join((SOURCES / (part + ".py")).read_text(encoding="utf-8")
                       for part in ("_inputs", "_table", "_run", "_qr", "_fit", name)).encode()


def declaration(name, scratch, dest):
    path = scratch / (name + ".py")
    with path.open("xb") as stream:
        stream.write(source(name))
    fields = stage_operator(path, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="influence." + name, title=TITLES[name], entry=name + ".operator.run",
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
