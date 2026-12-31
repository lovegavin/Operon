"""CRISPR array detection with a mismatch-tolerant repeat search.

The default detector is self-contained (numpy only): it seeds candidate repeat
pairs with exact 10-mers inside the classical spacer window, derives the
conserved repeat length from the pairwise mismatch profile (merging the at most
``max_mismatches`` mutated bases into one conserved block), extends the array in
both directions under the standard CRISPR constraints (repeat 23-55 bp, spacer
26-72 bp, >=3 repeats) and reports a score plus the per-repeat positions and
mismatch counts.

The legacy ``minced`` external-tool path is still available when ``minced_path``
is passed explicitly, but it is deprecated and produces the original six-column
output. Omitting ``minced_path`` selects the built-in detector.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np

from src.core import Form, StepError
from src.task.context import Context
from src.task.step.base import Step
from src.task.step.steps._sequence_common import decode_sequences

_COLUMNS = (
    "start",
    "end",
    "length",
    "n_repeats",
    "repeat_length",
    "spacer_length",
    "score",
    "mean_mismatches",
)
_LEGACY_COLUMNS = _COLUMNS[:6]
_MIN_REPEAT = 23
_MAX_REPEAT = 55
_MIN_SPACER = 26
_MAX_SPACER = 72
_SEED = 10
# Several seed offsets guarantee that a pair of repeats with at most two
# mismatches still shares one exact 10-mer: two mismatches can spoil at most two
# of the four windows.
_SEED_OFFSETS = (0, 6, 12, 18)

_HEADER = re.compile(r"^CRISPR\s+(\d+)\s+Range:\s*(\d+)\s*-\s*(\d+)", re.IGNORECASE)
_ROW = re.compile(
    r"^(\d+)\s+([ACGTNacgtn]+)\s+([ACGTNacgtn]+)\s+\[\s*(\d+)\s*,\s*(\d+)\s*\]"
)
# minced prints the terminal repeat without a spacer and without the
# ``[repeat, spacer]`` block; keep it so the repeat count matches the report.
_TERMINAL = re.compile(r"^(\d+)\s+([ACGTNacgtn]+)\s*$")


def write_fasta(sequences: list[str], path: Path) -> None:
    lines: list[str] = []
    for index, sequence in enumerate(sequences):
        lines.append(f">sequence{index + 1}")
        for start in range(0, len(sequence), 70):
            lines.append(sequence[start : start + 70])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def tool_environment(binary: str) -> dict:
    """prepend the tool directory so minced can exec its bundled ``java``."""

    env = dict(os.environ)
    folder = str(Path(binary).expanduser().absolute().parent)
    env["PATH"] = folder + os.pathsep + env.get("PATH", "")
    return env


def parse_crisprs(text: str, sequence_names: list[str]) -> list[dict]:
    """Parse minced's ``.crisprs`` text into array records (legacy path)."""

    arrays: list[dict] = []
    current: dict | None = None
    for raw in text.splitlines():
        line = raw.rstrip("\n")
        header = _HEADER.match(line.strip())
        if header:
            current = {
                "array": int(header.group(1)),
                "start": int(header.group(2)),
                "end": int(header.group(3)),
                "rows": [],
            }
            arrays.append(current)
            continue
        if current is None:
            continue
        row = _ROW.match(line.strip())
        if row:
            current["rows"].append(
                {
                    "position": int(row.group(1)),
                    "repeat": row.group(2).upper(),
                    "spacer": row.group(3).upper(),
                    "repeat_length": int(row.group(4)),
                    "spacer_length": int(row.group(5)),
                }
            )
            continue
        terminal = _TERMINAL.match(line.strip())
        if terminal:
            current["rows"].append(
                {
                    "position": int(terminal.group(1)),
                    "repeat": terminal.group(2).upper(),
                    "spacer": "",
                    "repeat_length": 0,
                    "spacer_length": 0,
                }
            )
    for index, array in enumerate(arrays):
        rows = array.pop("rows")
        repeat_length = next(
            (row["repeat_length"] for row in rows if row["repeat_length"]), 0
        )
        spacer_length = next(
            (row["spacer_length"] for row in rows if row["spacer_length"]), 0
        )
        for row in rows:
            if not row["repeat_length"]:
                row["repeat_length"] = repeat_length
            if not row["spacer_length"]:
                row["spacer_length"] = spacer_length
        array["sequence"] = sequence_names[0] if sequence_names else ""
        array["n_repeats"] = len(rows)
        array["length"] = array["end"] - array["start"] + 1
        array["repeat_length"] = repeat_length
        array["spacer_length"] = spacer_length
        repeats = [row["repeat"] for row in rows if row["repeat"]]
        array["consensus_repeat"] = (
            Counter(repeats).most_common(1)[0][0] if repeats else ""
        )
        array["positions"] = [row["position"] for row in rows]
        array["repeats"] = [
            {"position": row["position"], "mismatches": 0} for row in rows
        ]
        array["matches"] = len(rows)
        array["index"] = index
    return arrays


