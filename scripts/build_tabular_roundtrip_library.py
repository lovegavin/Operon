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


LIBRARY = {"name": "operonsi-tabular", "version": "1.1.0"}
SOURCES = ROOT / "library" / "tabular_v110"
NAME = "export_results"
ID = "tabular." + NAME
KEY = LIBRARY["name"], LIBRARY["version"], ID
MEASUREMENT = "54d675fbcedbb95d31c0190b8b0a31ea75664de320ec18dbcefb47c87509670e"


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
        zh="将二维数值 Form 按原顺序写成 UTF-8 CSV 或 TSV。默认用 nan 表示缺失值，也可用空字段。"
           "整数按十进制原值写出。可用一列文本注释替代行标签。按文本读取标识，注意电子表格可能自动解释公式。",
        en="Write a numeric Form in its original order as UTF-8 CSV or TSV. Missing cells default to nan, "
           "with empty fields available. Keep integer digits and optionally write a text ID annotation "
           "in place of row labels. Read identifiers as text. Spreadsheet software may interpret formulas.")
    behavior = dict(
        zh="输入不变。默认首行为第一维名称和列标签，首列为行标签。选择行标识时改用第一维绑定的唯一、非空、"
           "未经编码的文本注释及其名称，原行标签和维度名称均不写入。关闭标签时不保留标签和维度名称。"
           "日志列出未导出的元数据和缺失数。文件丢失第二维名称、其余注释、单位、编码表和数值变换。"
           "用 SEED 读取含缺失值的输出时选择空字段，并把首列指定为注释。读取器仍使用行位置作标签。",
        en="Leave the input unchanged. By default write the first dimension name and column labels in the "
           "header and row labels in the first column. A selected first-axis annotation must contain unique "
           "nonempty unencoded strings. Its name and values replace the first dimension name and row labels. "
           "Disabling labels omits both axis names and all labels. Log missing counts and omitted metadata. "
           "The file loses the second dimension name, remaining annotations, units, encoders and transforms. "
           "For missing values with the SEED reader choose empty fields and select the ID column as an "
           "annotation. The reader assigns positional labels.")
    hints = dict(
        format=dict(zh="选择 csv 或 tsv。省略或 auto 时写为 csv。", en="csv or tsv. Omit or use auto for csv."),
        include_labels=dict(zh="默认包含标签。", en="Include labels, default true."),
        missing=dict(zh="默认 nan。选择 empty 写出空字段。", en="Default nan. Choose empty for empty fields."),
        row_key=dict(zh="替代行标签的文本注释名。必须启用标签，名称不能与列标签重复。",
                     en="Name of the text annotation to use as row ID. Requires labels and a distinct header."))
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
