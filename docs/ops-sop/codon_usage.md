---
id: codon_usage
kind: operator
title: Codon usage
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.codon_usage:CodonUsageStep
category: Omics
env: core
verified_verdict: full
sop_version: 1
verified_jobs:
  - exec-01c77935452b4eb29a096fd4a1c427e8
verified_tasks:
  - T04-protein-family-conservation
updated: 2026-11-29
---

# codon_usage - codon counts and frequencies

## 0. Contract

`codon_usage` reads one 2-D `sequence_codes` Form (axis 0 = sequences, axis 1 = nucleotide
positions), walks each row in steps of three from a configurable reading frame, and returns a 64-row
Form indexed by codon with two columns: `count` and `frequency`. It computes **nothing else** - no RSCU,
no relative adaptiveness, no CAI, no GC3s, no reference set - and it never raises for a malformed
sequence: ambiguous codons, trailing partial codons and interior gaps are removed silently.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `codon_usage` |
| kind | `operator` |
| title | `Codon usage` |
| version | `1.0.0` (library implementation version `1.0.4`) |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| entry point | `src.task.step.steps.codon_usage:CodonUsageStep` |
| canonical source | `library/seed/src/task/step/steps/codon_usage.py` |
| category | `Omics` |
| provider | `operon-core` |
| environment | `core` |
| declared dependencies | none |

The whole algorithm is 77 lines (`library/seed/src/task/step/steps/codon_usage.py`), with the codon
table and the decoding helper imported from `library/seed/src/task/step/steps/_sequence_common.py`.

## 2. Ports, forms and metadata

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | 2-D `[sequence, position]`, names taken from `sequence_dim`/`position_dim` | none required | `form`, numeric `true`, `info.representation` must be `"sequence_codes"` | yes, arity exactly 1 | `Step 'codon_usage' expects 1 inputs, got N` (`src/task/runner.py:215-225`) |
| out | 2-D `["codon", "statistic"]` | `codon`: all 64 codons in alphabetical order (`AAA`, `AAC`, ...); `statistic`: `{"count": 0, "frequency": 1}` | `form`, numeric, `float32` | produced automatically | missing registration: `declared output 'output' did not register it` |

The output is always `64 x 2`; codons that never occur are present with `count = 0` and
`frequency = 0.0` (`library/seed/src/task/step/steps/codon_usage.py:55,65-71`). Codes are integers on
the input side: the reader stores one integer per base position, so a "sequence" is a numeric row.

Input info required by the decoder:

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `representation` | reader | yes | must be `"sequence_codes"` |
| `alphabet_map` | reader | yes | `{code: character}`; decoded characters are upper-cased and `U` is rewritten to `T` |
| `unknown_code` | reader | no | code treated as `N`; falls back to the module default |
| `missing_code` | reader | no | not consulted; a non-finite cell terminates the row |
| `alphabet` | reader | yes (contract) | `dna` or `rna`; `rna` works because `U` is folded to `T` |

Output info: `missing_code` only (`docs/ops-sop/_generated/descriptors/codon_usage.json`). The operator
adds no `encoders` and no `sequences`.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `sequence_dim` | string | `sequence` | the name of axis 0 | no | selects which axis is read as sequences | `sequence input expected [sequence, position], got ['seq', 'pos']` |
| `position_dim` | string | `position` | the name of axis 1 | no | selects which axis is read as positions | same dimension error |
| `frame` | integer | `0` | `0`, `1`, `2` | no | offset of the first codon start, i.e. reading frame 1/2/3 | `frame must be 0, 1 or 2, got 3` (schema enum + helper check) |
| `output` | string | node id | any unique graph name | no | registration name for the Form | `输出名称 'X' 重复或为空，请为它设置独立名称。` (`operon/planning/graph_compiler.py:147-148`) |

`additionalProperties: false`, so no other parameter is accepted. In particular there is no
`reference`, no `min_count`, no `drop_stops` and no `per_sequence` switch.

### sequence_dim / position_dim

Both are parameter-bound axis names: the descriptor declares the input dims as
`[{param: sequence_dim, default: sequence}, {param: position_dim, default: position}]`. A reader that
names its axes differently must have them renamed upstream or these two parameters set to match.

### frame

