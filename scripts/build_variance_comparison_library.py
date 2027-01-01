"""Stage self-contained variance_comparison tests per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-variance-comparison", "version": "1.0.0"}
SOURCES = ROOT / "library" / "variance_comparison"
METHODS = {"variance_ratio": "F test for a ratio of independent variances"}
MEASUREMENTS = {
    "variance_ratio": "3413fe0c00a11119561cb99559295a7ed7e7ac132e51ac23aa60014e1aeb4e6a"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown variance_comparison test")
    stats = SOURCES.parent / "statistics"
    paths = (SOURCES / (name + ".py"), stats / "_tails.py")
    body = "\n\n\n".join(p.read_text(encoding="utf-8").rstrip() for p in paths)+"\n"
    check_imports(ast.parse(body), assets=())
    return body.encode("utf-8")


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="variance_comparison." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    purpose = dict(
        zh="对两个独立正态样本用 F 检验比较方差。报告第一组与第二组的样本方差比、自由度、概率、置信区间和样本量。",
        en="Compare variances of independent normal samples with an F test. Report the first sample variance "
           "divided by the second, degrees of freedom, probability, confidence limits and sample sizes.")
    behavior = dict(
        zh="按标签或各表首列取样，两组分别删除空值，不配对。每组至少两个有限观测且方差为正。"
           "使用前请确认两样本独立、量纲可比且符合正态假设。拒绝已编码或已变换的数值。"
           "结果表仅保留空缺失标记。日志记录选择、行标识、置信水平和无界上端点。"
           "greater 的上界在表中为空，CSV 或 TSV 单独无法区分无界与缺失。极小概率可能下溢。大偏移、极端尺度或置信水平下，结果与 R 4.3.3 可能有数值差异。",
        en="Select a column by label or first position. Drop nulls independently without pairing. "
           "Require two or more finite observations and positive variance in each group. Check independence, "
           "comparable units and normality separately. Reject encoded or transformed values. Replace both "
           "axes and annotations. Retain only a null marker on the result. Log selections, retained and "
           "omitted IDs, level and unbounded flag. The greater alternative has a null upper bound. "
           "CSV or TSV alone loses the distinction from missing data. Tiny probabilities may underflow. Extreme scaling, large offsets and confidence levels near zero or one can differ from R 4.3.3.")
    hints = {
        "sample_dim": dict(zh="观察轴，默认 sample。", en="Observation axis, default sample."),
        "value_dim": dict(zh="数值轴，默认 value。", en="Measurement axis, default value."),
        "first_label": dict(zh="分子组列名，默认首列。", en="Numerator label, default first column."),
        "second_label": dict(zh="分母组列名，默认首列。", en="Denominator label, default first column."),
        "alternative": dict(zh="与 1 比较，可选 less、greater 或默认 two-sided。",
                            en="Compare to 1 using less, greater or the default two-sided."),
        "confidence": dict(zh="置信水平，大于 0 且小于 1，默认 0.95。",
                           en="Confidence strictly between zero and one, default 0.95."),
    }
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "variance_comparison"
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
                raise ValueError(f"Unrecognized variance_comparison measurements for {name}")
            records = json.loads(evidence)["cases"]
            if (LIBRARY["version"] != "1.0.0" or len(records) != 156
                    or any(case["conclusion"] != "pass" for case in records)):
                raise ValueError("Expected matched variance ratio comparison records")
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
