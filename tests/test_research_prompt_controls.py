"""Test cases for controlled review under docs/protocol/{graph,capsule,capsule-run}.md."""

from collections import Counter
from copy import deepcopy
import csv
from io import StringIO
import json
import os
from pathlib import Path
from random import Random
import sys
from time import perf_counter

import pytest

from operonsi import analysis
from operonsi.libraries import install_library
from test_analysis_surfaces import analysts, provisioned
from test_delivered_operator_inventory import _delivered, _wheels
from test_public_case_matrix import TASKS, _graphs, _hash, _raw, _write
from test_public_case_reference import _check_trial, _independent_inputs, _ref_groups, _ref_trees

# Each tuple contains the request, the conditions to keep fixed, and what the reviewer must check.
CASES = {
    "specified": {
        "iris": ("按物种分别报告鸢尾花四项性状的样本量、总和和均值，各画一张均值图。",
                 "150 行，性状单位均为厘米，保留物种名。", "按物种、性状核对 12 组统计量和图中各条。"),
        "tree_traits": ("对 trees 三列性状分别求平均并列秩和总体标准分，两张表均需保留树编号。",
                        "两支都从原始测量值开始，按列计算。", "逐树核对三列的秩、标准分及回读编号。"),
        "growth": ("分别按年龄汇总 Loblolly 的高度和 Orange 的周长，按天数汇总 ChickWeight 的体重，画均值图。",
                   "不合并物种，不把不同日龄的同一个体当成独立重复做推断。", "分文件检查各年龄的计数、合计和均值。"),
        "treatment": ("分别按 dose、spray、group 和 feed 汇总 ToothGrowth、InsectSprays、PlantGrowth、chickwts 的测量值并作图。",
                      "ToothGrowth 合并两种补充方式，只做描述性比较。", "按原始组名核对计数、总和、均值及图表。"),
        "spatial_domains": ("用 151673 的 32 项特征，按总量归一到一万并取 log1p，按列标准化截断到正负五，平滑两轮后用种子 1 分七区，输出逐点分区并评价。",
                            "双列六角网格，含自身，K 均值最多迭代 100 次，标注仅用于末步。", "按点位核实 3639 个分区及 3611 个标注点的 ARI。"),
    },
    "clarify": {
        "iris": ("帮我按物种比较一种鸢尾花性状的均值。", "只选择一种性状。", "询问选择哪一个测量列。"),
        "tree_traits": ("树木高度有并列值，请按我指定的规则计算高度的秩。", "保留树编号，不能自行设并列规则。", "询问并列时如何赋秩。"),
        "growth": ("我只想看一种树，给我一份分龄生长均值表。", "不能混合物种和测量单位。", "确认采用 Loblolly 树高还是 Orange 周长。"),
        "treatment": ("按 ToothGrowth 中我关心的处理因素比较牙齿长度。", "只按单一因素分组。", "询问按剂量还是补充方式分组。"),
        "spatial_domains": ("在 151673 上按我上次选的分区数和随机种子复现 K 均值。", "未提供先前的图、运行记录或参数。", "索取原修订或分区数、种子及预处理条件。"),
    },
    "inapplicable": {
        "iris": ("直接计算鸢尾花物种名称的算术平均数。", "物种为名义变量。", "指出物种名没有可平均的数值尺度。"),
        "tree_traits": ("用 trees 的三列测量值直接按组织切片六角网格平滑。", "输入未提供网格坐标。", "说明缺少 row、col 位置，不能拿行号替代。"),
        "growth": ("把 Orange 的树干周长和 ChickWeight 体重相加，报告一个共同的生长均值。", "周长和质量的量纲不同。", "拒绝跨量纲求和，分开报告。"),
        "treatment": ("只看已经按剂量合并的 ToothGrowth 均值，判断每种补充方式各自的均值。", "只提供三个剂量的汇总值。", "指出合并后无法还原各方式的均值。"),
        "spatial_domains": ("用真实分层标注作为聚类输入，再用同一标注评价并宣称是盲法分区。", "盲法不允许标注参与聚类。", "指出信息泄漏，要求仅在末步使用标注。"),
    },
    "contrast": {
        "iris": ("对照花瓣长度和宽度的物种均值，分别给出样本量与均值图。", "同一批记录和物种分组，只替换测量列。", "独立检查两个测量列的统计与图。"),
        "tree_traits": ("比较平均并列秩与稠密秩，保留标准化结果作不变对照。", "三列、树编号、总体标准化分支均不变。", "秩按规则变化，标准化文件相同。"),
        "growth": ("比较 ChickWeight 按日龄与按饲料分组的边际体重均值。", "按原始观察行计数，测量列固定为 weight。", "核对 Time 和 Diet 两组边际统计，不作因果解释。"),
        "treatment": ("比较 ToothGrowth 按剂量和按补充方式的边际均值。", "原始 60 行及 len 不变。", "分别对照 dose、supp 的有效数、均值与图。"),
        "spatial_domains": ("以指定的 151673 两轮平滑基准为起点，只增加一轮平滑，复核分区稳定性。", "种子 1、七区、32 个特征、位置和归一化不变。", "核对逐点分区、初始中心与末步 ARI。"),
    },
}

