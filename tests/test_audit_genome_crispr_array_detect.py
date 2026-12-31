"""Audit tests for the T55 CRISPR array detector (audit item 4).

The real fixture is the E. coli K-12 genome shipped with the T55 task. The two
canonical arrays at 2.877 Mb and 2.904 Mb are the ones the T55 audit compared
against minced; the built-in detector must find both without an external binary,
respect the standard repeat/spacer constraints, and expose a score plus the
per-repeat positions and mismatch counts.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from src.task.step.steps._sequence_common import encode_sequences
from src.task.step.steps.crispr_array_detect import (
    CrisprArrayDetectStep,
    detect_arrays,
)

WORKSPACE = Path(r"D:/OperonSI Studio/OperonSI/workspace")
GENOME = WORKSPACE / "T55-genome-annotation-variants/input/ecoli_k12_genome.fasta"
WINDOW_START = 2_865_000
WINDOW_END = 2_906_000

pytestmark = pytest.mark.skipif(
    not GENOME.is_file(), reason=f"real E. coli genome not found at {GENOME}"
)


def _load_window() -> str:
    sequence = "".join(
        line.strip() for line in GENOME.read_text(encoding="utf-8").splitlines()
        if not line.startswith(">")
    ).upper()
    assert len(sequence) > WINDOW_END
    return sequence[WINDOW_START:WINDOW_END]


class _Context(dict):
    """Minimal Context stand-in: the step reads its parameters from here."""

    def __init__(self, params: dict) -> None:
        super().__init__()
        self.step_params = params


def _run_builtin(sequence: str) -> object:
    form = encode_sequences([sequence], "sequence", "position", "dna")
    step = CrisprArrayDetectStep()
    context = _Context({"output": "arrays"})
    step.run(context, [form])
    return context["arrays"]


def _detect() -> list[dict]:
    return detect_arrays(_load_window(), min_repeats=3, max_mismatches=2)


def test_builtin_detector_finds_both_ecoli_arrays() -> None:
    arrays = _detect()
    assert len(arrays) == 2, [(a["start"] + WINDOW_START, a["n_repeats"]) for a in arrays]
    first, second = arrays
    # The audit's 13-repeat call was a composite of two repeat families; the
    # 3-mismatch copy at 2877701 and the phase-shifted tail are excluded.
    assert first["start"] + WINDOW_START == 2_877_762
    assert first["end"] + WINDOW_START == 2_878_463
    assert first["n_repeats"] == 12
    assert first["repeat_length"] == 29
    assert first["spacer_length"] == 32
    # Array 2 starts one conserved spacer base before the minced 28-mer; the
    # repeat/spacer boundary is not identifiable from periodicity alone when
    # the spacer prefix is conserved across copies, so the reported consensus is
    # the minced 28-mer with that one leading base. Both satisfy the standard
    # repeat/spacer constraints.
    assert second["start"] + WINDOW_START == 2_904_013
    assert second["n_repeats"] == 7
    assert 28 <= second["repeat_length"] <= 29
    assert second["spacer_length"] == 61 - second["repeat_length"]
    assert second["consensus_repeat"].endswith("GGTTTATCCCCGCTGGCGCGGGGAACAC")


def test_score_and_per_repeat_positions() -> None:
    first = _detect()[0]
    positions = [p + WINDOW_START for p in first["positions"]]
    mismatches = [repeat["mismatches"] for repeat in first["repeats"]]
    assert positions[0] == 2_877_762
    assert positions[-1] == 2_878_435
    assert 2_877_701 not in positions  # 3 mismatches: outside the 2-mismatch budget
    assert mismatches == [1, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    assert all(m <= 2 for m in mismatches)
    identity = 1.0 - sum(mismatches) / (first["n_repeats"] * first["repeat_length"])
    assert first["score"] == pytest.approx(first["n_repeats"] * identity, abs=1e-12)
    assert first["score"] == pytest.approx(11.896551724137932, abs=1e-9)
    assert first["length"] == first["end"] - first["start"] + 1
    assert first["consensus_repeat"] == "CGGTTTATCCCCGCTGGCGCGGGGAACTC"


def test_detector_respects_standard_constraints() -> None:
    arrays = _detect()
    assert arrays
    for array in arrays:
        assert 23 <= array["repeat_length"] <= 55
        assert 26 <= array["spacer_length"] <= 72
        assert array["n_repeats"] >= 3
        assert isinstance(array["score"], float)
        assert 0.0 < array["score"] <= array["n_repeats"]
        assert 0.0 <= array["mean_mismatches"] <= 2.0
        assert len(array["repeats"]) == array["n_repeats"]
        assert len(array["positions"]) == array["n_repeats"]


def test_run_outputs_score_column_end_to_end() -> None:
    out = _run_builtin(_load_window())
    assert out.dims == ["array", "statistic"]
    columns = [c for c, _ in sorted(out.labels["statistic"].items(), key=lambda kv: kv[1])]
    assert columns == [
        "start", "end", "length", "n_repeats", "repeat_length",
        "spacer_length", "score", "mean_mismatches",
    ]
    assert out.data.shape == (2, 8)
    assert out.info["source"] == "builtin-repeat-search"
    assert out.info["n_arrays"] == 2
    assert list(out.labels["array"]) == ["array=1", "array=2"]
    # start column is 1-based inside the supplied sequence, so the global
    # 1-based coordinate is simply start + WINDOW_START
    first_start = 2_877_762 - WINDOW_START
    assert out.data[0, 0] == pytest.approx(first_start)
    assert out.data[0, 6] > 11.0
    assert out.info["arrays"][0]["start"] == first_start


def test_real_repeat_tolerates_two_mismatches() -> None:
    """A five-copy array built from the real E. coli repeat must survive 2 mismatches."""

    window = _load_window()
    # copies 3..7 of the first E. coli array are exact (0 mismatches), so a
    # five-copy slice is a deterministic fixture.
    # 0-based start of the first repeat is 12_761 in this window (the reported
    # 1-based start is 12_762); copies 3..7 have 61 bp spacing and 0 mismatches.
    base = 12_761 + 2 * 61
    unit = window[base : base + 4 * 61 + 29]
    mutated = list(unit)
    for offset in (4, 17):
        position = 2 * 61 + offset
        mutated[position] = "A" if mutated[position] != "A" else "C"
    sequence = "TTTT" + "".join(mutated) + "GGGG"
    arrays = detect_arrays(sequence)
    assert len(arrays) == 1, arrays
    array = arrays[0]
    assert array["n_repeats"] == 5
    assert array["repeat_length"] == 29
    assert array["spacer_length"] == 32
    total = sum(repeat_info["mismatches"] for repeat_info in array["repeats"])
    assert total == 2
    identity = 1.0 - total / (array["n_repeats"] * array["repeat_length"])
    assert array["score"] == pytest.approx(5 * identity, abs=1e-12)
    assert all(repeat_info["mismatches"] <= 2 for repeat_info in array["repeats"])


def test_short_sequence_returns_no_array() -> None:
    assert detect_arrays("ACGTACGTACGT") == []


def test_parameter_schema_defaults_to_builtin_detector() -> None:
    import json

    path = (
        Path(__file__).resolve().parents[1]
        / "library/seed/src/task/step/steps"
        / "crispr_array_detect.CrisprArrayDetectStep.parameters.json"
    )
    schema = json.loads(path.read_text(encoding="utf-8"))
    properties = schema["properties"]
    assert properties["minced_path"]["default"] == ""
    assert properties["max_mismatches"]["default"] == 2
    assert properties["min_repeats"]["default"] == 3
    assert schema["additionalProperties"] is False
