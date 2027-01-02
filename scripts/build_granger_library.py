"""Stage self-contained ordered lag tests per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-granger", "version": "1.0.0"}
SOURCES = ROOT / "library" / "granger"
METHODS = {"granger_causality": "Granger predictability by lag"}
MEASUREMENTS = {
    "granger_causality": "73c8af164259d8863401c99c36f3e60100a9e55f3fc96cde33429b872658e403"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown Granger test")
    stats = SOURCES.parent / "statistics"
    paths = [SOURCES / "granger.py", stats / "_tails.py"]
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
    return dict(id="granger." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(zh="检验一个时间序列的滞后项能否改善对另一序列的线性预测。",
                   en="Test whether lags of one series improve linear prediction of another.")
    behavior = dict(
        zh="表格按时间轴位置排列，不按标签排序。选定两列须为完整、未编码、等间隔的数值序列。"
           "拒绝缺失观测以保留滞后间隔。提供数值时间注释时，核对严格递增且步长精确相同。"
           "未提供时由调用者保证时间间隔。接受未声明的表示或 raw、table、counts，拒绝显式变换。"
           "每个阶数都用相同的有效行比较含截距的嵌套回归。基础模型含响应自身的滞后项，扩展模型加入预测序列的滞后项。"
           "要求样本数大于最大阶数的三倍加一、设计满秩且扩展模型残差平方和为正。"
           "逐阶输出 F、右尾概率、分母及分子自由度。原轴、属性、编码与注释不进入统计表。"
           "日志包含方向、顺序标识、行数、时间注释名和概率下溢阶数。表格导出不含日志。"
           "未校正多阶检验，未检验平稳性、误差假设或因果机制。",
        en="Use axis positions in time order without sorting labels. Require two complete unencoded series "
           "at equal intervals. Reject missing selected observations. If the time annotation is provided, check "
           "strict increase with exactly equal steps. Otherwise the caller must ensure regular spacing. Allow "
           "unspecified representation, raw, table or counts and reject explicit transforms. At each order compare "
           "nested regressions with intercepts on identical rows, adding predictor lags to response lags. Require "
           "more than three times the maximum order plus one observation, full rank and positive unrestricted "
           "residual sum of squares. Return F, upper tail, denominator and numerator degrees of freedom per lag. "
           "Remove old axes, properties, encoders and annotations. Log direction, ordered IDs, row counts, time "
           "field and underflow orders. Table export omits logs. No multiplicity adjustment, stationarity check, "
           "error diagnostics or causal interpretation.")
    hints = {
        "time_dim": dict(zh="时间轴，默认 sample。", en="Time axis, default sample."),
        "feature_dim": dict(zh="变量轴，默认 feature。", en="Variable axis, default feature."),
        "cause_label": dict(zh="预测序列名。", en="Predictor series label."),
        "effect_label": dict(zh="响应序列名。", en="Response series label."),
        "max_lag": dict(zh="从一阶到此阶逐一检验，默认二阶。", en="Test orders one through this value, default two."),
        "time_annotation": dict(zh="可选的等间隔数值时间轴注释。", en="Optional numeric time coordinates on the time axis."),
    }
    properties = {"representation", "transform", "encoders", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "granger"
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
                raise ValueError(f"Unrecognized granger measurements for {name}")
            records = json.loads(evidence)["cases"]
            if len(records) != 202 or any(case["conclusion"] != "pass" for case in records):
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
