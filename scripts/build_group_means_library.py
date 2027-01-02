"""Stage self-contained two-sample mean tests per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-group-means", "version": "1.0.0"}
SOURCES = ROOT / "library" / "group_means"
METHODS = {"hotelling_t2": "Two-sample Hotelling T-squared test"}
MEASUREMENTS = {
    "hotelling_t2": "5fdd6557cb8da786bc9a474f876bdb621832bd9190b796a3c116b8e149c67479"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown two-sample mean test")
    stats = SOURCES.parent / "statistics"
    paths = [SOURCES / "hotelling.py", stats / "_tails.py"]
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
    return dict(id="group_means." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(zh="用双样本 Hotelling T² 检验比较两个独立组的多元均值，并给出 F 检验和右尾概率。",
                   en="Compare multivariate means of two independent groups using Hotelling’s T-squared and its F test.")
    behavior = dict(
        zh="两张完整的数值表按样本标识对齐，允许顺序不同。样本标识集合必须一致且无重复。"
           "默认按轴标签，也可指定两表共有的未编码文本注释。分组列接收整数或分类编码，样本注释还可使用文本。"
           "严格按组名选择两组，不合并不同拼写。每组至少两行，合计至少比变量数多两行。"
           "假设组内多元正态且两组协方差相同。要求合并协方差非奇异，各变量的计量单位和尺度须一致。"
           "若声明表示方式，接受 raw、table、counts 或 scaled。拒绝显式变换、缺失值和精度不足的统计量。"
           "统计表输出 T²、F、两个自由度、概率、两组样本数和变量数。概率下溢时报告零。"
           "移除原始轴、编码与值属性。组名、入选与排除的样本、变量顺序和概率下溢标记仅进入日志。"
           "未验证分布假设、配对样本、加权数据或异方差校正。",
        en="Align complete numeric tables by unique sample IDs with identical sets. Either axis order is allowed. "
           "Use labels or a shared unencoded text annotation. Select two groups by exact names from integer or "
           "encoded columns or sample annotations, which also allow text. Require two rows per group and a total "
           "of at least two more observations than variables. Assume independent multivariate normal samples, "
           "equal covariance matrices and common scales per variable. Require nonsingular pooled covariance. "
           "Accept raw, table, counts or scaled if declared. Reject explicit transforms, missing data or unreliable "
           "statistics. Report T-squared, F, numerator and denominator degrees of freedom, upper tail, group sizes "
           "and variable count. Round underflowing probabilities to zero. Remove old axes, codes and value properties. "
           "Log group names, selected and excluded IDs, feature order and the underflow flag. Table exports omit logs. "
           "No verification of assumptions, paired data, weights or unequal variance adjustments.")
    hints = {
        "sample_dim": dict(zh="两表中的样本轴，默认 sample。", en="Observation axis on both tables, default sample."),
        "feature_dim": dict(zh="测量表中的变量轴，默认 feature。", en="Measurement axis, default feature."),
        "group_dim": dict(zh="核对分组表中的指定轴，默认核对样本轴。", en="Check this metadata axis, default sample axis."),
        "group_label": dict(zh="分组列或样本注释名称。", en="Grouping column or sample annotation name."),
        "sample_id": dict(zh="两表共有的文本标识注释名。", en="Optional text ID annotation in both tables."),
        "group_source": dict(zh="默认 column，可选 annotation。", en="Use column (default) or annotation."),
        "group_a": dict(zh="第一组名称。", en="Exact name of the first group."),
        "group_b": dict(zh="第二组名称。", en="Exact name of the second group."),
    }
    properties = {"representation", "transform", "encoders", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "group_means"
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
                raise ValueError(f"Unrecognized group_means measurements for {name}")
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
