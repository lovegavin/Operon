"""Stage self-contained variance stability tests per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-variance-stability", "version": "1.0.0"}
SOURCES = ROOT / "library" / "variance_stability"
METHODS = {"goldfeld_quandt": "Goldfeld-Quandt test for changes in residual variance"}
MEASUREMENTS = {
    "goldfeld_quandt": "6236a0db2d8ac1fd153de9f88c3ee7a941125ec3bd646c9b356f924e2ffde7c5"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown variance stability test")
    stats = SOURCES.parent / "statistics"
    paths = [SOURCES / (name + ".py"), stats / "_tails.py", stats / "_beta.py"]
    body = "\n\n\n".join(p.read_text(encoding="utf-8").rstrip() for p in paths)
    body += "\n"
    check_imports(ast.parse(body), assets=())
    return body.encode("utf-8")


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="variance_stability." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(
        zh="比较按指定列排序后的两段一元线性回归残差方差。两段均含截距，统计量为后段均方除以前段均方。"
           "零假设下误差须独立、正态且方差相同。应事先指定排序、忽略比例和备择方向。",
        en="Compare residual variances of two simple linear regressions with intercepts. Divide the second "
           "mean square by the first. Assume independent normal errors of equal variance under the null. "
           "Prespecify the ordering, omitted fraction and alternative.")
    behavior = dict(
        zh="输入数值矩阵可转置。去掉所选列含空值的行，再稳定排序。按 R lmtest 的舍入规则分段。每段至少三行，"
           "自变量在各段内须有变化。首段残差方差必须为正。后段完全拟合时统计量为零。日志列出缺失、"
           "中间和两段标签。统计表只保留空缺失标记。两段行数不相等时，单侧概率可能与 statsmodels 0.15.0 不同。极小概率可能下溢。",
        en="Accept either axis order. Remove rows with null selected cells, then sort stably and split as in "
           "R lmtest. Each segment needs at least three rows and a varying regressor. Require positive first "
           "variance. An exact fit in the second segment gives a zero statistic. Log omitted, middle and "
           "segment IDs. Only the null marker remains on the statistic table. One-sided tails can differ from statsmodels 0.15.0 when segment sizes differ. Tiny tails may underflow.")
    hints = {
        "sample_dim": dict(zh="观测轴，默认 sample。", en="Observation axis, default sample."),
        "variable_dim": dict(zh="变量轴，默认 variable。", en="Variable axis, default variable."),
        "response": dict(zh="因变量列名。", en="Response column label."),
        "regressor": dict(zh="自变量列名。", en="Regressor column label."),
        "order_by": dict(zh="排序列，默认自变量。并列时保留输入顺序。",
                         en="Ordering column, default regressor. Preserve input order for ties."),
        "fraction": dict(zh="中间忽略比例，范围 [0, 0.5)，默认 0。",
                         en="Central omission fraction in [0, 0.5), default zero."),
        "alternative": dict(zh="后段方差增大 greater（默认）、减小 less 或双侧 two-sided。",
                            en="Second variance greater (default), less or two-sided."),
    }
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "variance_stability"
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
            evidence = (Path(measurements) / name / "validation.json").read_bytes()
            if sha256(evidence).hexdigest() != MEASUREMENTS[name]:
                raise ValueError(f"Unrecognized variance stability measurements for {name}")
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
