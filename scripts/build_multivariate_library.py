"""Stage self-contained multivariate diagnostics per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-multivariate", "version": "1.0.0"}
SOURCES = ROOT / "library" / "multivariate"
METHODS = {
    "mauchly_test": "Mauchly covariance sphericity",
    "mardia_test": "Mardia multivariate normality",
}
MEASUREMENTS = {
    "mauchly_test": "e51ef0aff3991da39a678fce3b40afd45bc8a2852ab597ca1d3ae6f265e6962c",
    "mardia_test": "15b163017c686783b90e84e4a35dbe2b133ad1421d28dcb550379ab1b658b318"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown multivariate diagnostic")
    stats = SOURCES.parent / "statistics"
    paths = [SOURCES / "_sample.py", SOURCES / (name + ".py"), stats / "_tails.py", stats / "_chi.py"]
    body = "\n\n\n".join(p.read_text(encoding="utf-8").rstrip() for p in paths)
    body += "\n"
    check_imports(ast.parse(body), assets=())
    return body.encode("utf-8")


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="multivariate." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    if name == "mauchly_test":
        purpose = dict(
            zh="用 Mauchly 检验判断协方差矩阵是否与单位阵成比例。直接检验原始变量，使用二阶卡方近似。"
               "要求至少三个量纲可比的变量，样本数大于变量数，不能有缺失值。",
            en="Test whether covariance is proportional to the identity using Mauchly W, identity contrasts and "
               "the second-order chi-square approximation. Use at least three commensurate variables, more samples "
               "than variables, and no missing cells.")
    else:
        purpose = dict(
            zh="计算 Mardia 多元偏度和峰度。按完整行计算，协方差分母为 n−1。偏度给出常规和小样本校正，峰度用双侧概率。"
               "至少两个变量，完整行数至少比变量数多二。",
            en="Compute Mardia skewness and kurtosis from complete rows using sample covariance with divisor n−1. "
               "Report ordinary and small-sample skewness tests and a two-sided kurtosis test. Use at least two "
               "variables and at least two more complete observations than variables.")
    behavior = dict(
        zh="输入为独立观测的连续数值矩阵，可转置。拒绝编码类别和奇异协方差。近似概率以多元正态为原假设条件，"
           "极小概率可能下溢为零，W 或非零卡方统计量低于双精度范围时拒绝计算。统计表仅保留空缺失标记。日志列出变量、保留与剔除的样本标识及统计值。",
        en="Supply independent observations of continuous variables in either orientation. Reject coded data and "
           "singular covariance. Approximations assume multivariate normality under the null. Tiny tails may underflow "
           "to zero. Reject underflow of W or a nonzero Mauchly chi-square. The statistic table retains only the null marker. The log lists variables, retained and excluded "
           "sample identifiers and statistics.")
    hints = {
        "sample_dim": dict(zh="观测维度，默认 sample。", en="Observation axis, default sample."),
        "feature_dim": dict(zh="变量维度，默认 feature。", en="Variable axis, default feature."),
    }
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet"}
    actions = dict(depends=properties | {"missing_code"}, writes={"missing_code"}, updates=set(), removes=properties)
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "multivariate"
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
                raise ValueError(f"Unrecognized multivariate measurements for {name}")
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
