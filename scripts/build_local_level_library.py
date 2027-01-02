"""Build the local level library per docs/protocol/operator-library.md."""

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


LIBRARY = {"name": "operonsi-local-level", "version": "1.0.0"}
SOURCES = ROOT / "library" / "local_level"
METHODS = {"kalman_local_level": "Local level Kalman filter", "kalman_smoother": "Local level Kalman smoother"}
MEASUREMENTS = {
    "kalman_local_level": "e0b55b70a31af71e2e721a47954d9c878b4458ba4f6c08e0a9b5fcff65fe7aeb",
    "kalman_smoother": "9caa12177af919cb8d39fd5aa3249c16fdb78b0dd2cfad2e355ab9883d25e402"
}


def source(name):
    if name not in METHODS:
        raise ValueError("Unknown local level operator")
    body = (SOURCES / "state.py").read_bytes()
    smooth = name == "kalman_smoother"
    variances = ("process_var", "obs_var") if smooth else ("process_variance", "observation_variance")
    parameters = {k: {"type": "string", "required": False} for k in ("row_dim", "field_dim", "value_label")}
    for key in (*variances, "initial_mean", "initial_variance"):
        parameters[key] = {"type": "number", "required": False}
    entry = f"\n\nPARAMETERS = {parameters!r}\n\n\ndef run(inputs, params):\n    return _run(inputs, params, {smooth})\n"
    body += entry.encode()
    check_imports(ast.parse(body), assets=())
    return body


def declaration(name):
    fields = {}
    for statement in ast.parse(source(name)).body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id in {"PARAMETERS", "INPUTS", "OUTPUTS"}:
                fields[target.id.lower()] = ast.literal_eval(statement.value)
    return dict(id="local_level." + name, title=METHODS[name], entry=name + ".operator.run",
                **fields, **runtime_declaration())


def metadata(name):
    meta = operator_declaration(declaration(name), LIBRARY)
    validate_declaration(meta)
    return meta


def description(name, meta):
    key = LIBRARY["name"], LIBRARY["version"], meta["operator_id"]
    smooth = name == "kalman_smoother"
    q, r = ("process_var", "obs_var") if smooth else ("process_variance", "observation_variance")
    if smooth:
        purpose = dict(zh="报告滤波和 Rauch–Tung–Striebel 平滑的均值与方差。默认首期先验方差为观测方差。",
                       en="Filtered and Rauch–Tung–Striebel smoothed means and variances. "
                          "Default prior variance at time zero equals the observation variance.")
    else:
        purpose = dict(zh="报告从零开始的时序、观测、滤波均值和方差、创新与增益。默认首期先验方差为 1 加过程方差。",
                       en="Zero-based time, observations, filtered mean and variance, innovation and gain. "
                          "Default prior variance at time zero is one plus the process variance.")
    behavior = dict(
        zh="按行序处理一个等间隔数值序列。采用随机游走和独立高斯噪声。参数方差为正，单位是观测单位的平方。"
           "限未编码、未变换的水平值，若声明表示方式则接受 raw、table 和 counts。多个变量时须明确选列。"
           "默认首期先验均值取首个观测，该期参与更新，条件对数似然从下一期开始。显式指定先验时也计入首期。"
           "缺失时只预测，创新为空，增益为零。至少一次观测。首期缺失须提供先验。"
           "保留行标识、行注释和相应编码。替换变量，移除旧的数值属性与列注释。表格导出可能丢失注释、编码和日志。"
           "拒绝溢出或次正规数相对舍入误差大于 1e-15 的输出。不估计参数，未核验不等间隔观测或多变量模型。",
        en="One equally spaced numeric series in row order. Assume a random walk and independent Gaussian noise. "
           "Use positive variances in squared observation units. Select an unencoded, untransformed level. "
           "Accept raw, table or counts if a representation is supplied. Name the column for multivariate input. "
           "By default use the first observation as prior mean and update with it, scoring subsequent observations "
           "only. With an explicit prior, score from time zero. Predict only at missing rows with null innovation "
           "and zero gain. Require at least one observation and a prior for a missing first observation. "
           "Preserve row IDs, annotations and their encoders. Replace columns and remove column and value properties. "
           "Tables can lose annotations, encoders and logs. Reject overflow and subnormal outputs with relative "
           "rounding error above 1e-15. No parameter fitting, irregular spacing or multivariate model.")
    hints = {
        "row_dim": dict(zh="时序轴，默认 row。", en="Time axis, default row."),
        "field_dim": dict(zh="变量轴，默认 field。", en="Variable axis, default field."),
        "value_label": dict(zh="序列所在列，单列时可省。", en="Series column, optional for one column."),
        q: dict(zh="每步过程方差，默认 1。", en="Process variance per step, default 1."),
        r: dict(zh="观测方差，默认 1。", en="Observation variance, default 1."),
        "initial_mean": dict(zh="首期更新前的先验均值，须同时给出方差。", en="Prior mean at time zero. Supply both prior parameters."),
        "initial_variance": dict(zh="首期更新前的正先验方差。", en="Positive prior variance at time zero before updating."),
    }
    properties = {"representation", "encoders", "transform", "method", "normal_score", "lower", "upper",
                  "ploidy", "alphabet", "missing_code"}
    actions = dict(depends=properties, writes={"missing_code"}, updates={"encoders"},
                   removes=properties - {"missing_code"})
    return documentation._markdown(key, meta, (purpose, behavior, hints), actions, set(), _form_info.catalog())


def build(out, measurements=SOURCES):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "local_level"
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
                raise ValueError(f"Unrecognized local_level measurements for {name}")
            records = json.loads(evidence)["cases"]
            if len(records) != 202 or any(item["conclusion"] != "pass" for item in records):
                raise ValueError("Expected checked local level measurements")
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
