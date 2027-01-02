"""Build a Newick reader library per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-newick", "version": "1.0.0"}
SOURCES = ROOT / "library" / "newick"
METHODS = {"read_newick": "Read a Newick tree"}
MEASUREMENTS = {
    "read_newick": "c25abe342cfe191c0c9050638e932d1625bb5005d06300f4a612dca37473f033"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown Newick operator")
    body = (SOURCES / "read_newick.py").read_bytes()
    check_imports(ast.parse(body), assets=())
    return body


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="newick." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(zh="将一棵 Newick 树读取为节点表。", en="Read a single Newick tree as a node table.")
    behavior = dict(
        zh="输入一棵以括号开头、分号结束的 UTF-8 文本树。每个叶节点须有名称。拒绝空白和重复名称。"
           "非引号名称中的下划线转为空格。单引号内保留下划线，连续两个单引号表示一个。"
           "按后序遍历排列节点，给未命名内部节点以 Internal 加零基行号命名，遇冲突追加井号。"
           "列依次为父节点编码、分支长度、从根开始的边数和叶标志。父名称按首次引用从零编码。"
           "根父节点和未给出的长度使用空值。接受有限带符号长度，保留根长。日志记录生成名称、负值数量、"
           "括号注释原文和从零开始的字符位置。导出表格丢失编码映射和日志。未推断根方向、单位、支持度和注释语义。",
        en="Use one parenthesized, semicolon-terminated UTF-8 tree. Require named leaves and unique nonblank names. "
           "Unquoted underscores become spaces. In single quotes, retain underscores and double a quote to escape it. "
           "Postorder rows use Internal plus zero-based position for unnamed groups, appending # to avoid collisions. "
           "Columns give parent code by first reference from zero, branch length, edge depth from the root and leaf "
           "flag. Map codes back to names using the field axis encoder. Missing lengths and the root parent are null. "
           "Keep finite signed lengths including the root length. Log generated labels, negative count and bracket "
           "comments with zero-based character offsets. Table export loses the encoder and log. No inference of "
           "rootedness, units, support values or comment meaning. No unnamed leaves, forests or nonfinite lengths.")
    hints = {
        "node_dim": dict(zh="节点轴，默认 node。", en="Node dimension, default node."),
        "field_dim": dict(zh="字段轴，默认 field。", en="Field dimension, default field."),
    }
    actions = dict(depends=set(), writes={"missing_code", "encoders"}, updates=set(), removes=set())
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "newick"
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
                raise ValueError(f"Unrecognized newick measurements for {name}")
            records = json.loads(evidence)["cases"]
            if len(records) != 102 or any(case["conclusion"] != "pass" for case in records):
                raise ValueError("Incomplete Newick comparisons")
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
