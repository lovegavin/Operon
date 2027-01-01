"""Build the competing risks library per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-competing-risks", "version": "1.0.0"}
SOURCES = ROOT / "library" / "competing_risks"
METHODS = {"cumulative_incidence": "Cumulative incidence for competing risks"}
MEASUREMENTS = {
    "cumulative_incidence": "9113b42eb214728beca3bc746ce4c8fea34b115ba2a55b505c54d98161c7f880"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown competing_risks operator")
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
    return dict(id="competing_risks." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(zh="估计存在竞争事件时目标事件的累计发生率。", en="Estimate cumulative incidence in the presence of a competing event.")
    behavior = dict(
        zh="使用正的同单位随访时间和两个不同的整数事件代码，0 表示右删失。事件和时间列不可编码。若已标注表示方式，须为 raw 或 table。"
           "可按整数列或观测轴上的文本注释分组，提供编码时先解码。分组不可缺失。删除时间或事件缺失的观测。"
           "用 Aalen–Johansen 估计，假设独立观测和组内独立删失。以双精度值判定同刻，先合并两种事件再扣除删失。"
           "返回从零开始、截至上限的事件时点并集。组内随访结束后若生存概率仍为正，显示为空。"
           "替换两轴，移除输入属性。日志记录原始行标签、分组和随访范围，导出表格不含日志。"
           "不支持延迟进入、复发事件、权重或区间估计。",
        en="Use positive follow-up times in common units and distinct integer event codes with zero for censoring. "
           "Time and event must be literal. Require raw or table if representation is supplied. Group by integer column or text observation annotation, decoding "
           "when provided. Require nonmissing groups. Drop missing time or status. Assume independent observations "
           "and independent censoring within groups. Use Aalen–Johansen with exact binary64 times, pooling both "
           "causes before removing simultaneous censoring. Return zero and the union of event times through the horizon. "
           "After follow-up, report null where event-free survival remains positive. Replace axes and remove input properties. "
           "Log original identifiers, groups and follow-up limits. Tables omit the log. No delayed entry, recurrent "
           "events, weights or confidence intervals.")
    hints = {
        "sample_dim": dict(zh="观测轴，默认 sample。", en="Observation axis, default sample."),
        "feature_dim": dict(zh="变量轴，默认 feature。", en="Variable axis, default feature."),
        "time_label": dict(zh="正的随访时间列。", en="Positive follow-up time column."),
        "event_label": dict(zh="事件列，0 表示右删失。", en="Event column, 0 for right censoring."),
        "group_label": dict(zh="分组列或观测注释名。", en="Grouping column or observation annotation."),
        "event_of_interest": dict(zh="目标事件代码，默认 1。", en="Target event code, default 1."),
        "competing_event": dict(zh="竞争事件代码，默认 2。", en="Competing event code, default 2."),
        "groups": dict(zh="按顺序选择组名，填入 JSON 字符串数组，默认按组名排序。", en="Ordered selection as a JSON array of strings. Defaults to all groups sorted by name."),
        "horizon": dict(zh="保留不晚于此正数的事件时刻，默认无限制。", en="Positive inclusive limit on event times. Omit for all events."),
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
        stage = Path(tmp) / "competing_risks"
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
                raise ValueError(f"Unrecognized competing_risks measurements for {name}")
            records = json.loads(evidence)["cases"]
            if (len(records) != 192 or LIBRARY["version"] != "1.0.0"
                    or any(row["conclusion"] != "pass" for row in records)):
                raise ValueError("Expected checked cumulative incidence measurements")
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
