"""Package each independent comparison per docs/protocol/operator-library.md."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from scripts.build_operator_runtime import runtime_declaration
from operonsi.libraries.package import build_library_wheel, canonical_json_bytes
from scripts.build_official_library import inspect_wheel, stage_files, stage_operator

LIBRARY = {"name": "operonsi-statistics", "version": "1.5.1"}
SOURCES = ROOT / "library/statistics"
ADJUSTMENTS = {"bh_adjust": "Benjamini-Hochberg adjusted p-values",
               "bonferroni": "Bonferroni adjusted p-values",
               "by_adjust": "Benjamini-Yekutieli adjusted p-values",
               "holm_adjust": "Holm adjusted p-values"}
EXACT = {"fisher_exact": "Fisher's exact test for independent samples",
         "mcnemar": "Exact McNemar test for paired binary observations",
         "sign_test": "Exact sign test for paired differences"}
OBSERVATIONS = {
    "ttest_one_sample": ("One-sample t-test", ("_beta", "_t")),
    "ttest_paired": ("Paired t-test", ("_beta", "_t")),
    "ttest_independent": ("Student or Welch independent two-sample t-test", ("_beta", "_t")),
    "anova": ("One-way ANOVA for independent groups with equal variances", ("_beta", "_anova")),
    "welch_anova": ("Welch one-way ANOVA for independent groups", ("_beta",)),
    "levene": ("Levene test of equal group variances", ("_beta", "_anova")),
    "bartlett": ("Bartlett test of equal variances for independent normal groups", ("_chi",)),
    "var_test": ("F-test of the ratio of two independent normal population variances", ("_beta",)),
    "kruskal": ("Kruskal-Wallis rank test with tie correction and chi-square approximation", ("_ranks", "_chi")),
    "friedman": ("Friedman rank test for complete blocks with tie correction and chi-square approximation", ("_ranks", "_chi")),
    "mann_whitney": ("Mann-Whitney U test with tie correction, normal approximation and continuity correction", ("_ranks", "_chi")),
}
NORMALITY = {
    "agostino_test": ("D'Agostino skewness test", ("_moments", "_skew_z", "_chi", "_normal_tail")),
    "anscombe_test": ("Anscombe-Glynn kurtosis test", ("_moments", "_kurtosis_z", "_chi", "_normal_tail")),
    "normaltest": ("D'Agostino-Pearson omnibus normality test", ("_moments", "_skew_z", "_kurtosis_z", "_chi")),
    "jarque_bera": ("Jarque-Bera normality test", ("_moments", "_chi")),
}
COLUMN_TESTS = {**OBSERVATIONS, **NORMALITY}
CONTINGENCY = {"chi_square": "Pearson chi-square test of independence for 2 by 2 tables",
               "g_test": "Likelihood-ratio test of independence for 2 by 2 tables"}
TITLES = {**ADJUSTMENTS, **EXACT, **{name: row[0] for name, row in COLUMN_TESTS.items()}, **CONTINGENCY}
MEMBERS = {"1.0.0": tuple(ADJUSTMENTS), "1.1.0": (*ADJUSTMENTS, *EXACT),
           "1.2.0": (*ADJUSTMENTS, *EXACT, *OBSERVATIONS), "1.3.0": (*ADJUSTMENTS, *EXACT, *COLUMN_TESTS),
           "1.4.0": tuple(TITLES), "1.5.0": tuple(TITLES), "1.5.1": tuple(TITLES)}


def source(name):
    if name not in TITLES:
        raise ValueError("Unknown statistical method")
    # Each frozen entry contains the actual shared checks and only its own calculation.
    method = (SOURCES / (name + ".py")).read_text(encoding="utf-8")
    if name in COLUMN_TESTS:
        parts = [(SOURCES / (stem + ".py")).read_text(encoding="utf-8")
                 for stem in ("_observations", "_tails", *COLUMN_TESTS[name][1])]
        return "\n\n".join([*parts, method]).encode()
    if name in CONTINGENCY:
        parts = [(SOURCES / (stem + ".py")).read_text(encoding="utf-8")
                 for stem in ("_count_inputs", "_tails", "_chi", "_contingency")]
        return "\n\n".join([*parts, method]).encode()
    if name in EXACT:
        parts = [(SOURCES / (stem + ".py")).read_text(encoding="utf-8") for stem in ("_count_inputs", "_exact")]
        if name in ("mcnemar", "sign_test"):
            parts.append((SOURCES / "_symmetric.py").read_text(encoding="utf-8"))
        return "\n\n".join([*parts, method]).encode()
    common = (SOURCES / "_family.py").read_text(encoding="utf-8")
    entry = f'def run(inputs, params):\n    return _family(inputs, params, "{name}", adjust)\n'
    return (common + "\n\n" + method + "\n\n" + entry).encode()


def declaration(name, scratch, dest):
    path = scratch / (name + ".py")
    with path.open("xb") as out:
        out.write(source(name))
    fields = stage_operator(path, dest, {"PARAMETERS", "INPUTS", "OUTPUTS"})
    return dict(id="statistics." + name, title=TITLES[name], entry=name + ".operator.run",
                inputs=fields["INPUTS"], outputs=fields["OUTPUTS"], parameters=fields["PARAMETERS"],
                **runtime_declaration())


def build(out, *, version=LIBRARY["version"]):
    if version != LIBRARY["version"]:
        raise ValueError("Use the preserved original wheel for an earlier statistics release")
    library = dict(LIBRARY, version=version)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        scratch = Path(tmp)
        dest = scratch / "library"
        dest.mkdir()
        operators = []
        for name in sorted(MEMBERS[version]):
            item = declaration(name, scratch, dest)
            stage_files(SOURCES / (name + ".py"), dest, item, library)
            operators.append(item)
        (dest / "library.json").write_bytes(canonical_json_bytes(dict(library=library, operators=operators)))
        return Path(build_library_wheel(dest, out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--version", choices=[LIBRARY["version"]], default=LIBRARY["version"])
    args = parser.parse_args()
    print(json.dumps(inspect_wheel(build(args.out, version=args.version), index=None), sort_keys=True))