`frame = f` starts codon extraction at position `f`, so `f = 0` is reading frame 1, `f = 1` is frame 2
and `f = 2` is frame 3. The loop is `range(frame, len(seq) - 2, 3)` - positions `0..f-1` are skipped and
the last one or two bases are ignored when the length is not a multiple of three.

### output

Because every node registers a Form under a name, two `codon_usage` nodes in one graph must use
different `output` values or graph compilation fails before execution.

## 4. Code logic

1. Parameters are read with defaults for the two axis names, `frame` and the output name
   (`library/seed/src/task/step/steps/codon_usage.py:51-54`).
2. `codons = sorted(CODON_TABLE)` fixes the row order to the 64 standard codons in alphabetical order
   and initialises `counts` to zero (`:55-56`).
3. Each sequence row is decoded by the shared helper into a string of characters
   (`:57`).
4. The string is upper-cased and `U` is replaced by `T`, so RNA and DNA tables produce identical
   counts (`:58`).
5. Every complete triplet from `frame` onward is looked up; a triplet present in the table increments
   its counter, anything else is ignored (`:59-62`).
6. `total` is the sum of counted codons and the output matrix is `[[count, count/total]]` per codon,
   with `frequency = 0.0` when `total == 0` (`:63-64`).
7. The Form is built with both axes labelled and `float32` data (`:65-72`), and the export record
   reports `n_codons`, `frame` and `n_codons_types` (`:74-77`).

`decode_sequences` (`library/seed/src/task/step/steps/_sequence_common.py:45-73`) is where the input
contract is enforced: 2-D check, dim-name check, `sequence_codes` check, `alphabet_map` check, then a
row-wise decode that stops at the first non-finite cell and maps unknown codes to `N`.

## 5. Mathematics

### 5.1 Counts and frequencies (what this operator computes)

For sequence `s` of length `L_s` and frame `f`, the multiset of extracted triplets is

```
C_s = { s[f+3k : f+3k+3]  :  0 <= k,  f + 3k + 3 <= L_s }
```

Let `n_c` be the number of occurrences of codon `c` summed over all sequences and `N = sum_c n_c` over
the 64 canonical codons. The reported columns are

```
count_c     = n_c
frequency_c = n_c / N            (0 when N = 0)
```

Consequences worth stating: `sum_c frequency_c = 1` exactly when `N > 0`; the denominator excludes every
triplet that was skipped because it contained `N` or another non-ACGT character, so `frequency` is a
composition of the *canonical* codons, not of all triplets in the input.

### 5.2 Indices this operator does NOT compute

These are the standard codon-usage indices, given here because they are routinely wanted and because
none of them is in the output. Each can be derived downstream from `count` **only if** the needed
denominator or reference set is supplied separately.

**RSCU** (relative synonymous codon usage), within a family of `k` synonymous codons for amino acid `a`:

```
RSCU_c = n_c / ( (1/k) * sum_{c' in family(a)} n_{c'} )        k = family size (1,2,3,4 or 6)
```

`RSCU = 1` means equal usage within the family, `> 1` over-representation, `< 1` under-representation,
and `sum_{c in family} RSCU_c = k` by construction. It needs only `count`, so it is derivable from this
output - but the family assignment must come from the genetic code, which the operator does not emit.

**Relative adaptiveness / CAI.** With a reference set of highly expressed genes giving `w_c` (usually
`w_c = f_c / f_max,a`, the codon frequency normalised by the maximum-frequency synonymous codon of the
same family, clamped by a small floor such as `0.5/f_max`), the codon adaptation index of a sequence is

```
CAI = ( prod_{j=1..m} w_{c_j} )^{1/m}  =  exp( (1/m) * sum_j log w_{c_j} )
```

over its `m` sense codons. CAI is in `(0, 1]`. This operator embeds **no reference set at all** - the
only table in the code is the standard genetic code (`library/seed/src/task/step/steps/_sequence_common.py:22-39`),
which contains amino-acid assignments and stop codons, not species-specific frequencies. A "human
reference" would have to be supplied by another node or computed elsewhere; nothing in this output is
human-specific.

**GC3s** (GC content at third codon positions):

```
GC3s = ( number of sense codons whose third base is G or C ) / ( number of sense codons )
```

The third base is a property of the codon, so GC3s is derivable from `count` by summing over codons
whose third base is `G` or `C`. Two caveats: the operator does not mark stop codons, so the caller must
restrict the denominator to sense codons; and a family weighted by actual usage (as above) is not the
same as an unweighted mean over families, so state which definition is used.

