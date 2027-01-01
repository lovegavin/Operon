"""Build item reliability operators as in docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-item-analysis", "version": "1.0.0"}
SOURCES = ROOT / "library" / "item_analysis"
NAME = "cronbach_alpha"
ID = "items." + NAME
KEY = LIBRARY["name"], LIBRARY["version"], ID
MEASUREMENT = "1db657dcf3a4850889224366321ace96e5012e9e7bc3be8eed39c5fb1c6a71af"


def source():
    return (SOURCES / (NAME + ".py")).read_text(encoding="utf-8").encode()


def declaration():
    tree = ast.parse(source())
    check_imports(tree, assets=())
    fields = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            key = node.targets[0]
            if isinstance(key, ast.Name) and key.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[key.id.lower()] = ast.literal_eval(node.value)
    return dict(id=ID, title="Cronbach’s alpha", entry=NAME + ".operator.run",
                **fields, **runtime_declaration())


def metadata():
    meta = operator_declaration(declaration(), LIBRARY)
    validate_declaration(meta)
    return meta


def describe(meta):
    purpose = dict(
        zh="计算原始和标准化 Cronbach α、平均题间相关、题数和有效受试者数。题项至少两项，按所选题完整的受试者至少三人。"
           "分数直接参与计算，使用者须确认量尺、方向和计分含义。不自动反向计分。",
        en="Compute raw and standardized Cronbach alpha, mean inter-item correlation, item and subject counts. "
           "Select two or more numeric items with at least three complete subjects. Verify scale and direction "
           "before use. Scores are used as supplied, without automatic reversal.")
    behavior = dict(
        zh="允许转置。只根据选中题目的空值剔除受试者。拒绝按轴编码的分数、恒定题项和无有效变异的总分。"
           "输出 statistic × value 汇总表，仅保留空值标记，移除原轴注释及数值属性。日志记录题项、保留的受试者标识、剔除数和计算方法。",
        en="Either axis order is valid. Only nulls on selected items exclude a subject. Reject encoded scores, "
           "constant items and totals with zero or unresolved variance. The statistic by value aggregate drops "
           "original annotations and value properties, retaining only the null missing marker. The log records the selected items, retained subject IDs, "
           "exclusion count and method.")
    hints = dict(
        sample_dim=dict(zh="受试者维度，默认为 sample。", en="Subject dimension, default sample."),
        feature_dim=dict(zh="题项维度，默认为 item。", en="Item dimension, default item."),
        items=dict(zh="按顺序给出题目名称的 JSON 数组字符串。省略或空数组表示全选。",
                   en="JSON array string of item labels in order. Omit or use an empty array to include all."))
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper"}
    actions = dict(depends=properties | {"missing_code", "ploidy", "alphabet"}, writes={"missing_code"},
                   removes=properties | {"ploidy", "alphabet"}, updates=set())
    return documentation._markdown(KEY, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    meta = metadata()
    code = source()
    evidence = (SOURCES / NAME / "validation.json").read_bytes()
    if sha256(evidence).hexdigest() != MEASUREMENT:
        raise ValueError("Unrecognized item analysis measurements")
    if any(row["conclusion"] != "pass" for row in json.loads(evidence)["cases"]):
        raise ValueError("Reference differences require review")
    files = {"operator.py": code, "operator.json": validation.canonical(meta),
             "operator.md": describe(meta).encode(), "validation.json": evidence}
    validation.check_files(KEY, (meta, code.decode()), files)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "items"
        folder = stage / NAME
        folder.mkdir(parents=True)
        for filename in ("LICENSE", "NOTICE"):
            (stage / filename).write_bytes((ROOT / filename).read_bytes())
        for filename, data in files.items():
            (folder / filename).write_bytes(data)
        (stage / "library.json").write_bytes(validation.canonical(dict(library=LIBRARY, operators=[declaration()])))
        return Path(build_library_wheel(stage, out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    print(build(parser.parse_args().out))
