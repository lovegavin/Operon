"""Audit regression for T53 prs_af_filter: retained set + per-variant columns."""
import csv
import os
from pathlib import Path

import numpy as np
import pytest

from src.core import FileArtifact, Form
from src.task.step.steps.prs_af_filter import PrsAfFilterStep


WORKSPACE = Path(os.environ.get("OPERONSI_WORKSPACE", r"D:/OperonSI Studio/OperonSI/workspace"))
TASK = WORKSPACE / "T53-popgen-1kgp"
VCF = TASK / "input/derived/chr22_2911.vcf"
WEIGHTS = TASK / "input/prs_weights.csv"


class Ctx(dict):
    @property
    def step_params(self):
        return self


def _parse_vcf(path):
    """Independent GT dosage parser (no shared operator helpers)."""
    records = {}
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("#"):
                continue
            fields = line.rstrip("\n").split("\t")
            chrom, pos, vid = fields[0], int(fields[1]), fields[2]
            alts = fields[4].split(",")
            label = vid if vid not in {"", ".", "NA", "N/A"} else f"{chrom}:{pos}:{alts[0]}"
            gt_index = fields[8].split(":").index("GT")
            dosages = []
            for sample in fields[9:]:
                alleles = sample.split(":")[gt_index].replace("|", "/").split("/")
                if any(a == "." for a in alleles):
                    dosages.append(np.nan)
                else:
                    dosages.append(sum(1 for a in alleles if a != "0"))
            dosages = np.asarray(dosages, dtype=float)
            finite = np.isfinite(dosages)
            maf = min(np.nanmean(dosages) / 2.0, 1.0 - np.nanmean(dosages) / 2.0)
            records[label] = {
                "pos": pos,
                "alt": alts[0],
                "maf": float(maf),
                "missing_rate": float(1.0 - finite.mean()),
            }
    return records


def _load_weights(records):
    by_pos_alt = {(int(rec["pos"]), rec["alt"]): label for label, rec in records.items()}
    names, betas = [], []
    seen = set()
    with WEIGHTS.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            pos, _ref, alt = row["variant"].split(":")
            label = by_pos_alt[(int(pos), alt)]
            if label in seen:
                continue
            seen.add(label)
            names.append(label)
            betas.append(float(row["weight"]))
    return names, np.asarray(betas, dtype=float)


def _weight_form(names, betas):
    return Form(
        data=betas.reshape(-1, 1),
        dims=["variant", "statistic"],
        labels={"variant": {name: i for i, name in enumerate(names)},
                "statistic": {"weight": 0}},
    )


def _run(names, betas, min_maf, vcf=VCF, max_missing=1.0):
    ctx = Ctx(output="filtered", variant_dim="variant", statistic_dim="statistic",
              weight_label="weight", min_maf=min_maf, max_missing_rate=max_missing)
    artifact = FileArtifact("vcf", {"genotypes": str(vcf)}, info={})
    PrsAfFilterStep().run(ctx, [artifact, _weight_form(names, betas)])
    return ctx["filtered"]


@pytest.fixture(scope="module")
def data():
    if not VCF.exists() or not WEIGHTS.exists():
        pytest.skip(f"T53 real data not found at {VCF} / {WEIGHTS}")
    records = _parse_vcf(VCF)
    names, betas = _load_weights(records)
    return records, names, betas


def test_retained_set_matches_independent_maf_filter(data):
    records, names, betas = data
    for threshold, expected in ((0.05, 2552), (0.01, 2877)):
        out = _run(names, betas, threshold)
        kept = set(out.labels["variant"])
        independent = {name for name in names if records[name]["maf"] >= threshold}
        assert kept == independent, f"retained set differs at min_maf={threshold}"
        assert abs(len(kept) - expected) <= 3, f"kept {len(kept)} vs acceptance {expected}"


def test_output_carries_maf_missing_rate_and_reason(data):
    records, names, betas = data
    out = _run(names, betas, 0.05)
    assert list(out.labels["statistic"].keys()) == ["weight", "maf", "missing_rate", "drop_reason"]
    weight_col = out.labels["statistic"]["weight"]
    maf_col = out.labels["statistic"]["maf"]
    missing_col = out.labels["statistic"]["missing_rate"]
    reason_col = out.labels["statistic"]["drop_reason"]
    assert out.data.shape == (len(out.labels["variant"]), 4)
    beta_by_name = dict(zip(names, betas))
    for name, index in out.labels["variant"].items():
        record = records[name]
        assert abs(out.data[index, maf_col] - record["maf"]) < 1e-12
        assert abs(out.data[index, missing_col] - record["missing_rate"]) < 1e-12
        assert out.data[index, reason_col] == 0.0
        assert abs(out.data[index, weight_col] - beta_by_name[name]) < 1e-12
    assert np.isfinite(out.data).all()
    # The T53 genotype matrix contains no missing calls, so the honest value of
    # every retained variant's missing_rate is 0.0 (the column is computed, not
    # hard-coded; see test_missing_rate_detects_missing_calls).
    assert np.all(out.data[:, missing_col] == 0.0)


def test_info_audit_covers_every_input_variant(data):
    records, names, betas = data
    out = _run(names, betas, 0.05)
    audit = out.info["variants"]
    assert len(audit) == len(names)
    by_variant = {row["variant"]: row for row in audit}
    assert set(by_variant) == set(names)
    for name, row in by_variant.items():
        if name in out.labels["variant"]:
            assert row["drop_reason"] == "kept"
        else:
            assert row["drop_reason"] == "dropped_maf"
            assert row["maf"] is not None and row["maf"] < 0.05
    assert out.info["drop_reason_codes"]["0"] == "kept"
    assert out.info["n_kept"] == len(out.labels["variant"])
    assert (out.info["n_kept"] + out.info["n_dropped_rare"]
            + out.info["n_dropped_missing"] == len(names))


def test_missing_rate_detects_missing_calls(data, tmp_path):
    """Derive a VCF with missing calls from the real one and check the column responds."""
    _records, names, betas = data
    lines = VCF.read_text(encoding="utf-8").splitlines()
    header = [line for line in lines if line.startswith("#")]
    body = [line for line in lines if not line.startswith("#")]
    damaged = []
    for row_index, line in enumerate(body):
        fields = line.split("\t")
        if row_index < 5:
            for sample_index in range(9, 19):
                gt_field = fields[sample_index].split(":")
                gt_field[0] = "."
                fields[sample_index] = ":".join(gt_field)
        damaged.append("\t".join(fields))
    target = tmp_path / "chr22_damaged.vcf"
    target.write_text("\n".join(header + damaged) + "\n", encoding="utf-8")
    out = _run(names, betas, 0.0, vcf=target, max_missing=0.01)
    assert out.info["n_dropped_missing"] >= 5
    dropped = [row for row in out.info["variants"]
               if row["drop_reason"] == "dropped_missing_rate"]
    assert len(dropped) >= 5
    assert all(abs(row["missing_rate"] - 10.0 / 150.0) < 1e-12 for row in dropped)
    kept_names = set(out.labels["variant"])
    for name in [row["variant"] for row in dropped]:
        assert name not in kept_names
