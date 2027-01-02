"""Stage self-contained one-way multivariate tests per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-manova", "version": "1.0.0"}
SOURCES = ROOT / "library" / "manova"
METHODS = {"manova": "One-way multivariate analysis of variance"}
MEASUREMENTS = {
    "manova": "8c6870d8e6dd602c7c404f93dbcff96f131efc9228526cde7a2c69a99e76f48e"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown multivariate test")
    stats = SOURCES.parent / "statistics"
    paths = [SOURCES / "manova.py", stats / "_tails.py"]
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
    return dict(id="manova." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(zh="单因素多元方差分析，比较两个或更多独立组的响应均值向量。",
                   en="Compare response means across independent groups using one-way MANOVA.")
    behavior = dict(
        zh="按样本标识精确对齐两张表。可用轴标签或两表同名的文本注释，保留组名拼写。"
           "至少八个完整样本，每组至少两个，组内离差矩阵须满秩。响应为未编码的数值，"
           "允许未声明表示或 raw、table、counts、scaled，拒绝显式变换。"
           "按 R stats 单因素检验计算统计量、近似 F、分子和分母自由度及右尾概率，拒绝非正自由度。"
           "输出仅保留空缺失标记。分组、样本和响应标识、检验名及概率下溢标志写入日志，表格导出时丢失。"
           "独立性、正态性和共同协方差需要自行判断。Roy 的 F 是上界，概率可能偏小。",
        en="Align exact sample IDs using labels or the same text annotation in both tables. Preserve group spellings. "
           "Require eight complete samples, two or more per group and full-rank within-group scatter. "
           "Use unencoded numeric responses. Accept unspecified representation or raw, table, counts or scaled. "
           "Reject explicit transforms. Use R stats approximations. Return statistic, approximate F, numerator and "
           "denominator degrees of freedom and upper tail. Reject nonpositive degrees of freedom. Retain only the "
           "null missing marker. Group, sample and response IDs, test and probability underflow flag stay in the log "
           "and are absent from table exports. Independence, normality and common covariance require external assessment. "
           "Roy's F is an upper bound and the reported probability can be small as a result.")
    hints = {
        "sample_dim": dict(zh="两表的样本轴，默认 sample。", en="Shared sample axis, default sample."),
        "response_dim": dict(zh="响应轴，默认 response。", en="Response axis, default response."),
        "group_dim": dict(zh="分组表字段轴，默认 feature。", en="Group table axis, default feature."),
        "group_label": dict(zh="分组列或样本注释名称。", en="Grouping column or sample annotation."),
        "sample_id": dict(zh="两表共有的文本标识注释名。", en="Optional text ID annotation in both tables."),
        "group_source": dict(zh="默认 column，可选 annotation。", en="Use column (default) or annotation."),
        "test": dict(zh="默认 pillai，另可选 wilks、hotelling_lawley 或 roy。",
                     en="Choose pillai (default), wilks, hotelling_lawley or roy."),
    }
    properties = {"representation", "transform", "encoders", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "manova"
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
                raise ValueError(f"Unrecognized manova measurements for {name}")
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