def run_minced(
    binary: str,
    sequences: list[str],
    *,
    min_repeats: int = 3,
    timeout: float = 300.0,
) -> list[dict]:
    """Run minced on the sequences and return parsed arrays (legacy path)."""

    with tempfile.TemporaryDirectory(prefix="minced_") as tmp:
        folder = Path(tmp)
        fasta = folder / "input.fna"
        write_fasta(sequences, fasta)
        output = folder / "arrays.crisprs"
        launcher = (
            [sys.executable, binary]
            if str(binary).lower().endswith(".py")
            else [binary]
        )
        command = [
            *launcher,
            "-minNR",
            str(max(1, int(min_repeats))),
            str(fasta),
            str(output),
        ]
        try:
            completed = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=tool_environment(binary),
            )
        except FileNotFoundError as error:
            raise StepError(f"crispr_array_detect: '{binary}' was not found") from error
        except subprocess.TimeoutExpired as error:
            raise StepError(
                f"crispr_array_detect: minced timed out after {timeout:.0f} s"
            ) from error
        if completed.returncode != 0:
            tail = (completed.stderr or completed.stdout or "").strip().splitlines()
            raise StepError(
                "crispr_array_detect: minced failed with exit code "
                f"{completed.returncode}: {' | '.join(tail[-3:])}"
            )
        text = (
            output.read_text(encoding="utf-8", errors="replace")
            if output.is_file()
            else ""
        )
        names = [f"sequence{index + 1}" for index in range(len(sequences))]
        arrays = parse_crisprs(text, names)
    return arrays


def _mismatches(left: str, right: str) -> int:
    return sum(1 for a, b in zip(left, right) if a != b)


def _seed_pairs(codes: np.ndarray) -> list[tuple[int, int]]:
    """Return candidate (left, right) repeat starts separated by a spacer window."""

    if codes.size < _SEED:
        return []
    windows = np.lib.stride_tricks.sliding_window_view(codes, _SEED)
    pairs: dict[tuple[int, int], None] = {}
    for offset in _SEED_OFFSETS:
        block = windows[offset:]
        available = block.shape[0]
        if available <= 0:
            continue
        for distance in range(_MIN_REPEAT + _MIN_SPACER, _MAX_REPEAT + _MAX_SPACER + 1):
            if distance >= available:
                break
            equal = np.all(block[: available - distance] == block[distance:], axis=1)
            for index in np.nonzero(equal)[0]:
                pair = (int(index) + offset, int(index) + offset + distance)
                pairs[pair] = None
    return list(pairs)


def _circular_runs(flags: np.ndarray) -> list[tuple[int, int]]:
    """Return (start, length) runs of True over a circular boolean array."""

    size = int(flags.size)
    if size == 0 or not flags.any():
        return []
    if flags.all():
        return [(0, size)]
    first = int(np.nonzero(~flags)[0][0])
    rotated = np.roll(flags, -first)
    runs: list[tuple[int, int]] = []
    index = 0
    while index < size:
        if not rotated[index]:
            index += 1
            continue
        end = index
        while end < size and rotated[end]:
            end += 1
        runs.append(((first + index) % size, end - index))
        index = end
    return runs


