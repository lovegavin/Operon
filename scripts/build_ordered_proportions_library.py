"""Stage self-contained ordered proportion tests per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-ordered-proportions", "version": "1.0.0"}
SOURCES = ROOT / "library" / "ordered_proportions"
METHODS = {"cochran_armitage": "Cochran–Armitage test for trend"}
MEASUREMENTS = {
    "cochran_armitage": "7d8e5098c852d964e2c33f44f596ea04c00031e47e7ccf6aee212174b58e4596"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown trend test")
    stats = SOURCES.parent / "statistics"
    paths = [SOURCES / (name + ".py"), stats / "_tails.py", stats / "_chi.py"]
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
    return dict(id="ordered_proportions." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(
        zh="用 Cochran–Armitage 趋势检验比较各组事件比例，采用合并二项方差，报告双侧检验、带方向的 z 值和比例对得分的加权斜率。"
           "假设各组为独立二项观测。得分需事先指定。稀疏表的渐近概率可能不可靠。",
        en="Test a trend in event proportions. Use pooled binomial variance. Report a two-sided test, signed z and the weighted slope of the "
           "proportion on the score. Assume independent binomial groups with prespecified scores. Interpret "
           "asymptotic probabilities cautiously for sparse outcomes.")
    behavior = dict(
        zh="按标签选择两列原始计数。至少两组，每组总数为正，合计小于 2^53，整体须同时有事件和非事件。"
           "拒绝缺失、编码值和变换。可转置。统计表仅保留空缺失标记，日志记录组顺序、计数列及得分。极小概率可能下溢。",
        en="Select two raw count columns by label. Require two or more groups with positive totals, less than "
           "2^53 observations overall and both outcomes represented. Reject missing, coded or transformed cells. "
           "Either axis order is allowed. Only the null marker remains on the statistic table. The log lists group "
           "order, columns and scores. Tiny probabilities may underflow.")
    hints = {
        "group_dim": dict(zh="组轴，默认 group。", en="Group axis, default group."),
        "feature_dim": dict(zh="计数列轴，默认 feature。", en="Count axis, default feature."),
        "cases_column": dict(zh="事件数列，默认 cases。", en="Event count column, default cases."),
        "total_column": dict(zh="总数列，默认 total。", en="Group total column, default total."),
        "group_scores": dict(zh="按组轴位置排列的 JSON 数字数组文本。省略时从 0 开始依次加 1。至少两个不同得分。整数字面量精确读取，小数和科学计数法使用双精度。",
                             en="A string containing a JSON number array in group axis order. Default to consecutive "
                                "integers from zero. At least two values must differ. Integer literals are exact. "
                                "Decimal and exponent notation use double precision."),
    }
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "ordered_proportions"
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
                raise ValueError(f"Unrecognized trend measurements for {name}")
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
