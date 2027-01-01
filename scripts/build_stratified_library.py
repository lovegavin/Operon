"""Stage self-contained stratified tests per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-stratified", "version": "1.0.0"}
SOURCES = ROOT / "library" / "stratified"
METHODS = {
    "woolf_test": "Woolf test of odds ratio homogeneity",
    "mantel_haenszel": "Mantel–Haenszel common odds ratio and association",
}
MEASUREMENTS = {
    "woolf_test": "9f9adc34299c13396cebac27a5c360443bbd28fbf985d5f2f50d078b76bbd7cd",
    "mantel_haenszel": "2b383987d90c2f39d560bb01874807732c6771365128f21856e6c0e1891df27c"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown stratified test")
    stats = SOURCES.parent / "statistics"
    paths = [SOURCES / "_strata.py", SOURCES / (name + ".py"), stats / "_tails.py", stats / "_chi.py"]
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
    return dict(id="stratified." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    if name == "woolf_test":
        purpose = dict(
            zh="用 Woolf 检验比较各层优势比。任一格为零时对全部层的全部格加 0.5。n_total 为原始总数。"
               "日志列出校正后的总数、各层优势比和权重。pooled_or 为按逆方差加权的对数优势比均值取指数。",
            en="Test homogeneity of odds ratios across strata. If any cell is zero, add 0.5 to all cells of all "
               "strata. n_total is the raw count. Log the corrected total, odds ratios and weights. pooled_or is "
               "the exponential of the inverse variance weighted mean log odds ratio.")
        columns = ("a_label", "b_label", "c_label", "d_label")
        defaults = ("a", "b", "c", "d")
    else:
        purpose = dict(
            zh="计算 Mantel–Haenszel 共同优势比、双侧关联检验和 Robins–Breslow–Greenland 置信区间。"
               "无连续性校正。要求共同优势比有限且为正，解释共同效应前需考察异质性。",
            en="Estimate a common odds ratio with a Robins–Breslow–Greenland interval. Test two-sided association "
               "without continuity correction. Require a finite positive common odds ratio. Check heterogeneity "
               "before interpreting the common effect.")
        columns = defaults = ("case_exposed", "case_unexposed", "control_exposed", "control_unexposed")
    behavior = dict(
        zh="每层按行给出一个 2×2 原始计数表，列按标签匹配。可转置。至少两层，各层边际须为正，总数小于 2^53。"
           "要求 representation 为 counts，拒绝缺失、编码值及变换。统计表仅保留空缺失标记，日志记录分层与列顺序。"
           "假设观测独立，卡方近似在稀疏表中可能不可靠，极小概率可能下溢。",
        en="Provide one 2 by 2 raw count table per stratum in row-major cell order matched by label. Either axis "
           "order is allowed. Supply at least two strata, positive margins per stratum and a total below 2^53. "
           "Require counts representation. Reject missing, coded and transformed cells. Only the null marker remains "
           "on the statistic table. Log stratum and cell order. Assumes independent observations. Chi-square "
           "approximations can be poor for sparse tables and tiny probabilities can underflow.")
    hints = {
        "stratum_dim": dict(zh="分层轴，默认 stratum。表格读取器可用 sample。", en="Stratum axis, default stratum. Use sample for read_table."),
        "feature_dim": dict(zh="计数列轴，默认 feature。", en="Count axis, default feature."),
    }
    for i, (parameter, default) in enumerate(zip(columns, defaults, strict=True)):
        hints[parameter] = dict(zh=f"第 {1+i//2} 行第 {1+i%2} 列，默认 {default}。",
                          en=f"Row {1+i//2}, column {1+i%2}. Default {default}.")
    if name == "mantel_haenszel":
        hints["confidence"] = dict(zh="双侧区间置信水平，取 0 到 1 之间，默认 0.95。",
                                   en="Two-sided confidence level strictly between 0 and 1, default 0.95.")
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "stratified"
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
                raise ValueError(f"Unrecognized stratified measurements for {name}")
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