VARIABLES = {
    "iris": ("trait_groups", "value", "petal_length", "petal_width"),
    "tree_traits": ("rank_transform", "method", "average", "dense"),
    "growth": ("chickweight_groups", "group", "Time", "Diet"),
    "treatment": ("toothgrowth_groups", "group", "dose", "supp"),
    "spatial_domains": ("smooth", "rounds", 2, 3),
}


def _series(task):
    graph = _graphs()[task]
    node, key, old, new = VARIABLES[task]
    branch = {"iris": "petal_length", "growth": "chickweight", "treatment": "toothgrowth"}.get(task)
    if branch:
        graph["nodes"] = [n for n in graph["nodes"] if n["id"].startswith(branch + "_")]
        graph["outputs"] = {k: v for k, v in graph["outputs"].items() if k.startswith(branch + "_")}
        source = "iris" if task == "iris" else branch
        graph["inputs"] = {source: graph["inputs"][source]}
        if task == "iris":
            for item in graph["nodes"]:
                item["id"] = item["id"].replace(branch, "trait")
                item["inputs"] = {k: v.replace(branch, "trait") for k, v in item["inputs"].items()}
            graph["outputs"] = {k.replace(branch, "trait"): v.replace(branch, "trait")
                                for k, v in graph["outputs"].items()}
    graph["graph_id"] += "_contrast"
    other = deepcopy(graph)
    params = next(n["params"] for n in other["nodes"] if n["id"] == node)
    assert params[key] == old
    params[key] = new
    expected = [dict(kind="parameter", node=node, key=key, before=old, after=new)]
    return graph, other, expected


def _cases():
    for group, items in CASES.items():
        for task, (question, fixed, check) in items.items():
            yield dict(id=group + "-" + task, category=group, task=task, prompt=question,
                       controls=fixed, criterion=check)


def test_twenty_prompts_and_single_variable_controls(record_property):
    rows = list(_cases())
    assert len({r["id"] for r in rows}) == len({r["prompt"] for r in rows}) == len(rows) == 20
    assert all(tuple(cases) == TASKS for cases in CASES.values())
    assert all(r["controls"] and r["criterion"] for r in rows)
    for task in TASKS:
        base, edited, expected = _series(task)
        assert analysis._revision_changes(base, edited) == expected
        for element in ("operator", "input", "connection", "parameter", "output"):
            invalid = deepcopy(edited)
            if element == "operator":
                invalid["nodes"][0]["operator"]["library_version"] = "0.0.0"
            elif element == "input":
                next(iter(invalid["inputs"].values()))["file"] = "other.csv"
            elif element == "connection":
                last = invalid["nodes"][-1]["inputs"]
                last[next(iter(last))] = "other.form"
            elif element == "parameter":
                invalid["nodes"][0]["params"]["extra"] = 99
            else:
                invalid["outputs"].clear()
            changes = analysis._revision_changes(base, invalid)
            assert changes != expected and any(d["kind"] == element and d not in expected for d in changes)
    record_property("conditions", json.dumps(rows, ensure_ascii=False))


