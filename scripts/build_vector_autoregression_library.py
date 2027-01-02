"""Stage self-contained vector autoregression per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-vector-autoregression", "version": "1.0.0"}
SOURCES = ROOT / "library" / "vector_autoregression"
METHODS = {"var_model": "Vector autoregression"}
MEASUREMENTS = {
    "var_model": "94cbe06c531278442d1d5d1d059bffd783643df3982af026aa4f0de796066ef0"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown vector autoregression")
    body = (SOURCES / "var_model.py").read_text(encoding="utf-8")
    check_imports(ast.parse(body), assets=())
    return body.encode("utf-8")


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="vector_autoregression." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(zh="对多列有序观测拟合指定阶数的向量自回归模型。", en="Fit a vector autoregression at a fixed lag order.")
    behavior = dict(
        zh="按时间轴位置取样。要求至少两列完整、未编码、等间隔的非常量数值，各列都参与拟合。"
           "允许未声明的表示以及 raw、table 或 counts，拒绝显式变换。提供时间注释时检查严格递增与精确等间隔，"
           "否则由调用者保证。逐方程最小二乘，趋势从原序列第一行计为一。要求设计满秩、残差协方差正定。"
           "系数行标签用 JSON 数组记录响应、滞后阶数及来源列，确定项用 const 或 trend 及空来源。"
           "列依次为估计、自由度校正的标准误、估计与标准误之比、双侧正态概率。"
           "原轴及其注释和编码均移除。日志含原顺序、项、有效行数、条件高斯对数似然、AIC、BIC、HQIC 和概率下溢项。"
           "表格导出不含日志。未检验平稳性、残差分布、因果关系或选阶准则。",
        en="Use axis positions as time order. Fit all columns, requiring two or more complete, unencoded, varying series "
           "at regular intervals. Allow unspecified representation, raw, table or counts and reject explicit transforms. "
           "Check increasing and exactly equally spaced numeric times if supplied. Otherwise regular spacing is assumed. "
           "Use least squares per equation, numbering the original rows from one for trend. Require full design rank and "
           "positive definite residual covariance. Each JSON row label lists the response, lag and predictor, using "
           "const or trend with null predictor for deterministic terms. Columns give coefficient, residual df adjusted "
           "standard error, their ratio and two-sided normal probability. Drop old axes, annotations and encoders. "
           "Logs retain order, terms, effective rows, conditional Gaussian log likelihood, AIC, BIC, HQIC and underflows. "
           "Table export omits logs. No stationarity, residual, causality or lag selection checks.")
    hints = {
        "sample_dim": dict(zh="时间轴，默认 sample。", en="Time axis, default sample."),
        "feature_dim": dict(zh="变量轴，默认 feature。", en="Series axis, default feature."),
        "lags": dict(zh="正整数滞后阶数，默认一阶。", en="Positive lag order, default one."),
        "trend": dict(zh="c 表示含截距，ct 加线性趋势，n 无确定项。默认 c。",
                      en="c for an intercept, ct for intercept and linear trend, n for neither. Default c."),
        "time_annotation": dict(zh="可选的等间隔数值时间注释。", en="Optional numeric time coordinates."),
    }
    properties = {"representation", "transform", "encoders", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "vector_autoregression"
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
                raise ValueError(f"Unrecognized vector_autoregression measurements for {name}")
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
