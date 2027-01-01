"""Build the ranked RNK reader as in docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-ranked", "version": "1.0.0"}
SOURCES = ROOT / "library" / "ranked"
NAME = "read_rnk"
ID = "ranked." + NAME
KEY = LIBRARY["name"], LIBRARY["version"], ID
MEASUREMENT = "b7815981956dad4b2fa6a2b08716ac05fe8a559aa9b965f99ee9f1b4d8fc297f"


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
    return dict(id=ID, title="Ranked RNK scores", entry=NAME + ".operator.run",
                **fields, **runtime_declaration())


def metadata():
    meta = operator_declaration(declaration(), LIBRARY)
    validate_declaration(meta)
    return meta


def describe(meta):
    purpose = dict(
        zh="读取 RNK 文本的标识和数值得分，默认取前两列。每行一个标识，制表符分隔。保留记录顺序和相同得分，不做排序或富集分析。",
        en="Read one identifier and numeric score per RNK record. Use the first two tab-separated columns by default. "
           "Preserve file order and ties. No sorting or enrichment analysis.")
    behavior = dict(
        zh="忽略空行、仅含空格的行和注释行。制表符始终分列，去除选中单元格两端的空白。拒绝重复或空标识、列数不一、缺失或非有限得分。"
           "单列数值表以空值为缺失标记，保留格式和记录数。指定替代标签时原标识 source_id 绑定记录轴。"
           "额外列、表头和注释不传递。小数按双精度读取，不支持引号转义。",
        en="Skip empty, space-only and comment lines. Tabs always delimit fields. Trim selected cells. Reject empty or repeated IDs, irregular widths, "
           "missing or nonfinite scores. Return one numeric column with a null marker, format and count. Bind "
           "source_id to the record axis when overriding IDs. Drop unused columns, comments and header. Use "
           "double precision without interpreting quoting or escapes.")
    hints = dict(
        header=dict(zh="跳过首个非注释非空行，两个所选表头须不同且非空。默认关闭。",
                    en="Skip the first record with distinct nonempty selected headers. Off by default."),
        comment=dict(zh="注释行前缀，默认 #，留空关闭。", en="Comment prefix, default #. Use empty text to disable."),
        gene_column=dict(zh="标识列位置，从 0 开始，默认 0。", en="Zero-based ID column index, default 0."),
        score_column=dict(zh="得分列位置，从 0 开始，默认 1。", en="Zero-based score column index, default 1."),
        gene_dim=dict(zh="记录轴，默认 gene。", en="Record axis, default gene."),
        feature_dim=dict(zh="列轴，默认 feature。", en="Column axis, default feature."),
        feature_label=dict(zh="得分列名，默认 score。", en="Score column label, default score."),
        gene_labels=dict(zh="可选，按文件记录顺序提供唯一标识的 JSON 字符串数组。",
                         en="Optional JSON string array of unique replacement labels in file order."),
        whitespace=dict(zh="扩展模式，允许无制表符的行用连续空白分列。默认关闭。",
                        en="Also split lines without tabs on whitespace. Off by default."))
    actions = dict(depends=set(), writes={"missing_code"}, removes=set(), updates=set())
    return documentation._markdown(KEY, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    meta = metadata()
    code = source()
    evidence = (SOURCES / NAME / "validation.json").read_bytes()
    if sha256(evidence).hexdigest() != MEASUREMENT:
        raise ValueError("Unrecognized RNK measurements")
    if any(row["conclusion"] != "pass" for row in json.loads(evidence)["cases"]):
        raise ValueError("Reference differences require review")
    files = {"operator.py": code, "operator.json": validation.canonical(meta),
             "operator.md": describe(meta).encode(), "validation.json": evidence}
    validation.check_files(KEY, (meta, code.decode()), files)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "ranked"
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
