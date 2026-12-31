"""Audit regression tests: ``liftover_intervals`` must follow UCSC chain semantics.

The historical implementation took the last chain that started before the
position and never considered any other chain, so a peak covered only by an
earlier / lower-scoring chain was reported unmapped (85 of 5,066 on the real
chr22 test data).  These tests pin the standard behaviour: among all chains
whose aligned blocks contain the position, the highest-scoring chain wins, and
an interval is mapped when both ends map to the same target sequence/strand.
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from src.core.files import FileArtifact
from src.core.forms import Form
from src.task.step.steps.liftover_intervals import LiftoverIntervalsStep
from src.task.step.steps._liftover_utils import ChainIndex, coverage_rows, load_chain

T55 = Path(r"D:/OperonSI Studio/OperonSI/workspace/T55-genome-annotation-variants")
CHAIN = T55 / "input" / "derived" / "hg19ToHg38.over.chain.gz"
PEAKS = T55 / "input" / "peaks_chr22.csv"


@pytest.fixture(scope="module")
def chains():
    assert CHAIN.is_file(), f"missing real chain file: {CHAIN}"
    return load_chain(CHAIN)


@pytest.fixture(scope="module")
def peaks():
    assert PEAKS.is_file(), f"missing real peak file: {PEAKS}"
    with PEAKS.open(encoding="utf-8", newline="") as handle:
        return [
            (row["chrom"], int(row["start"]), int(row["end"]))
            for row in csv.DictReader(handle)
        ]


def _oracle_base(chains, chrom, position):
    """Independent brute-force mapping: scan every chain's blocks explicitly."""
    best = None
    for chain in chains:
        if chain["t_name"] != chrom:
            continue
        if not (chain["t_start"] <= position < chain["t_end"]):
            continue
        block_start = chain["t_start"]
        q_block_start = chain["q_start"]
        for size, dt, dq in chain["blocks"]:
            if block_start <= position < block_start + size:
                offset = position - block_start
                q_position = q_block_start + offset
                if chain["q_strand"] == "-":
                    q_position = chain["q_size"] - 1 - q_position
                candidate = (chain["score"], q_position, chain["q_name"], chain["q_strand"])
                if best is None or candidate[0] > best[0]:
                    best = candidate
                break
            block_start += size + dt
            q_block_start += size + dq
    return best


def _oracle_interval(chains, chrom, start, end):
    first = _oracle_base(chains, chrom, start)
    last = _oracle_base(chains, chrom, end - 1)
    if first is None or last is None:
        return None
    if first[2] != last[2] or first[3] != last[3]:
        return None
    return first[2], min(first[1], last[1]), max(first[1], last[1]) + 1, first[3]


def test_chain_index_chooses_best_scoring_chain(tmp_path):
    """A later-starting, lower-scoring chain must not shadow the best chain."""
    chain_file = tmp_path / "scores.over.chain"
    chain_file.write_text(
        "chain 900 chrT 1000 + 100 300 chrQ 500 + 400 500 1\n"
        "100\n"
        "\n"
        "chain 100 chrT 1000 + 150 200 chrQ 500 + 10 60 2\n"
        "50\n"
        "\n",
        encoding="utf-8",
    )
    index = ChainIndex(load_chain(chain_file))
    # Both chains align base 160; the old code picked the later-starting chain
    # (score 100), the standard rule picks the score-900 chain.
    assert index.map_base("chrT", 160) == ("chrQ", 460, "+", index.chains[0])
    # Base 120 is aligned by the high-scoring chain only.
    assert index.map_base("chrT", 120) == ("chrQ", 420, "+", index.chains[0])


def test_gap_falls_back_to_another_chain_and_unmapped_when_none(tmp_path):
    chain_file = tmp_path / "gaps.over.chain"
    chain_file.write_text(
        # High score but base 150 sits in the 20 bp gap between its blocks.
        "chain 900 chrT 1000 + 100 240 chrQ 500 + 400 540 1\n"
        "40 20 20\n"
        "40\n"
        "\n"
        # Low score, but it aligns the whole span.
        "chain 100 chrT 1000 + 100 300 chrQ 500 + 10 210 2\n"
        "200\n"
        "\n",
        encoding="utf-8",
    )
    index = ChainIndex(load_chain(chain_file))
    assert index.map_base("chrT", 150) == ("chrQ", 60, "+", index.chains[1])
    # A position aligned by nothing at all is unmapped.
    assert index.map_base("chrT", 900) is None
    assert index.map_base("chrM", 100) is None


def test_real_peaks_reach_chain_coverage_scale(chains, peaks):
    index = ChainIndex(chains)
    coverage = coverage_rows(chains, "chr22")[0]
    assert coverage["n_chains"] == 20
    assert coverage["covered_bp"] == 34_887_309
    mapped = sum(
        1 for chrom, start, end in peaks if index.map_interval(chrom, start, end) is not None
    )
    # The audit measured 1,505 chain-covered peaks; the old lookup mapped 85.
    assert mapped == 1505
    assert mapped > 10 * 85


@pytest.mark.parametrize("limit", [60, 600])
def test_operator_matches_independent_oracle(chains, peaks, limit):
    index = ChainIndex(chains)
    subset = peaks[:limit]
    agree = 0
    mapped = 0
    for chrom, start, end in subset:
        produced = index.map_interval(chrom, start, end)
        expected = _oracle_interval(chains, chrom, start, end)
        if produced is None:
            assert expected is None, (chrom, start, end, expected)
            continue
        mapped += 1
        assert expected is not None, (chrom, start, end, produced)
        assert produced[0] == expected[0]
        assert produced[1] == expected[1]
        assert produced[2] == expected[2]
        assert produced[3] == expected[3]
        agree += 1
    assert agree == mapped


class _Encoder:
    def __init__(self, mapping):
        self.inverse = mapping


class _Context(dict):
    def __init__(self, task_dir, params):
        super().__init__()
        self.task_dir = Path(task_dir)
        self.step_params = params


def _interval_form(rows):
    data = np.asarray(
        [[0.0, float(start), float(end)] for _, start, end in rows], dtype=float
    )
    labels = {
        "region": {f"peak{i}": i for i in range(len(rows))},
        "field": {"chrom": 0, "chromStart": 1, "chromEnd": 2},
    }
    form = Form(data=data, dims=["region", "field"], labels=labels, info={})
    form.info["encoders"] = {"field": {"chrom": _Encoder({0: "chr22"})}}
    return form


def test_operator_writes_beds_and_reports_counts(tmp_path, peaks):
    subset = peaks[:60]
    step = LiftoverIntervalsStep()
    ctx = _Context(tmp_path, {"output": "lifted"})
    step.run(ctx, [_interval_form(subset), FileArtifact("chain", {"chain": str(CHAIN)}, info={})])
    artifact = ctx["lifted"]
    assert artifact.files["mapped"].endswith("lifted.mapped.bed")
    index = ChainIndex(load_chain(CHAIN))
    n_mapped = sum(
        1
        for chrom, start, end in subset
        if index.map_interval(chrom, start, end) is not None
    )
    assert artifact.info["n_intervals"] == 60
    assert artifact.info["n_mapped"] == n_mapped
    assert artifact.info["n_unmapped"] == 60 - n_mapped
    mapped_lines = Path(artifact.files["mapped"]).read_text(encoding="utf-8").splitlines()
    unmapped_lines = Path(artifact.files["unmapped"]).read_text(encoding="utf-8").splitlines()
    assert len(mapped_lines) == n_mapped
    assert len(unmapped_lines) == 60 - n_mapped
    assert step.export(ctx)["n_mapped"] == n_mapped