### 5.3 Assumptions and guards

| assumption | consequence of violation |
| --- | --- |
| nucleotide sequences start in the requested frame | a wrong `frame` shifts every codon and yields a near-random 64-cell distribution |
| positions are contiguous with no interior gap | an interior non-finite cell truncates the row: only the prefix is counted |
| trailing padding is acceptable | padding at the end is ignored harmlessly because the loop stops at `L_s - 2` |
| ambiguous codons are rare | they are dropped, which shrinks `N` and biases `frequency` toward the unambiguous part |
| the sequence is coding | non-coding input still produces 64 counts, they are just meaningless composition numbers |

### 5.4 Interpretation

The output answers "which codons occur, and how often" for the supplied sequences. It says nothing about
selection pressure, expression level or adaptation unless you add a reference: a high `frequency` for a
codon is a statement about this input set, not about the organism. Synonymous families with one member
(`ATG`, `TGG`) carry no information for RSCU and should be excluded from RSCU summaries.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
| --- | --- |
| input is 2-D | raises `sequence input must be 2D, got ndim=1` |
| axes are named as configured | raises the dimension error |
| `info.representation == "sequence_codes"` | raises `sequence input is not a sequence_codes Form` |
| `info.alphabet_map` present | raises `sequence input has no info.alphabet_map` |
| `frame` in `{0,1,2}` | schema rejects; the helper also raises |
| length a multiple of three | SILENT: trailing 1-2 bases ignored |
| every codon canonical | SILENT: ambiguous codons dropped from numerator and denominator |
| no interior gap | SILENT: the row is truncated at the first non-finite cell |
| `N > 0` | SILENT: when no codon is counted every frequency is `0.0`, not an error |
| RSCU/CAI/GC3s requested | SILENT: the operator computes none of them |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `sequence input must be 2D, got ndim=1` | a 1-D sequence wired in | wire a FASTA reader Form |
| `sequence input expected [sequence, position], got ['seq', 'pos']` | axis names differ | set `sequence_dim`/`position_dim` to the real names |
| `sequence input is not a sequence_codes Form` | a numeric matrix from a non-reader node | supply a nucleotide reader output |
| `sequence input has no info.alphabet_map` | reader did not attach the code table | use a reader that emits `alphabet_map`, e.g. `FastaReader` |
| `frame must be 0, 1 or 2, got 3` | out-of-range frame | use `0`, `1` or `2` |
| `输出名称 'codon_usage' 重复或为空，请为它设置独立名称。` | two nodes share an output name | rename one |

## 7. Complexity and resources

Let `S` be the number of sequences, `L` the padded sequence length, and `L_c` the number of actually
counted codons.

| phase | cost |
| --- | --- |
| decoding | `O(S L)` characters, one row string per sequence |
| codon extraction | `O(L_c)` dictionary lookups, `O(1)` each |
| output | `O(64 * 2)` floats, independent of input size |

Memory is `O(S L)` for the input Form plus `O(L)` per row string; the counter table is 64 entries.
Runtime is linear in residues with a small constant. Contract: `memory_modes: ["full"]`,
`supports_cuda: false`, one input port against the graph cap of 20.

## 8. Environment and dependencies

| item | value |
| --- | --- |
| environment | `core` |
| declared dependencies | none - the operator needs only NumPy and the shared sequence helper |
| import guard | none needed |
| preparation | none |

Because there is no third-party dependency, `codon_usage` is one of the cheapest steps to place and
cannot fail for environment reasons; every failure is a contract or parameter failure.

## 9. Recommended usage

The source node below is the exact shape used by the shipped phylogenetic route: `FastaReader` with
`dims ["sequence", "position"]`, empty `labels` and empty `args`
(`library/seed/src/web/builtin_routes.json`). `FastaReader` also accepts `alphabet`
(`auto`/`dna`/`rna`/`protein`, default `auto`), which can be set explicitly when the file extension is
not decisive.

