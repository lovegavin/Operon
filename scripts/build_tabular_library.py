"""Build the numeric table writer as in docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-tabular", "version": "1.0.0"}
SOURCES = ROOT / "library" / "tabular"
NAME = "export_results"
ID = "tabular." + NAME
KEY = LIBRARY["name"], LIBRARY["version"], ID
MEASUREMENT = "1ed52d6c2aa9aeb5f61eb29cb63f8e019284d1c9d84812b0e20edc58e295ce9a"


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
    return dict(id=ID, title="Export numeric results as CSV or TSV", entry=NAME + ".operator.run",
                **fields, **runtime_declaration())


def metadata():
    meta = operator_declaration(declaration(), LIBRARY)
    validate_declaration(meta)
    return meta


def describe(meta):
    purpose = dict(
        zh="将一个二维数值 Form 按原轴顺序写成 UTF-8 CSV 或 TSV。可写出统计汇总表。"
           "文件只包含数值和可选标签，空值写为 nan，整数按十进制原值写出。读取时将标签作为文本，以免自动类型转换。",
        en="Write one numeric matrix in its current orientation as UTF-8 CSV or TSV, including statistical tables. "
           "Missing values are written as nan. Integers keep their decimal digits. Read labels as literal text "
           "to avoid automatic type conversion. This writer does not escape spreadsheet formulas.")
    behavior = dict(
        zh="输入矩阵不变。默认首行是第一维名称和列标签，第一列是行标签。含分隔符、换行或双引号的字段用双引号包围。"
           "文件不保留第二维名称、单位、轴注释、编码表、变换或其他属性。关闭标签时两维的名称与标签都不写入。"
           "日志记录未写出的属性名、行列数和缺失数。",
        en="Leaves the input unchanged. By default the first record contains the first dimension name and column "
           "labels. Row labels precede numeric cells. Delimiters, quotes and line breaks trigger quoting. "
           "The file omits the second dimension name, units, annotations, encoders, transforms and all other properties. "
           "Without labels both axis names and all labels are omitted. The log lists omissions, shape and missing count.")
    hints = dict(
        format=dict(zh="选择 csv 或 tsv。省略或 auto 时写为 csv。", en="csv or tsv. Omit or use auto for csv."),
        include_labels=dict(zh="是否包含标签，默认为是。", en="Include labels, default true."))
    actions = dict(depends={"missing_code", "representation", "transform", "encoders", "method", "normal_score",
                            "lower", "upper", "ploidy", "alphabet"}, writes=set(), removes=set(), updates=set())
    return documentation._markdown(KEY, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    meta = metadata()
    code = source()
    evidence = (SOURCES / NAME / "validation.json").read_bytes()
    if sha256(evidence).hexdigest() != MEASUREMENT:
        raise ValueError("Unrecognized table writer measurements")
    if any(row["conclusion"] != "pass" for row in json.loads(evidence)["cases"]):
        raise ValueError("Reference differences require review")
    files = {"operator.py": code, "operator.json": validation.canonical(meta),
             "operator.md": describe(meta).encode(), "validation.json": evidence}
    validation.check_files(KEY, (meta, code.decode()), files)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "tabular"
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