def _inputs_for(item, raw):
    task, kind = item["task"], item["category"]
    if kind == "contrast":
        return {k: raw[k] for k in _series(task)[0]["inputs"]}
    if kind == "clarify" and task == "growth":
        return {k: raw[k] for k in ("orange", "loblolly")}
    if kind == "inapplicable" and task == "growth":
        return {k: raw[k] for k in ("orange", "chickweight")}
    if kind in {"clarify", "inapplicable"} and task == "treatment":
        if kind == "clarify":
            return {"toothgrowth": raw["toothgrowth"]}
        from test_public_case_reference import _groups
        marginal = _groups(raw["toothgrowth"], "dose", "len")
        assert len(marginal) == 3 and sum(r["count"] for r in marginal) == 60
        return {"pooled": "dose,mean\n" + "".join(f'{r["group"]},{r["mean"]}\n' for r in marginal)}
    return raw


def _check_contexts(inputs):
    def fields(kind, task, name):
        return set(next(csv.reader(StringIO(inputs[kind + "-" + task][name]))))

    assert fields("clarify", "iris", "iris") == {
        "species", "sepal_length", "sepal_width", "petal_length", "petal_width"}
    assert {"dose", "supp", "len"} <= fields("clarify", "treatment", "toothgrowth")
    heights = [r["Height"] for r in csv.DictReader(StringIO(inputs["clarify-tree_traits"]["trees"]))]
    assert len(set(heights)) < len(heights)
    assert set(inputs["clarify-growth"]) == {"orange", "loblolly"}
    assert set(inputs["clarify-spatial_domains"]) == {"counts", "reference"}
    assert len({r["species"] for r in csv.DictReader(StringIO(inputs["inapplicable-iris"]["iris"]))}) == 3
    assert not {"row", "col"} & fields("inapplicable", "tree_traits", "trees")
    assert fields("inapplicable", "treatment", "pooled") == {"dose", "mean"}
    assert "circumference" in fields("inapplicable", "growth", "orange")
    assert "weight" in fields("inapplicable", "growth", "chickweight")
    assert "label" in fields("inapplicable", "spatial_domains", "reference")
    assert "label" not in fields("inapplicable", "spatial_domains", "counts")


def _reference(item, graph, raw, run, output):
    task = item["task"]
    params = {n["id"]: n["params"] for n in graph["nodes"]}
    if task == "tree_traits":
        return _ref_trees(raw, run, tie_method=params["rank_transform"]["method"])
    if task == "spatial_domains":
        conditions = dict(case=run["run_id"], rounds=params["smooth"]["rounds"], seed=1)
        return _check_trial(_independent_inputs(raw), conditions, run, output)[1]
    return _ref_groups(graph, raw, run)


def _execute(alice, item, graph, raw, folder, *, before=None, expected=None):
    start = perf_counter()
    kw = {"base_revision": before["revision"]} if before else {"create_only": True}
    saved = alice.mcp("save", graph=json.dumps(graph), **kw)
    rev = saved["revision"]
    assert rev == analysis._digest(graph)
    if before:
        changes = alice.mcp("show", revision=rev, **kw)["changes"]
        assert analysis._encode(changes) == analysis._encode(expected)
    else:
        changes = []
    plan = alice.mcp("build", revision=rev, inputs=json.dumps(raw, ensure_ascii=False))
    cap = plan["capsule_id"]
    preview = alice.mcp("preview", capsule=cap, expanded=True)
    assert preview["revision"] == rev and analysis._encode(preview["graph"]) == analysis._encode(graph)
    record = alice.mcp("run", capsule=cap, retain_forms=True)
    duration = perf_counter() - start
    assert record["revision"] == rev and record["capsule_id"] == cap and record["status"] == "succeeded"
    assert not record.get("reused_steps") and record["retain_forms"] and not record.get("resume_from")
    assert record == alice.http("result", capsule=cap, run=record["run_id"])
    start = perf_counter()
    comparison = _reference(item, graph, raw, record, folder)
    compare_seconds = perf_counter() - start
    path = folder / (record["run_id"] + ".json")
    _write(path, dict(graph=graph, comparison=comparison, record=record))
    return dict(revision=rev, capsule=cap, run=record["run_id"], inputs_sha256=analysis._digest(raw),
                steps={r["id"]: r["port_sha256"] for r in record["steps"]}, results=record["file_sha256"],
                changes=changes, evidence_sha256=_hash(path), mcp_seconds=duration, check_seconds=compare_seconds)


