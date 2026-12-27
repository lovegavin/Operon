"""Package each independent comparison per docs/protocol/operator-library.md."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from operon.libraries.package import build_library_wheel, canonical_json_bytes
from scripts.build_official_library import inspect_wheel, stage_files, stage_operator

LIBRARY = {"name": "operon-statistics", "version": "1.0.0"}
SOURCES = ROOT / "library/statistics"
TITLES = {"bh_adjust": "Benjamini-Hochberg adjusted p-values",
          "bonferroni": "Bonferroni adjusted p-values",
          "by_adjust": "Benjamini-Yekutieli adjusted p-values",
          "holm_adjust": "Holm adjusted p-values"}


def source(name):
    if name not in TITLES:
        raise ValueError("Unknown statistical method")
    # Each frozen entry contains the actual shared checks and only its own calculation.
    common = (SOURCES / "_family.py").read_text(encoding="utf-8")
    method = (SOURCES / (name + ".py")).read_text(encoding="utf-8")
    entry = f'def run(inputs, params):\n    return _family(inputs, params, "{name}", adjust)\n'
    return (common + "\n\n" + method + "\n\n" + entry).encode()


def declaration(name, scratch, dest):
    path = scratch / (name + ".py")
    with path.open("xb") as out:
        out.write(source(name))
    fields = stage_operator(path, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="statistics." + name, title=TITLES[name], entry=name + ".operator.run",
                inputs=fields["INPUTS"], outputs=fields["OUTPUTS"], parameters=fields["PARAMETERS"],
                environment=[], assets=[])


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