```json
{
  "schema_version": 2,
  "name": "codon-usage-demo",
  "base_dir": ".",
  "nodes": [
    {"id": "cds", "kind": "source", "operator": null, "title": "cds",
     "position": {"x": 70.0, "y": 100.0}, "params": {}, "context_params": {},
     "source": {"reader": "FastaReader", "path": "input/cds.fasta",
                "dims": ["sequence", "position"], "labels": {}, "args": {}},
     "input_count": 1, "route": null},
    {"id": "codon_usage_1", "kind": "operator", "operator": "codon_usage", "title": "codon usage",
     "position": {"x": 360.0, "y": 100.0}, "params": {
        "sequence_dim": "sequence", "position_dim": "position",
        "frame": 0, "output": "codon_counts"},
     "context_params": {}, "source": null, "input_count": 1, "route": null}
  ],
  "edges": [
    {"id": "cds-codon_usage_1-0", "source": "cds", "target": "codon_usage_1",
     "sourceHandle": "out", "targetHandle": "in-0", "adaptation": null}
  ],
  "memory": {"enabled": false}, "params": {}, "runtime": {}
}
```

Proving job: `exec-01c77935452b4eb29a096fd4a1c427e8`, task `T04-protein-family-conservation`, step
`extra` (status `ok`).

| do | don't |
| --- | --- |
| pass a nucleotide FASTA reader output | pass a protein alphabet table (`protein` is a valid alphabet upstream but gives no codons) |
| set `frame` deliberately and record it | assume frame 1 for a fragment that starts mid-gene |
| treat `frequency` as a property of the organism | compare frequencies across data sets with different ambiguity rates |
| derive RSCU downstream if needed | expect `RSCU` or `CAI` columns in this output |
| filter stops yourself | assume the operator separates stop codons |

## 10. Pitfalls

1. **Fewer counted codons than expected.** Symptom: `N` smaller than `3 * sequences`. Root cause:
   ambiguous codons and trailing bases are dropped (`library/seed/src/task/step/steps/codon_usage.py:59-62`).
   Fix: clean the FASTA, or accept the smaller denominator.
2. **All frequencies zero.** Symptom: 64 rows of zeros. Root cause: every row truncated at an interior
   non-finite cell, or a sequence shorter than three bases (no error is raised). Fix: check the reader
   output and `n_codons` in the export.
3. **Frame mismatch.** Symptom: a uniform-looking distribution with no signal. Root cause: wrong `frame`.
   Fix: try `0`, `1`, `2` and check that stops appear at the expected rate.
4. **Dimension error on a correctly shaped table.** Symptom: `sequence input expected [sequence, position]`.
   Root cause: axis names differ. Fix: set `sequence_dim`/`position_dim`.
5. **Expecting CAI.** Symptom: no CAI column anywhere. Root cause: the operator does not compute it and
   embeds no reference set. Fix: compute downstream with an explicit reference.
6. **RNA file rejected by an upstream tool.** Note: `U` is folded to `T` here, so an RNA table works;
   the failure would be upstream in the reader's alphabet detection.

## 11. Pre-submit checklist

- [ ] nucleotide (not protein) input, `representation = sequence_codes`.
- [ ] `alphabet_map` present on the Form.
- [ ] axis names match `sequence_dim`/`position_dim`.
- [ ] `frame` chosen deliberately; CDS rather than whole transcript.
- [ ] stop codons handled by the consumer if a sense-only summary is needed.
- [ ] `output` unique in the graph.
- [ ] downstream expectations: `count` and `frequency` only.

## 12. Evidence

| evidence | value |
| --- | --- |
| descriptor | `docs/ops-sop/_generated/descriptors/codon_usage.json` |
| registered source | `docs/ops-sop/_generated/sources/codon_usage.py`; canonical `library/seed/src/task/step/steps/codon_usage.py` |
| codon table | `library/seed/src/task/step/steps/_sequence_common.py:22-39` (standard genetic code, 64 entries) |
| decoding helper | `library/seed/src/task/step/steps/_sequence_common.py:45-73` |
| statistic labels | `library/seed/src/task/step/steps/codon_usage.py:66-71` (`count`, `frequency`) |
| reader source node shape | `library/seed/src/web/builtin_routes.json` (FastaReader, `dims ["sequence","position"]`, `labels {}`, `args {}`) |
| verifying job | `exec-01c77935452b4eb29a096fd4a1c427e8`, step `extra`, status `ok` |
| verifying task | `T04-protein-family-conservation` |

Not verifiable from this checkout: the actual codon counts of that run (no run directory is present),
the input FASTA used, and any reference codon table for CAI - none is embedded in the operator, so a
"human reference" claim cannot be supported by the code.
