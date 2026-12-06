"""Tests for FIX-025: AMRFinderPlus mode/alphabet validation.

T55 fed a nucleotide genome FASTA into ``amrfinder_plus`` with
``mode=protein``; AMRFinderPlus aborted with the confusing
``*** ERROR *** Protein sequences looks like a nucleotide sequences``.
The operator now validates the decoded alphabet against the requested mode
before it resolves the database or launches the tool.
"""
import pytest

from src.core import StepError
from src.task.step.steps import amrfinder_plus
from src.task.step.steps._sequence_common import encode_sequences
from src.task.step.steps.amrfinder_plus import AmrfinderPlusStep


class Ctx(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params


def _hit():
    return {
        "query": "query1",
        "contig": "query1",
        "start": 1.0,
        "stop": 10.0,
        "strand": "+",
        "gene": "blaTEST",
        "name": "test protein",
        "scope": "core",
        "type": "AMR",
        "subtype": "AMR",
        "class": "BETA-LACTAM",
        "subclass": "BETA-LACTAM",
        "method": "EXACTX",
        "target_length": 10.0,
        "reference_length": 10.0,
        "coverage": 100.0,
        "identity": 99.0,
        "alignment_length": 10.0,
        "accession": "TEST0001",
        "closest": "test",
    }


def test_protein_mode_rejects_nucleotide_input():
    form = encode_sequences(
        ["ATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG"], "sequence", "position", "dna"
    )
    ctx = Ctx({"mode": "protein", "output": "hits"})
    with pytest.raises(StepError) as excinfo:
        AmrfinderPlusStep().run(ctx, [form])
    message = str(excinfo.value)
    assert "mode=protein" in message
    assert "nucleotide" in message
    assert "mode=nucleotide" in message
    assert "looks like a nucleotide sequences" not in message
    assert "hits" not in ctx


def test_protein_mode_rejects_rna_input():
    form = encode_sequences(["AUGGCC"], "sequence", "position", "rna")
    ctx = Ctx({"mode": "protein", "output": "hits"})
    with pytest.raises(StepError) as excinfo:
        AmrfinderPlusStep().run(ctx, [form])
    message = str(excinfo.value)
    assert "mode=protein" in message
    assert "alphabet 'rna'" in message
    assert "looks like a nucleotide sequences" not in message


def test_nucleotide_mode_rejects_protein_input():
    form = encode_sequences(["MKVLAAGIVG"], "sequence", "position", "protein")
    ctx = Ctx({"mode": "nucleotide", "output": "hits"})
    with pytest.raises(StepError) as excinfo:
        AmrfinderPlusStep().run(ctx, [form])
    message = str(excinfo.value)
    assert "mode=nucleotide" in message
    assert "protein" in message
    assert "use mode=protein" in message
    assert "looks like a nucleotide sequences" not in message


def test_protein_mode_uses_amrfinder_protein_path(monkeypatch, tmp_path):
    form = encode_sequences(["MKVLAAGIVG"], "sequence", "position", "protein")
    captured = {}

    def fake_run(binary, database, fasta, *, mode, organism="", threads=1, timeout=1800.0):
        captured["mode"] = mode
        captured["fasta_name"] = fasta.name
        captured["header"] = fasta.read_text(encoding="utf-8").splitlines()[0]
        return [_hit()]

    monkeypatch.setattr(amrfinder_plus, "run_amrfinder", fake_run)
    ctx = Ctx({"mode": "protein", "output": "hits", "database_dir": str(tmp_path)})
    AmrfinderPlusStep().run(ctx, [form])

    out = ctx["hits"]
    assert captured["mode"] == "protein"
    assert captured["fasta_name"] == "proteins.faa"
    assert captured["header"] == ">query1"
    assert out.data.shape == (1, len(amrfinder_plus._STATISTICS))
    assert out.info["mode"] == "protein"
    assert out.info["hits"][0]["gene"] == "blaTEST"


def test_nucleotide_mode_uses_amrfinder_nucleotide_path(monkeypatch, tmp_path):
    form = encode_sequences(["ATGGCC"], "sequence", "position", "dna")
    captured = {}

    def fake_run(binary, database, fasta, *, mode, organism="", threads=1, timeout=1800.0):
        captured["mode"] = mode
        captured["fasta_name"] = fasta.name
        return []

    monkeypatch.setattr(amrfinder_plus, "run_amrfinder", fake_run)
    ctx = Ctx({"mode": "nucleotide", "output": "hits", "database_dir": str(tmp_path)})
    AmrfinderPlusStep().run(ctx, [form])

    out = ctx["hits"]
    assert captured["mode"] == "nucleotide"
    assert captured["fasta_name"] == "contigs.fna"
    assert out.data.shape == (0, len(amrfinder_plus._STATISTICS))


def test_alphabet_is_inferred_when_form_does_not_declare_it(monkeypatch, tmp_path):
    form = encode_sequences(["MKVLAAGIVG"], "sequence", "position", "protein")
    form.info.pop("alphabet", None)
    captured = {}

    def fake_run(binary, database, fasta, *, mode, organism="", threads=1, timeout=1800.0):
        captured["mode"] = mode
        return []

    monkeypatch.setattr(amrfinder_plus, "run_amrfinder", fake_run)
    ctx = Ctx({"mode": "protein", "output": "hits", "database_dir": str(tmp_path)})
    AmrfinderPlusStep().run(ctx, [form])
    assert captured["mode"] == "protein"
