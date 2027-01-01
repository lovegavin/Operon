"""Stage self-contained event history methods per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-event-history", "version": "1.0.0"}
SOURCES = ROOT / "library" / "event_history"
METHODS = {
    "nelson_aalen": "Nelson-Aalen cumulative hazard",
    "logrank_test": "Log-rank test for survival differences",
}
MEASUREMENTS = {
    "nelson_aalen": "bb59b21cff2bb27125cfdc3d79543fc71a119da8ad478a3645cf6da0b8af0c8d",
    "logrank_test": "7e97bc1145df9750531ea33548a8b03d7cb1057efc6f4d354d4fcc4ccd510da2"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown event history method")
    paths = [SOURCES / (name + ".py"), SOURCES / "_observations.py"]
    if name == "logrank_test":
        stats = SOURCES.parent / "statistics"
        paths += [stats / "_tails.py", stats / "_chi.py"]
    body = "\n\n\n".join(p.read_text(encoding="utf-8").rstrip() for p in paths) + "\n"
    check_imports(ast.parse(body), assets=())
    return body.encode("utf-8")


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="event_history." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def _hazard(key, meta):
    purpose = dict(
        zh="计算单组右删失数据的 Nelson-Aalen 累积风险和标准误。每行代表一个独立观测，时间须非负。"
           "同一时刻按风险集依次减一累计事件，最后移除删失。按双精度值区分时间。至少一次事件。",
        en="Nelson-Aalen cumulative hazard and standard error for one right-censored group with one row per "
           "independent observation. Nonnegative times, at least one event. Tied failures use successive "
           "risk sets before censoring. Use exact binary64 time ties. No delayed entry or weighting.")
    behavior = dict(
        zh="支持转置。仅按所选两列剔除缺失行。拒绝时间或状态编码、变换和非二值状态。输出按时间升序排列，"
           "列为风险集人数、事件数、累积风险和标准误。仅保留缺失标记，移除原列单位和轴注释。日志记录时间、保留和剔除的对象。",
        en="Either axis order. Remove rows missing time or status only. Reject encoded time or status, transformations and "
           "nonbinary status. Report the risk set size, event count, cumulative hazard and standard error by sorted "
           "time. Retain only the null marker. Drop original units and annotations. The log records times, retained "
           "and omitted IDs. Check time units and independent censoring before use.")
    hints = dict(
        sample_dim=dict(zh="观测维度，默认 sample。", en="Observation axis, default sample."),
        feature_dim=dict(zh="变量维度，默认 feature。", en="Variable axis, default feature."),
        time_label=dict(zh="随访时间列的标签。", en="Follow-up time column label."),
        event_label=dict(zh="事件列标签，0 表示删失，1 表示事件。", en="Status column label, 0 censored and 1 event."))
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper"}
    actions = dict(depends=properties | {"missing_code", "ploidy", "alphabet"}, writes={"missing_code"},
                   removes=properties, updates=set())
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def _logrank(key, meta):
    purpose = dict(
        zh="多组无权重 Log-rank 检验。每行一个独立右删失观测，时间非负，同一时刻先计事件后移除删失。"
           "需独立删失和可辨识的组间对比。输出渐近卡方检验，所有概率均未作多重比较校正。按双精度值区分时间，极小概率可能下溢为零。",
        en="Unweighted log-rank tests of survival differences. Use independent right-censored observations, "
           "nonnegative time, independent censoring and estimable group contrasts. Count tied events before "
           "removing censors. Asymptotic chi-square tests with unadjusted probabilities. Use exact binary64 time ties. Tiny tails can underflow to zero.")
    behavior = dict(
        zh="支持转置。仅按所选三列剔除缺失行。解码分组、合并名称后按指定顺序筛选。拒绝时间或状态编码、"
           "变换、非二值状态和奇异协方差。比较表保留缺失标记并设为 logrank_test 表示，移除原单位和轴注释。"
           "日志记录分组、事件数和样本取舍。未核验加权、分层和延迟入组。",
        en="Either orientation. Remove rows missing a selected value. Decode groups before remapping and selection. "
           "Reject encoded time or status, transformations, nonbinary events and singular contrasts. The comparison "
           "table retains the null marker, writes representation logrank_test and drops all units and input "
           "annotations. Log group counts, events and sample selection. No weights, strata or delayed entry.")
    hints = dict(
        sample_dim=dict(zh="观测维度，默认 sample。", en="Observation axis, default sample."),
        feature_dim=dict(zh="变量维度，默认 feature。", en="Variable axis, default feature."),
        time_label=dict(zh="随访时间列。", en="Follow-up time column label."),
        event_label=dict(zh="事件列，0 删失，1 事件。", en="Status column, 0 censored and 1 event."),
        group_label=dict(zh="分组列，支持类别编码。", en="Group column, optionally encoded."),
        group_map=dict(zh="组名映射的 JSON 对象文本。", en="JSON object text mapping group names to names."),
        groups=dict(zh="指定组名顺序的 JSON 数组文本，默认按名称排序。",
                    en="JSON array text of names in the requested order. Default sorted names."),
        pairwise=dict(zh="至少三组时增加两两比较，默认关闭。",
                      en="Also compare every pair with at least three groups. Default false."))
    properties = {"encoders", "transform", "method", "normal_score", "lower", "upper"}
    actions = dict(depends=properties | {"missing_code", "ploidy", "alphabet", "representation"},
                   writes={"missing_code", "representation"}, removes=properties, updates=set())
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    return {"nelson_aalen": _hazard, "logrank_test": _logrank}[name](key, meta)


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "event_history"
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
            evidence = (SOURCES / name / "validation.json").read_bytes()
            if sha256(evidence).hexdigest() != MEASUREMENTS[name]:
                raise ValueError(f"Unrecognized event history measurements for {name}")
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