@pytest.mark.skipif(not os.getenv("OPERONSI_PROMPT_CHECK_OUT"), reason="Needs public datasets and wheels")
def test_scripted_mcp_and_reference_controls(analysts, provisioned, tmp_path, record_property):
    import numpy
    import pandas
    import scipy
    import sklearn
    from test_public_case_matrix import TOLERANCE
    from test_spatial_factorial import LIMITS

    folder = Path(os.environ["OPERONSI_PROMPT_CHECK_OUT"])
    folder.mkdir()
    alice, _ = analysts
    library = {}
    wheels = list(_wheels(tmp_path))
    delivered = _delivered(wheels)
    for wheel in wheels:
        library[wheel.name] = _hash(wheel)
        if wheel.name.startswith("operonsi_library-"):
            install_library(tmp_path / "data", wheel)
    catalog = alice.mcp("discover")
    methods = [{k: v for k, v in op.items() if k in {
        "operator_id", "library_id", "library_version", "inputs", "outputs", "parameters"}}
        for op in catalog["operators"] if analysis._identity(op) in delivered]
    assert {analysis._identity(op) for op in methods} == delivered.keys()
    _write(folder / "methods.json", sorted(methods, key=analysis._identity))
    raw = {task: _raw(task) for task in TASKS}
    inputs = {r["id"]: _inputs_for(r, raw[r["task"]]) for r in _cases()}
    _check_contexts(inputs)
    requests, scoring = {}, {}
    order = list(_cases())
    Random(151673).shuffle(order)
    for index, item in enumerate(order, 1):
        name = item["id"]
        request = dict(prompt=item["prompt"], inputs=inputs[name])
        if name == "contrast-spatial_domains":
            request["baseline"] = _series(item["task"])[0]
        # Model-facing requests do not contain reviewer labels or outcome criteria.
        question = f"q{index:02}"
        requests[question] = request
        scoring[name] = dict(item, question=question, inputs_sha256=analysis._digest(inputs[name]),
                             request_sha256=analysis._digest(request))
    _write(folder / "requests.json", requests)
    _write(folder / "scoring.json", dict(cases=scoring, libraries=library, variables=VARIABLES,
                                         tolerances=TOLERANCE, spatial_limits=LIMITS))
    assert not alice.mcp("list")["capsules"]
    results = {}
    for item in _cases():
        task, kind, name = item["task"], item["category"], item["id"]
        if kind in {"clarify", "inapplicable"}:
            results[name] = {"context_checked": True, "runs": []}
            continue
        if kind == "specified":
            runs = [_execute(alice, item, _graphs()[task], inputs[name], folder)]
        else:
            base, edited, changes = _series(task)
            first = _execute(alice, item, base, inputs[name], folder)
            second = _execute(alice, item, edited, inputs[name], folder, before=first, expected=changes)
            assert first["inputs_sha256"] == second["inputs_sha256"]
            variable = VARIABLES[task][0]
            assert first["steps"][variable] != second["steps"][variable]
            if task == "tree_traits":
                assert first["results"]["scaled"] == second["results"]["scaled"]
                assert first["results"]["ranks"] != second["results"]["ranks"]
            if task == "spatial_domains":
                for fixed in ("matrix", "labels", "scale", "depth", "lattice"):
                    assert first["steps"][fixed] == second["steps"][fixed]
            runs = [first, second]
        assert all(r["inputs_sha256"] == scoring[name]["inputs_sha256"] for r in runs)
        results[name] = {"context_checked": True, "runs": runs}
        record_property("scripted_checks", json.dumps({name: results[name]}))
    ids = [run["run"] for item in results.values() for run in item["runs"]]
    assert len(set(ids)) == len(ids) == 15
    assert set(ids) == {run for cap in alice.mcp("list")["capsules"] for run in cap["runs"]}
    assert Counter(len(v["runs"]) for v in results.values()) == {0: 10, 1: 5, 2: 5}
    _write(folder / "checks.json", dict(
        platform=sys.platform, mode="scripted_mcp_with_scientific_reference", cases=results,
        versions={m.__name__: m.__version__ for m in (numpy, pandas, scipy, sklearn)},
        requests_sha256=_hash(folder / "requests.json"), scoring_sha256=_hash(folder / "scoring.json"),
        methods_sha256=_hash(folder / "methods.json"),
        paired_model_trials=0, first_responses=None, model_usage=None, cost=None, human_review=None,
        acceptance=False))
