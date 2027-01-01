"""Stage self-contained linearity tests per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-linearity", "version": "1.0.0"}
SOURCES = ROOT / "library" / "linearity"
METHODS = {"rainbow_test": "Rainbow test for simple linear regression"}
MEASUREMENTS = {
    "rainbow_test": "5f1a7767c1e2150aa0d919918a0663427583c7900109e24b0fedb74f7b61648d"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown linearity test")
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
    return dict(id="linearity." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(
        zh="对含截距的一元线性回归做 Rainbow 检验。按指定列稳定排序，比较全样本与选定区间的残差平方和。"
           "参考 F 分布要求独立、同方差的正态误差。请事先指定排序和区间。",
        en="Test a simple linear regression with an intercept. Compare full and subset residual sums of squares "
           "after stable sorting. The F reference assumes independent normal errors of equal variance. "
           "Choose the ordering and interval in advance.")
    behavior = dict(
        zh="输入数值矩阵可转置。所选列必须完整，区间至少三行，区间外至少一行。拒绝常量自变量和区间残差为零。"
           "按 lmtest::raintest 的七型分位数向上取整得到起点，行数向下取整。from 和 to 从一开始，两端均包含。"
           "日志记录排序和入选标签，统计表仅保留空缺失标记。极小的上尾概率可能下溢。",
        en="Accept either axis order. Require complete selected columns, three or more rows in the interval and "
           "at least one outside. Reject a constant regressor or exact subset fit. Use the ceiling of the type-7 "
           "quantile for the starting position and round the subset size down as in lmtest::raintest. The from "
           "and to positions are one-based and inclusive. Log ordered and selected labels. Only the null marker "
           "remains on the statistic table. Very small upper tails can underflow.")
    hints = {
        "sample_dim": dict(zh="观测轴，默认 sample。", en="Observation axis, default sample."),
        "variable_dim": dict(zh="变量轴，默认 variable。", en="Variable axis, default variable."),
        "response": dict(zh="因变量列名。", en="Response column label."),
        "regressor": dict(zh="自变量列名。", en="Regressor column label."),
        "order_by": dict(zh="排序列，默认自变量。并列时保留输入顺序。",
                         en="Ordering column, default regressor. Preserve input order for ties."),
        "fraction": dict(zh="入选比例，介于零与一之间，默认 0.5。",
                         en="Subset fraction strictly between zero and one, default 0.5."),
        "center": dict(zh="区间中心，默认 0.5。两侧各半个入选比例，端点均须在零至一之间。",
                       en="Interval midpoint, default 0.5. Keep both endpoints within the unit interval."),
    }
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "linearity"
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
                raise ValueError(f"Unrecognized linearity measurements for {name}")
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
