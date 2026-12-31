"""Build self-contained binary score comparisons per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-classification", "version": "1.0.2"}
SOURCES = ROOT / "library/classification"
CURVES = {
    "roc_curve": "Receiver operating characteristic curve",
    "precision_recall_curve": "Precision-recall curve and average precision",
    "youden_index": "Youden index and threshold",
    "classification_metrics": "Binary classification metrics",
}
AUC = {"delong_auc": "DeLong AUC and confidence interval",
       "roc_comparison": "Paired DeLong comparison of two ROC areas"}
TITLES = {**CURVES, **AUC, "decision_curve": "Decision curve for binary probabilities"}


def source(name):
    if name not in TITLES:
        raise ValueError("Unknown binary score comparison")
    parts = [SOURCES / "_inputs.py"]
    if name in CURVES:
        parts.append(SOURCES / "_thresholds.py")
    if name in AUC:
        # Freeze the shared decimal tail calculation in each standalone entry.
        parts.extend(ROOT / "library/statistics" / f for f in ("_tails.py", "_chi.py"))
        parts.append(SOURCES / "_delong.py")
    parts.append(SOURCES / (name + ".py"))
    return "\n\n".join(path.read_text(encoding="utf-8") for path in parts).encode()


def declaration(name, scratch, dest):
    path = scratch / (name + ".py")
    with path.open("xb") as out:
        out.write(source(name))
    fields = stage_operator(path, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="classification." + name, title=TITLES[name], entry=name + ".operator.run",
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
