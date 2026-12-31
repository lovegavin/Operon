"""Build external reference inputs for docs/protocol/operator.md. Run in a test-only environment."""

from hashlib import sha256
from itertools import combinations
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory


PACKAGE = "kappaGold_0.4.0.tar.gz"
PINS = {
    PACKAGE: "27baa6613c99ed32fac4a08108064c448f822174ee06120367a3af5bd8fe7f12",
    "InsectSprays.csv": "d2957ac85b1cb22230d244e0cd06f41280cd7e918a0032c8c0d7578b9f53bfe8",
    "ToothGrowth.csv": "b35e084a98731429169eb9b216c9b904e8b9ea127707b741bb8fc146354c26fe",
}
R_SCRIPT = Path(__file__).with_suffix(".R")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def build(folder, dest):
    import numpy as np
    import pandas as pd
    import scikit_posthocs as sp
    import scipy
    import statsmodels

    assert {key: digest(folder / key) for key in PINS} == PINS
    dest.mkdir()
    with TemporaryDirectory() as tmp:
        source = Path(tmp)
        (source / "ToothGrowth.csv").write_bytes((folder / "ToothGrowth.csv").read_bytes())
        with tarfile.open(folder / PACKAGE) as archive:
            for name in ("SC_test", "diagnoses"):
                member = archive.getmember(f"kappaGold/data/{name}.rda")
                assert member.isfile()
                (source / (name + ".rda")).write_bytes(archive.extractfile(member).read())
        command = [os.environ.get("OPERONSI_QVALUE_R", "R"), "--vanilla", "--slave", "-f", str(R_SCRIPT),
                   "--args", str(source), str(dest)]
        output = subprocess.run(command, check=True, text=True, stdout=subprocess.PIPE, timeout=90)
    versions, answers = output.stdout.splitlines()
    r, qvalue = versions.split()
    values = list(map(float, answers.split(",")))
    assert len(values) == 7
    df = pd.read_csv(folder / "InsectSprays.csv")
    order = list("FEDCBA")
    groups = [df.loc[df.spray == name, "count"].tolist() for name in order]
    assert list(map(len, groups)) == [12]*6
    tests = {}
    for name, reference in [("dunn", sp.posthoc_dunn), ("conover", sp.posthoc_conover)]:
        p = reference(groups, p_adjust=None, sort=False)
        assert list(p) == list(p.index) == list(range(1, 7))
        assert np.array_equal(p.values.T, p.values)
        tests[name] = [float(p.iloc[i, j]) for i, j in combinations(range(6), 2)]
    controls = dict(inputs=PINS, r_script=digest(R_SCRIPT), generator=digest(Path(__file__)),
                    versions=dict(R=r, qvalue=qvalue, scikit_posthocs=sp.__version__, scipy=scipy.__version__,
                                  statsmodels=statsmodels.__version__, pandas=pd.__version__, numpy=np.__version__),
                    exports={f.name: digest(f) for f in dest.glob("*.csv")},
                    tooth=dict(welch=values[:3], pi0=values[3], q=values[4:]),
                    sprays=dict(order=order, counts=groups, p=tests))
    with (dest / "references.json").open("x", encoding="utf-8", newline="\n") as f:
        json.dump(controls, f, sort_keys=True, indent=2, allow_nan=False)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with Python assertions enabled")
    build(*(Path(p).resolve() for p in sys.argv[1:]))
