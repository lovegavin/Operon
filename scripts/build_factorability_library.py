"""Stage self-contained factorability diagnostics per docs/protocol/operator-library.md."""

import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from operonsi import _form_info
from operonsi.capsules import documentation, validation
from operonsi.capsules.sources import check_imports
from operonsi.graphs.bindings import validate_declaration
from operonsi.libraries.manifest import operator_declaration
from operonsi.libraries.package import build_library_wheel
from scripts.build_operator_runtime import runtime_declaration


LIBRARY = {"name": "operonsi-factorability", "version": "1.0.0"}
SOURCES = ROOT / "library" / "factorability"
METHODS = {
    "kmo_test": "Kaiser-Meyer-Olkin sampling adequacy",
    "bartlett_sphericity": "Bartlett test of sphericity",
}
MEASUREMENTS = {
    "kmo_test": "ee1fb0011c285e6833c932bf7277125e12a7aca0d0ff29677e01cfd00d91cd41",
    "bartlett_sphericity": "9316c2128d368891c926b838a337d7db04ac5d4805cba9c14cc28c11721f6cd6"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown factorability diagnostic")
    stats = SOURCES.parent / "statistics"
    paths = [SOURCES / "diagnostics.py", stats / "_tails.py", stats / "_chi.py"]
    body = "\n\n\n".join(p.read_text(encoding="utf-8").rstrip() for p in paths)
    body += f'\n\n\ndef run(inputs, params):\n    return _diagnose(inputs, params, "{name}")\n'
    check_imports(ast.parse(body), assets=())
    return body.encode("utf-8")


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="factorability." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    if name == "kmo_test":
        purpose = dict(zh="计算总体和每个变量的 KMO 取样适切性。若某变量的分母为零则拒绝计算。",
                       en="Compute overall and per-variable KMO measures. Reject undefined ratios.")
    else:
        purpose = dict(zh="检验总体相关矩阵是否为单位阵。卡方近似需独立的多元正态观测，极小尾概率可能下溢为零。",
                       en="Test an identity population correlation matrix. The chi-square approximation assumes "
                          "independent multivariate normal observations. Very small upper tails can underflow to zero.")
    behavior = dict(
        zh="两轴可转置。按完整行计算 Pearson 相关，至少两个连续数值变量，完整行数须大于变量数。"
           "拒绝数值类别编码、常数列及奇异矩阵。输出统计表仅保留缺失标记，移除原始属性与轴注释。日志列出变量和保留对象。",
        en="Use complete rows of numeric continuous measurements in either orientation. Pearson correlation requires "
           "at least two variables here and more complete rows than variables. Reject coded categories, constant "
           "columns and singular matrices. Only the null marker survives in the aggregate Form. All other input "
           "properties and axis annotations are omitted. The log identifies variables and retained samples.")
    hints = {
        "sample_dim": dict(zh="观测维度，默认 sample。", en="Observation axis, default sample."),
        "feature_dim": dict(zh="变量维度，默认 feature。", en="Variable axis, default feature."),
    }
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "factorability"
        stage.mkdir()
        for filename in ("LICENSE", "NOTICE"):
            (stage / filename).write_bytes((ROOT / filename).read_bytes())
        items = []
        for name in METHODS:
            dest = stage / name
            dest.mkdir(parents=True)
            item = declaration(name)
            meta = metadata(name)
            code = source(name).decode("utf-8")
            key = LIBRARY["name"], LIBRARY["version"], item["id"]
            evidence = (SOURCES / name / "validation.json").read_bytes()
            if sha256(evidence).hexdigest() != MEASUREMENTS[name]:
                raise ValueError(f"Unrecognized factorability measurements for {name}")
            if any(case["conclusion"] != "pass" for case in json.loads(evidence)["cases"]):
                raise ValueError(f"Unresolved reference difference for {name}")
            files = {"operator.json": validation.canonical(meta), "operator.py": code.encode(),
                     "operator.md": description(name, meta).encode(), "validation.json": evidence}
            validation.check_files(key, (meta, code), files)
            for filename, body in files.items():
                (dest / filename).write_bytes(body)
            items.append(item)
        (stage / "library.json").write_bytes(validation.canonical(dict(library=LIBRARY, operators=items)))
        return Path(build_library_wheel(stage, out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    print(build(parser.parse_args().out))
