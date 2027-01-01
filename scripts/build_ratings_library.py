"""Stage self-contained rating operators per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-ratings", "version": "1.0.0"}
SOURCES = ROOT / "library" / "ratings"
METHODS = {
    "brennan_prediger": "Brennan–Prediger",
    "gwet_ac1": "Gwet AC1",
}


MEASUREMENTS = {
    "brennan_prediger": "90137df520b28f7685011b6a40c41be6b205408f74bce31f13004f06c716adfb",
    "gwet_ac1": "ab11ad13c8bb71c60228d6ceec672bfc4a014280a156dc0dd94a9c3ed4b4a5ce",
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown agreement coefficient")
    common = (SOURCES / "nominal.py").read_text(encoding="utf-8")
    body = common + f'\n\ndef run(inputs, params):\n    return _agreement(inputs, params, "{name}")\n'
    check_imports(ast.parse(body), assets=())
    return body.encode("utf-8")


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="ratings." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    title = METHODS[name]
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    chance = {
        "brennan_prediger": ("随机一致率为观察到的类别数的倒数。", "Chance agreement is one over the observed category count."),
        "gwet_ac1": ("先在受评者内计算类别比例，再对受评者取均值。", "Average category shares over subjects before computing chance agreement."),
    }[name]
    purpose = dict(
        zh=f"计算 {title} 无权一致性系数。至少两位受评者、两名评分者和两个不同类别。各评分者须共用数值类别编码。"
           "每位受评者至少有两个非缺失评分，按受评者等权平均一致率。" + chance[0],
        en=f"Compute unweighted {title} for two or more subjects, raters and observed nominal categories. "
           "Supply a shared numeric coding. Each subject needs two or more observed ratings and has equal weight. " + chance[1],
    )
    behavior = dict(
        zh="两轴顺序可交换。空值表示缺失评分。拒绝逐行或逐列的值编码以及标有数值变换的评分。由调用者确认跨评分者的类别含义相同。"
           "结果为 metric × statistic 汇总表，移除两轴注释和原值属性。权重规则写入日志。",
        en="The two axes may be transposed. Null ratings are missing. Per-row or per-column encodings and "
           "explicit value transformations are rejected. The caller must ensure codes have the same meaning for every rater. The metric by statistic aggregate drops source annotations "
           "and value properties. The summary records the weighting rule.",
    )
    hints = {
        "subject_dim": dict(zh="受评者轴，默认为 subject。", en="Subject axis, default subject."),
        "rater_dim": dict(zh="评分者轴，默认为 rater。", en="Rater axis, default rater."),
    }
    actions = dict(depends={"missing_code", "encoders", "representation", "transform", "method",
                            "normal_score", "lower", "upper", "ploidy", "alphabet"},
                   writes={"missing_code"}, updates=set(), removes={"encoders", "representation"})
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "ratings"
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
                raise ValueError(f"Unrecognized rating measurements for {name}")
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