def _conserved_block(
    sequence: str, left: int, period: int, max_mismatches: int
) -> tuple[int, int] | None:
    """Find the conserved repeat block between copies one period apart.

    Several consecutive copies are compared position by position over a whole
    period. Aligned copy pairs are kept (a pair that straddles a spacing drift
    matches far less often and is discarded), and a position counts as
    conserved when the majority of the kept pairs agree there. The conserved
    repeat is then the longest circular run of conserved positions; spacer
    positions are divergent and stay outside it. Returns
    ``(repeat_length, phase_start)`` where ``phase_start`` is the offset of the
    repeat start relative to ``left``.
    """

    pairs = []
    for step in range(-3, 4):
        start = left + step * period
        end = start + period
        if start < 0 or end + period > len(sequence):
            continue
        window = np.frombuffer(
            (sequence[start:end] + sequence[end : end + period]).encode(
                "ascii", "replace"
            ),
            dtype=np.uint8,
        )
        pairs.append(window[:period] == window[period:])
    if not pairs:
        return None
    rates = [float(pair.mean()) for pair in pairs]
    best_rate = max(rates)
    aligned = [
        pair for pair, rate in zip(pairs, rates) if rate >= 0.7 * best_rate
    ]
    if len(aligned) > 1:
        fraction = np.mean(np.stack(aligned), axis=0)
        runs = _circular_runs(fraction >= 0.5)
        # A position mutated in half of the copies can dip just below the
        # majority threshold; bridge isolated single-base gaps so the repeat
        # block is not split in two.
        max_gap = 1
    else:
        runs = _circular_runs(aligned[0])
        # Treat the at most max_mismatches mutated bases as gaps.
        max_gap = max(1, max_mismatches)
    if not runs:
        return None
    best_length = 0
    best_start = 0
    count = len(runs)
    for index, (start, length) in enumerate(runs):
        total = length
        cursor = (index + 1) % count
        while total < period and count > 1 and cursor != index:
            next_start, next_length = runs[cursor]
            gap = (next_start - (start + total)) % period
            if 1 <= gap <= max_gap and total + gap + next_length <= period:
                total += gap + next_length
                cursor = (cursor + 1) % count
            else:
                break
        if total > best_length:
            best_length = total
            best_start = start
    return best_length, best_start


def _majority(sequence: str, starts: list[int], length: int) -> str:
    columns: list[str] = []
    for offset in range(length):
        counts: dict[str, int] = {}
        for start in starts:
            base = sequence[start + offset]
            counts[base] = counts.get(base, 0) + 1
        columns.append(max(counts.items(), key=lambda item: (item[1], item[0]))[0])
    return "".join(columns)


def _extend(
    sequence: str, starts: list[int], length: int, max_mismatches: int
) -> list[int]:
    """Grow the array left and right from its conserved seed copies."""

    starts = sorted(set(starts))
    consensus = _majority(sequence, starts, length)

    def choose(candidates: range, prefer_small: bool) -> int | None:
        best: tuple[tuple[int, int], int] | None = None
        for start in candidates:
            if start < 0 or start + length > len(sequence):
                continue
            mm = _mismatches(sequence[start : start + length], consensus)
            if mm > max_mismatches:
                continue
            key = (mm, start if prefer_small else -start)
            if best is None or key < best[0]:
                best = (key, start)
        return None if best is None else best[1]

    position = starts[-1]
    while True:
        candidate = choose(
            range(position + length + _MIN_SPACER, position + length + _MAX_SPACER + 1),
            prefer_small=True,
        )
        if candidate is None:
            break
        starts.append(candidate)
        position = candidate
    position = starts[0]
    while True:
        candidate = choose(
            range(position - length - _MAX_SPACER, position - length - _MIN_SPACER + 1),
            prefer_small=False,
        )
        if candidate is None:
            break
        starts.insert(0, candidate)
        position = candidate
    return starts


def _refine(
    sequence: str, starts: list[int], length: int, max_mismatches: int
) -> tuple[str, list[int], list[int]]:
    """Majority-vote consensus and per-repeat mismatch counts."""

    consensus = _majority(sequence, starts, length)
    kept: list[int] = []
    mms: list[int] = []
    for start in starts:
        mm = _mismatches(sequence[start : start + length], consensus)
        if mm <= max_mismatches:
            kept.append(start)
            mms.append(mm)
    return consensus, kept, mms


