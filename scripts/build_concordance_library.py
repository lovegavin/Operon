"""Build the concordance library per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-concordance", "version": "1.0.0"}
SOURCES = ROOT / "library" / "concordance"
METHODS = {"concordance_index": "Harrell concordance index"}
MEASUREMENTS = {
    "concordance_index": "ec48d16755401556a2235f818691941ccb2caa862fc9c27aeaa55c073cef123d"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown concordance operator")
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
    return dict(id="concordance." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(
        zh="用 Harrell 一致性指数衡量风险评分与右删失事件发生顺序的一致程度。",
        en="Measure the ordering of right-censored event times by a risk score using Harrell concordance.")
    behavior = dict(
        zh="在同一个数值矩阵内按列名选择正时间、事件标志和风险。三列任一值缺失就排除该行。"
           "至少四个完整观测和一对可比观测。越早发生事件应有越高风险。同一时刻先计事件再计删失，"
           "同刻事件间不比较。风险相同计半分。时间和风险按双精度值精确比较，不合并近似值。"
           "输出 C-index、样本数和事件数，移除原轴和全部注释。日志按原序列出纳入与排除的标签及各类配对数。"
           "需自行核实独立观测、时间单位和删失假设。不提供区间、权重或分层。表格导出不含日志。R survival 3.8.3 公式接口可能合并非常接近的时间，改变配对数。",
        en="Select distinct positive time, binary event and risk columns in one matrix. Drop rows with any null "
           "in those three columns. Require at least four complete observations and one comparable pair. Earlier "
           "events predict higher risk. Events precede censoring at the same time. Do not compare simultaneous "
           "events. Tied scores earn half credit. Compare binary64 times and scores exactly. Replace both axes, "
           "drop all annotations and output C-index, sample count and event count. Log retained and omitted labels "
           "in input order and pair counts. Check independence, time units and censoring assumptions separately. "
           "No intervals, weights or strata. Table export omits the log. The R survival 3.8.3 formula interface can merge close times and change pair counts.")
    hints = {
        "sample_dim": dict(zh="观测轴，默认 sample。", en="Observation axis, default sample."),
        "feature_dim": dict(zh="变量轴，默认 feature。", en="Variable axis, default feature."),
        "time_label": dict(zh="正随访时间列。", en="Positive follow-up time column."),
        "event_label": dict(zh="事件为 1，右删失为 0。", en="Event column with 1 for event and 0 for censoring."),
        "risk_label": dict(zh="高值表示风险较高。", en="Score column with larger values for greater risk."),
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
        stage = Path(tmp) / "concordance"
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
                raise ValueError(f"Unrecognized concordance measurements for {name}")
            records = json.loads(evidence)["cases"]
            if (len(records) != 164 or LIBRARY["version"] != "1.0.0"
                    or any(row["conclusion"] != "pass" for row in records)):
                raise ValueError("Expected checked concordance measurements")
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
