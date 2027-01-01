"""Build the restricted mean survival time library per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-restricted-mean", "version": "1.0.0"}
SOURCES = ROOT / "library" / "restricted_mean"
METHODS = {"rmst": "Restricted mean survival time"}
MEASUREMENTS = {
    "rmst": "1f7ac67da6a83758de1fed00f9ab03b7b8ab02bc886f3968dc8875d9cf30031b"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown restricted_mean operator")
    body = (SOURCES / (name + ".py")).read_bytes()
    check_imports(ast.parse(body), assets=())
    return body


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="restricted_mean." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(zh="比较各组在同一时间上限内的平均无事件时间。",
                   en="Estimate restricted mean survival time through a common horizon.")
    behavior = dict(
        zh="选择非负时间、二值事件标志列，事件为 1。可选分组列为整数编码，或使用观测轴的文本注释。"
           "映射存在时解码。分组不可缺失。删除时间或状态为空的行，在日志中记录原始行标签。"
           "按组名排序，对 Kaplan–Meier 阶梯曲线从零积分，按双精度时间精确区分，先计事件后计同刻删失。"
           "报告均值、Greenwood 标准误、不截断的正态近似区间、完整观测数和总事件数。"
           "假设独立右删失和时间单位一致。小样本区间不保证覆盖率。"
           "若输出转成双精度时溢出或相对舍入误差超过 5e-13，请改用合适的时间单位后重试。"
           "替换两轴，移除原注释。表格不含日志。",
        en="Select nonnegative times and binary flags with 1 for events. Optional groups use an integer column "
           "or text observation annotations. Decode supplied encoders. Require all group values. Drop rows with "
           "null times or flags and log original IDs. Sort groups by name. Integrate Kaplan–Meier steps from "
           "zero using exact binary64 time, counting events before simultaneous censoring. Return means, "
           "Greenwood standard errors, unbounded normal intervals, complete counts and total events. "
           "Assume independent right censoring and compatible time units. Small samples can have poor "
           "coverage. Rescale time and the cutoff if converting an output to binary64 overflows "
           "or incurs a relative rounding error above 5e-13. Replace both axes and drop all annotations. Tables omit the log.")
    hints = {
        "sample_dim": dict(zh="观测轴，默认 sample。", en="Observation axis, default sample."),
        "feature_dim": dict(zh="变量轴，默认 feature。", en="Variable axis, default feature."),
        "time_label": dict(zh="非负时间列。", en="Nonnegative time column."),
        "event_label": dict(zh="事件为 1，右删失为 0。", en="1 for an event and 0 for censoring."),
        "group_label": dict(zh="分组列或观测注释名。", en="Grouping column or observation annotation."),
        "tau": dict(zh="正截断时间，最大值及默认值为各组最长观测时间的最小值。",
                    en="Positive cutoff. Maximum and default are the shortest group follow-up maximum."),
        "confidence": dict(zh="零到一之间的置信水平，默认 0.95。", en="Confidence in (0, 1), default 0.95."),
    }
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet", "missing_code"}
    actions = dict(depends=properties, writes={"missing_code"}, updates=set(),
                   removes=properties - {"missing_code"})
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "restricted_mean"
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
                raise ValueError(f"Unrecognized restricted_mean measurements for {name}")
            records = json.loads(evidence)["cases"]
            if (len(records) != 176 or LIBRARY["version"] != "1.0.0"
                    or any(row["conclusion"] != "pass" for row in records)):
                raise ValueError("Expected checked restricted mean survival time measurements")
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