def detect_arrays(
    sequence: str, *, min_repeats: int = 3, max_mismatches: int = 2
) -> list[dict]:
    """Detect CRISPR arrays in one nucleotide sequence (standard constraints)."""

    sequence = sequence.upper()
    if len(sequence) < 2 * _MIN_REPEAT + _MIN_SPACER:
        return []
    codes = np.frombuffer(sequence.encode("ascii", "replace"), dtype=np.uint8)
    found: dict[tuple[int, ...], tuple[int, list[int], list[int], str]] = {}
    for left, right in _seed_pairs(codes):
        period = right - left
        block = _conserved_block(sequence, left, period, max_mismatches)
        if block is None:
            continue
        length, phase = block
        spacer = period - length
        if not (_MIN_REPEAT <= length <= _MAX_REPEAT):
            continue
        if not (_MIN_SPACER <= spacer <= _MAX_SPACER):
            continue
        base = left + phase
        seeds = [
            base + step * period
            for step in range(-4, 5)
            if 0 <= base + step * period and base + step * period + length <= len(sequence)
        ]
        if len(seeds) < 2:
            continue
        starts = _extend(sequence, seeds, length, max_mismatches)
        if len(starts) < min_repeats:
            continue
        consensus, kept, mms = _refine(sequence, starts, length, max_mismatches)
        if len(kept) < min_repeats:
            continue
        key = tuple(kept)
        score = len(kept) * length - sum(mms)
        previous = found.get(key)
        if previous is None or score > previous[0] * len(previous[1]) - sum(previous[2]):
            found[key] = (length, kept, mms, consensus)

    # A conserved spacer prefix can inflate the repeat block by one or two
    # bases; re-score shorter lengths and keep whichever explains the most
    # bases across the most copies.
    refined = []
    for length, kept, mms, consensus in found.values():
        best = (len(kept) * length - sum(mms), length, kept, mms, consensus)
        for trim in (1, 2):
            shorter = length - trim
            if shorter < _MIN_REPEAT:
                break
            # The ambiguous bases sit at the start of the conserved block (a
            # conserved spacer prefix), so trim them from the block head.
            shifted = [start + trim for start in kept]
            starts = _extend(sequence, shifted, shorter, max_mismatches)
            if len(starts) < min_repeats:
                continue
            candidate_consensus, candidate_kept, candidate_mms = _refine(
                sequence, starts, shorter, max_mismatches
            )
            if len(candidate_kept) < min_repeats:
                continue
            saved = len(candidate_kept) * shorter - sum(candidate_mms)
            if saved > best[0]:
                best = (
                    saved,
                    shorter,
                    candidate_kept,
                    candidate_mms,
                    candidate_consensus,
                )
        refined.append(best[1:])
    found.clear()

    candidates: list[dict] = []
    for length, kept, mms, consensus in refined:
        count = len(kept)
        identity = 1.0 - sum(mms) / (count * length)
        candidates.append(
            {
                "start": kept[0] + 1,
                "end": kept[-1] + length,
                "length": kept[-1] + length - kept[0],
                "n_repeats": count,
                "repeat_length": length,
                "spacer_length": kept[1] - kept[0] - length,
                "score": count * identity,
                "identity": identity,
                "mean_mismatches": sum(mms) / count,
                "consensus_repeat": consensus,
                "positions": [start + 1 for start in kept],
                "repeats": [
                    {"position": start + 1, "mismatches": mm}
                    for start, mm in zip(kept, mms)
                ],
            }
        )
    candidates.sort(
        key=lambda item: (
            -item["n_repeats"],
            -item["score"] * item["repeat_length"],
            -item["repeat_length"],
        )
    )
    accepted: list[dict] = []
    for array in candidates:
        width = array["end"] - array["start"]
        if any(
            min(other["end"], array["end"]) - max(other["start"], array["start"])
            > 0.5 * min(width, other["end"] - other["start"])
            for other in accepted
        ):
            continue
        accepted.append(array)
    accepted.sort(key=lambda item: item["start"])
    for index, array in enumerate(accepted):
        array["index"] = index
    return accepted


