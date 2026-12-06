<!-- operon:generated -->
# CRISPR array detection

## Purpose

> Detect CRISPR arrays with a mismatch-tolerant repeat search under the standard
> repeat and spacer constraints, reporting per-repeat mismatch counts and a score.

## Method

The default detector is self-contained (numpy only) and follows the standard
CRISPR-array definition:

- repeat length 23-55 bp;
- spacer length 26-72 bp;
- at least `min_repeats` repeats (default 3);
- each repeat differs from the array consensus by at most `max_mismatches`
  bases (default 2).

Exact 10-mer seeds are enumerated inside the spacer window, a consistent repeat
length is chosen for each seed pair, the array is extended in both directions
against the first pair's consensus, and the consensus is refined by majority
vote before repeats above the mismatch budget are dropped. Overlapping
candidates are collapsed, so a phase-shifted or divergent sequence is not forced
into one array.

## Inputs and outputs

Kind: `operator`. Operator ID: `crispr_array_detect`.
Input count: `1`.

The input is a Form of sequence codes (one row per sequence, one column per
position). The output has one row per array and these columns:

| column | meaning |
| --- | --- |
| `start` | 1-based start of the first repeat |
| `end` | 1-based end of the last repeat (inclusive) |
| `length` | `end - start + 1` |
| `n_repeats` | number of repeats kept in the array |
| `repeat_length` | consensus repeat length |
| `spacer_length` | first spacer length |
| `score` | `n_repeats * identity`, `identity = 1 - total_mismatches / (n_repeats * repeat_length)` |
| `mean_mismatches` | mean mismatches per repeat |

`info["arrays"]` carries the per-array consensus and the position and mismatch
count of every repeat, so a caller can filter on `score` and inspect each copy.

## Parameter guidance

The adjacent parameter JSON owns defaults, valid choices, ranges and required
fields. Request the generated `parameters` section and `parameters_schema` for
the exact interface; do not infer parameter names from prose.
Saved routes keep their own parameter values independently of current defaults.

## Legacy minced path

If `minced_path` is set explicitly, the operator runs that minced executable and
emits the original six columns (`start`, `end`, `length`, `n_repeats`,
`repeat_length`, `spacer_length`). This path is deprecated: it requires an
external binary and cannot report scores or per-repeat mismatches. Leave
`minced_path` empty to use the built-in detector.

## Interpretation

Check output metadata and labels before downstream analysis. The declared output
contract describes the representation; it does not establish biological validity
or statistical assumptions for a particular dataset.

## Runtime environment

Declared Python requirements: `numpy>=1.24`. Prepare them explicitly in the selected execution environment; registration and application startup do not install them.

Runs in the shared Operon interpreter.

## Limitations

Declared memory modes: full. Operon retains the existing planner, disk-backed
inputs and emergency spill behavior; full-mode operators still require their
declared working set. The search is quadratic in the number of repeat
candidates inside a sequence, so very long contigs cost more time; it is exact
for the stated constraints but does not model CRISPR subtype-specific rules or
degenerate repeat families that differ from the consensus by more than
`max_mismatches`.

## Source

Implementation: `src/task/step/steps/crispr_array_detect.py` (`CrisprArrayDetectStep`).
