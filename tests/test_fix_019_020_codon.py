"""Regression tests for FIX-019 (lost terminal stop) and FIX-020 (native motifs veto swaps)."""

from __future__ import annotations

from src.task.step.steps._codon_design_utils import (
    AA_CODONS,
    CODON_TABLE,
    STOP_CODONS,
    forbidden_hits,
    forbidden_site_starts,
    gc_fraction,
    harmonize,
    max_homopolymer,
    optimize,
    translate,
)
from src.task.step.steps._sequence_common import encode_sequences
from src.task.step.steps.codon_gc_harmonize import CodonGcHarmonizeStep
from src.task.step.steps.codon_optimize import CodonOptimizeStep


class Ctx(dict):
    def __init__(self, task_dir=None, **params):
        super().__init__()
        self.step_params = params
        if task_dir is not None:
            self.task_dir = str(task_dir)


SENSE_CODONS = sorted(codon for codon, amino_acid in CODON_TABLE.items() if amino_acid != "*")
REFERENCE_MOTIFS = ["GAATTC", "GGATCC", "AAGCTT", "GCGGCCGC", "TCTAGA", "GTCGAC", "CTGCAG"]


def _reference_sequences():
    sequences = []
    for rotation in range(5):
        codons = SENSE_CODONS[rotation:] + SENSE_CODONS[:rotation]
        sequences.append("".join(codons) + "TAA")
    return sequences


REFERENCE_SEQUENCES = _reference_sequences()
# Every sense codon appears exactly once per reference, so every synonymous
# codon carries the same usage weight; the reference set only supplies codon
# coverage, not a biological bias.
WEIGHTS = {codon: 1.0 for codon in SENSE_CODONS}


def _form(sequences, alphabet):
    length = max(len(sequence) for sequence in sequences)
    return encode_sequences(
        list(sequences),
        "sequence",
        "position",
        alphabet,
        labels={
            "sequence": {f"seq{index}": index for index in range(len(sequences))},
            "position": {str(index): index for index in range(length)},
        },
    )


def _run_optimize(protein):
    ctx = Ctx()
    CodonOptimizeStep().run(ctx, [_form([protein], "protein"), _form(REFERENCE_SEQUENCES, "dna")])
    return ctx["codon_optimize"]


def _run_harmonize(cds, target_gc=0.5):
    ctx = Ctx(target_gc=target_gc)
    CodonGcHarmonizeStep().run(ctx, [_form([cds], "dna"), _form(REFERENCE_SEQUENCES, "dna")])
    return ctx["codon_gc_harmonize"]


def _native_motif_cds():
    """A 276 nt CDS that natively contains AAGCTT and TCTAGA in every block."""
    block = "AAGCTT" + "TCTAGA" + "GCCGCC" + "GGTGGT" + "CCGCCG"
    return "ATG" + block * 9 + "TAA"


def _legacy_harmonize(sequence, weights, target_gc, motifs=(), max_run=6, rounds=200):
    """Pre-fix algorithm, kept verbatim to prove the no-motif path is unchanged."""
    dna = list(sequence.upper())
    length = len(dna)
    if length == 0:
        return ""
    for _ in range(rounds):
        current = gc_fraction("".join(dna))
        if abs(current - target_gc) < 0.005:
            break
        want_gc = current < target_gc
        best = None
        for index in range(0, length - 2, 3):
            codon = "".join(dna[index:index + 3])
            amino_acid = CODON_TABLE.get(codon)
            if amino_acid in (None, "*", "M", "W"):
                continue
            for alternative in AA_CODONS[amino_acid]:
                if alternative == codon:
                    continue
                alt_gc = sum(1 for base in alternative if base in "GC")
                cur_gc = sum(1 for base in codon if base in "GC")
                if want_gc and alt_gc <= cur_gc:
                    continue
                if not want_gc and alt_gc >= cur_gc:
                    continue
                candidate = "".join(dna[:index]) + alternative + "".join(dna[index + 3:])
                if forbidden_hits(candidate, motifs):
                    continue
                limit = max(max_run, max_homopolymer("".join(dna)))
                if max_run and max_homopolymer(candidate) > limit:
                    continue
                loss = weights.get(codon, 0.0) - weights.get(alternative, 0.0)
                gain = abs(alt_gc - cur_gc)
                score = (round(loss, 6), -gain, alternative)
                if best is None or score < best[0]:
                    best = (score, index, alternative)
        if best is None:
            break
        _, index, alternative = best
        dna[index:index + 3] = list(alternative)
    return "".join(dna)


def test_optimize_restores_terminal_stop_codon():
    protein = "MKTLLILAVAAAGGGSSSTT*"
    out = _run_optimize(protein)
    dna = out.info["sequences"][0]
    residues = protein[:-1]
    assert len(dna) == 3 * (len(residues) + 1)
    assert dna[-3:] in STOP_CODONS
    assert translate(dna) == protein
    metrics = out.info["metrics"]["seq0"]
    assert metrics["length_bp"] == len(dna) == out.info["length_bp"]
    assert metrics["ends_with_stop"] is True


def test_optimize_does_not_append_stop_without_terminal_star():
    protein = "MKTLLILAVAAAGGGSSSTT"
    out = _run_optimize(protein)
    dna = out.info["sequences"][0]
    assert len(dna) == 3 * len(protein)
    assert dna[-3:] not in STOP_CODONS
    assert translate(dna) == protein


def test_optimize_honours_preferred_stop_codon():
    dna = optimize("MKT*", WEIGHTS, (), (0.4, 0.6), 6, stop_codon="TGA")
    assert dna.endswith("TGA")
    assert translate(dna) == "MKT*"


def test_gc_harmonize_changes_native_motif_cds_and_keeps_stop():
    native = _native_motif_cds()
    assert forbidden_hits(native, REFERENCE_MOTIFS) > 0
    out = _run_harmonize(native)
    harmonised = out.info["sequences"][0]
    before = gc_fraction(native)
    after = gc_fraction(harmonised)
    assert len(harmonised) == len(native)
    assert harmonised[-3:] == "TAA"
    assert harmonised != native
    assert sum(left != right for left, right in zip(native, harmonised)) >= 10
    assert abs(after - 0.5) < abs(before - 0.5) - 0.1
    assert translate(harmonised) == translate(native)


def test_harmonize_never_creates_new_forbidden_sites():
    native = _native_motif_cds()
    harmonised = harmonize(native, WEIGHTS, 0.5, REFERENCE_MOTIFS, 6)
    new_sites = forbidden_site_starts(harmonised, REFERENCE_MOTIFS) - forbidden_site_starts(
        native, REFERENCE_MOTIFS
    )
    assert new_sites == set()
    assert forbidden_hits(harmonised, REFERENCE_MOTIFS) <= forbidden_hits(native, REFERENCE_MOTIFS)
    assert harmonised != native


def test_harmonize_without_motifs_matches_previous_algorithm():
    sequence = _native_motif_cds()
    actual = harmonize(sequence, WEIGHTS, 0.5, (), 6)
    expected = _legacy_harmonize(sequence, WEIGHTS, 0.5, (), 6)
    assert actual == expected
    assert actual != sequence