class CrisprArrayDetectStep(Step):
    provider = "operonsi-core"
    parameters_file = "crispr_array_detect.CrisprArrayDetectStep.parameters.json"

    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        "protocol_version": 1,
        "id": "crispr_array_detect",
        "version": "1.0.0",
        "kind": "operator",
        "title": "CRISPR array detection",
        "description": (
            "Detect CRISPR arrays with a mismatch-tolerant repeat search under the "
            "standard repeat/spacer length constraints, and report repeat counts, "
            "repeat/spacer lengths, per-repeat mismatch counts and a score."
        ),
        "category": "Genome",
        "icon": "Dna",
        "contracts": {
            "version": 1,
            "inputs": [
                {
                    "version": 1,
                    "numeric": True,
                    "dims": [{"param": "sequence_dim"}, {"param": "position_dim"}],
                    "labels": [],
                    "parallel": [],
                    "ndim": 2,
                    "info": {
                        "representation": {"type": "string", "const": "sequence_codes"}
                    },
                }
            ],
            "output": {
                "mode": "declare",
                "schema": {
                    "ndim": 2,
                    "numeric": True,
                    "info_open": True,
                    "axis_info_open": True,
                    "info": {"missing_code": {"type": ["number", "null"]}},
                },
            },
        },
        "resources": {
            "memory_modes": ["full"],
            "estimate": "estimate_memory",
        },
        "dependencies": ["numpy>=1.24"],
        "dependency_imports": [],
        "inputs_arity": 1,
        "outputs": [],
        "output_parameter": "output",
    }

    def run(self, ctx: Context, inputs) -> None:
        params = ctx.step_params
        out_name = params.get("output", self.name)
        sequences = decode_sequences(
            inputs[0],
            str(params.get("sequence_dim", "sequence")),
            str(params.get("position_dim", "position")),
        )
        if not sequences:
            raise StepError("crispr_array_detect: the input carries no sequence")
        min_repeats = int(params.get("min_repeats", 3) or 3)
        max_mismatches = int(params.get("max_mismatches", 2) or 2)
        requested = str(params.get("minced_path") or "").strip()
        if requested:
            # Legacy compatibility: an explicitly configured external binary
            # still drives the original six-column output.
            resolved = shutil.which(requested) or (
                requested if Path(requested).is_file() else ""
            )
            if not resolved:
                raise StepError(
                    "crispr_array_detect: the minced executable was not found; set "
                    "minced_path to its location (or leave it empty to use the built-in detector)"
                )
            arrays = run_minced(
                resolved,
                sequences,
                min_repeats=min_repeats,
                timeout=float(params.get("timeout_seconds", 300)),
            )
            columns = _LEGACY_COLUMNS
            source = "minced"
        else:
            columns = _COLUMNS
            source = "builtin-repeat-search"
            arrays = []
            for sequence_index, sequence in enumerate(sequences):
                for array in detect_arrays(
                    sequence, min_repeats=min_repeats, max_mismatches=max_mismatches
                ):
                    array = dict(array)
                    array["array"] = len(arrays) + 1
                    array["sequence"] = f"sequence{sequence_index + 1}"
                    arrays.append(array)
        rows: list[list[float]] = []
        labels: dict[str, int] = {}
        for array in arrays:
            name = f"array={array['array']}"
            labels[name] = len(rows)
            rows.append([float(array[column]) for column in columns])
        data = (
            np.asarray(rows, dtype=np.float32)
            if rows
            else np.zeros((0, len(columns)), dtype=np.float32)
        )
        ctx[out_name] = Form(
            data=data,
            dims=["array", "statistic"],
            labels={
                "array": labels,
                "statistic": {name: index for index, name in enumerate(columns)},
            },
            info={
                "missing_code": np.nan,
                "source": source,
                "algorithm": (
                    "mismatch-tolerant repeat search: exact 10-mer seeds inside the "
                    "spacer window, conserved-block repeat length, consensus "
                    "refinement, repeat 23-55 bp, spacer 26-72 bp, at least "
                    "min_repeats repeats, at most max_mismatches mismatches per repeat"
                ),
                "min_repeats": min_repeats,
                "max_mismatches": max_mismatches,
                "repeat_length_range": [_MIN_REPEAT, _MAX_REPEAT],
                "spacer_length_range": [_MIN_SPACER, _MAX_SPACER],
                "score_definition": (
                    "n_repeats * identity, identity = 1 - total_mismatches / "
                    "(n_repeats * repeat_length)"
                ),
                "n_arrays": len(arrays),
                "arrays": arrays,
            },
        )
        self._export_data = {
            "output": out_name,
            "n_arrays": len(arrays),
            "source": source,
            "arrays": [
                {
                    "start": array["start"],
                    "end": array["end"],
                    "n_repeats": array["n_repeats"],
                    "repeat_length": array["repeat_length"],
                    "spacer_length": array["spacer_length"],
                    "consensus_repeat": array.get("consensus_repeat", ""),
                    "score": array.get("score"),
                    "mean_mismatches": array.get("mean_mismatches"),
                }
                for array in arrays
            ],
        }

    def export(self, ctx) -> dict:
        return getattr(self, "_export_data", {})
