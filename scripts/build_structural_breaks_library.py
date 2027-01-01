"""Stage self-contained structural break tests per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-structural-breaks", "version": "1.0.0"}
SOURCES = ROOT / "library" / "structural_breaks"
METHODS = {"chow_test": "Chow test for a known break in regression coefficients"}
MEASUREMENTS = {
    "chow_test": "f233bdc5b46949121af5c68e54879f994319e41f776b7237f24617d745130aa2"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown structural break test")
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
    return dict(id="structural_breaks." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(
        zh="按预先指定的断点检验两段线性回归的截距和所有斜率是否相同。F 分布参照要求误差独立、正态且方差相同。"
           "不可用此检验的 p 值评估从同一数据搜索得到的断点。",
        en="Test equality of the intercept and slopes across a prespecified break. The F reference assumes "
           "independent normal errors of equal variance. A break chosen by searching the same data requires "
           "different inference.")
    behavior = dict(
        zh="输入为任一轴序的数值矩阵。只按指定列排除含空值的记录，保留其余记录的原始顺序。断点是首段行数，"
           "按有效行数乘比例取最近整数，正好居中时取偶数。两段均须满秩且各自有残差自由度，合计残差平方和须为正。"
           "日志记录两段和排除的样本标签。统计表只保留空缺失标记。极小的上尾概率可能下溢。",
        en="Accept a numeric matrix in either axis order. Drop rows with nulls in selected columns only. "
           "Keep input order. Multiply the complete row count by the fraction and round to the nearest "
           "integer, ties to even, for the first segment size. Require full rank and residual degrees of "
           "freedom in each segment and positive combined residual sum of squares. Log both segments and "
           "omitted IDs. Only the null marker remains on the statistic table. Tiny upper tails may underflow.")
    hints = {
        "sample_dim": dict(zh="观测轴，默认 sample。", en="Observation axis, default sample."),
        "feature_dim": dict(zh="变量轴，默认 feature。", en="Variable axis, default feature."),
        "response_label": dict(zh="因变量列名。", en="Response column label."),
        "predictors": dict(zh='自变量列名的 JSON 数组文本，例如 ["x1","x2"]，自动添加截距。',
                           en='JSON array text of predictor labels, e.g. ["x1","x2"]. Intercept included.'),
        "break_fraction": dict(zh="首段比例，0.1 至 0.9，默认 0.5。",
                               en="First segment fraction from 0.1 through 0.9, default 0.5."),
    }
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "structural_breaks"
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
                raise ValueError(f"Unrecognized structural break measurements for {name}")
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
