---
id: sequence_stats
kind: operator
title: sequence_stats
version: 1.1.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.sequence_stats:SequenceStatsStep
category: analysis
env: core
verified_jobs: [exec-92f1d0aa6db04c919a77b95be0b84c9f]
verified_tasks: [T01-IL7Ra]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`sequence_stats` is a two-mode operator. Given a **nucleotide code form**
`[sequence, position]` (`info.alphabet` = `dna` or `rna`, `info.alphabet_map`
present), it returns a dense `[sequence, statistic]` `float32` form with exactly four
columns — `length`, `gc`, `n_ratio`, `valid_ratio`
(`library/seed/src/task/step/steps/sequence_stats.py:33`) — where `length` counts
non-padding positions, `gc = (C+G)/length`, `n_ratio = N/length` and
`valid_ratio = length/max_position`. Given a **FASTQ `FileArtifact`** and
`fastq_summary=true`, it instead returns `[mate, statistic]` with ten per-mate QC
metrics (`reads, bases, mean_length, min_length, max_length, gc, n_ratio,
mean_quality, q20, q30`) and `info.representation = "fastq_qc"`
(`library/seed/src/task/step/steps/sequence_stats.py:94-99`). Protein alphabets are
refused outright: GC content is undefined for protein. **No entropy, complexity, k-mer
or N50 statistic exists in this operator** — that is a common expectation, and it is
wrong here.

## 1. Identity and provenance

- kind `operator`, id `sequence_stats`, version `1.1.0` (the only 1.1.x id in this
  batch; the parameter sidecar is version-less, so old routes keep working).
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.task.step.steps.sequence_stats:SequenceStatsStep`.
- declaring module `library/seed/src/task/step/steps/sequence_stats.py` (195 lines);
  `protocol_version = 3` and `provider = 'operon-core'`
  (`library/seed/src/task/step/steps/sequence_stats.py:38-40`). Unlike most operators in
  this batch it is a **definition-dict** step, not a dataclass, so the class carries no
  `protocol_revision` attribute; the protocol revision lives in the sidecar JSON.
- parameter sidecar `sequence_stats.parameters.json`
  (`library/seed/src/task/step/steps/sequence_stats.py:39`); documentation sidecar
  `sequence_stats.SequenceStatsStep.md` (`documentation.status = generated`).
- FASTQ path delegates to `library/seed/src/reader/readers/_sequencing.py:68-112`
  (`fastq_summary`); code path uses only `numpy` and `src.core.forms.metadata`
  (`project_metadata`).
- shipped by the `seed` library bundle; wired in the shipped route
  `library/seed/routes/sequence_features/task.yaml:15-17`.
- related operators: `describe` (shape/labels only), `protein_composition` (20 AA counts
  for protein), `kmer_profile`/`histogram` for statistics this operator does not compute.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | code form: `[sequence, position]`; FASTQ artifact: `ndim 0` (`library/seed/src/task/step/steps/sequence_stats.py:48-51`, decl. `kind: ['form','file']`) | sequence labels copied to the output (`:165`); position labels unused | `sequence_codes` (code path) **or** `fastq` (file path) — the contract enforces the enum, the code enforces the rest | yes, exactly 1 (`inputs_arity = 1`, `:69`) | `sequence_stats需要 1 个输入，请连接全部端口。` (`operon/planning/graph_compiler.py:228`) |
| out-0 | code path `[sequence, statistic]`; FASTQ path `[mate, statistic]` (`:52-67`) | `statistic` = `{length: 0, gc: 1, n_ratio: 2, valid_ratio: 3}` (`:33`, `:166-169`) / `{reads: 0 … q30: 9}` (`:94`) | dense `float32` (code path, `:156`) / `float64` (FASTQ path, `:96`) | — | — |

The output contract is a **choice**, not a declaration: `mode: 'choose'` switches on
`fastq_summary` (`library/seed/src/task/step/steps/sequence_stats.py:52-67`). With
`fastq_summary: false` the engine only learns "2-D numeric, open info", so a wrong
second-column meaning cannot be caught downstream; with `fastq_summary: true` the
declared dims are exactly `[mate, statistic]` and `info.representation` must be
`fastq_qc`. Same input port, two incompatible output shapes — always state which mode a
graph uses.

`info` keys **written**:

| info key | value | mode | notes |
|----------|-------|------|-------|
| `missing_code` | `NaN` | both | `:159`, `:99` |
| `representation` | `"sequence_stats"` | code | **overwrites** the input value (`:160`), so the output is no longer `sequence_codes` |
| `alphabet` | copied (`dna`/`rna`) | code | `:161` |
| `representation` | `"fastq_qc"` | FASTQ | `:99` |
| `phred_offset` | input value, default `33` | FASTQ | `:99` |

`info` keys **read**:

| info key | written by | required | semantics |
|----------|-----------|----------|-----------|
| `alphabet_map` | `encode_sequences`, `FastaReader` | **yes** on the code path | must be a `dict` (`:115-117`) and must contain codes for `G`, `C`, `N` in that order (`:121-127`) |
| `alphabet` | `encode_sequences` | **yes** on the code path | must be exactly `dna` or `rna` (`:129-133`) |
| `sequences` | readers | no | never read — lengths derive from the code matrix, not from strings |
| `phred_offset` | `FastqReader` → `read_file_source` | no (default 33) | subtracted from `ord(char)` (`library/seed/src/reader/readers/_sequencing.py:98`) |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `sequence_dim` | string | `sequence` | dim name present in the input | no | sequence axis of the code form; also the row dim of the output (`library/seed/src/task/step/steps/sequence_stats.py:105`, `:165`) | `sequence_stats: expected 2D [sequence,position], got …` (`:109-113`) |
| `position_dim` | string | `position` | dim name present in the input | no | position axis of the code form (`:106`) | same |
| `output` | string | unset (`null`) | any step-unique name | no | output form name; `None` → step name (`:107`, FASTQ branch `:95`) | none |
| `fastq_summary` | boolean | `false` | `true`/`false` | no | selects the output mode and, on a file input, switches on FASTQ QC (`:86`, `:103`) | `sequence_stats: file inputs require FASTQ and fastq_summary=true`; `fastq_summary requires a FASTQ file input` |
| `record_buffer_mb` | number | `1` | > 0; sensible 1–64 | no | FASTQ streaming buffer: `record_bytes = mb * 1024**2` (`:93`) and the memory estimate `mb * 8 * 1024**2` (`:79`); ignored on the code path | none (`float(...)` on bad text raises `ValueError`) |

### fastq_summary

`fastq_summary` is a *mode switch*, not a formatting flag. On a `FileArtifact` it must be
`true` and the artifact must have `format == "fastq"` (`:86`); otherwise the step aborts
before touching data. On a *form* input the flag must be `false` (`:103-104`) — setting it
is an error, not a no-op. The flag also drives the declared output contract (§2), so a
route that flips it changes the port's schema, not just values: re-validate after
changing it.

### record_buffer_mb

Only two effects, both FASTQ-only: the streaming chunk `record_bytes`
(`library/seed/src/task/step/steps/sequence_stats.py:93`) and the admission estimate
`:79`. Results are bit-identical for any value — it trades memory for I/O calls, not
accuracy. The value is evaluated with `float()` on every call, so a string like `"16"`
works and `"16MB"` raises `ValueError`.

## 4. Code logic (step by step)

1. `form = inputs[0]` (`library/seed/src/task/step/steps/sequence_stats.py:83`); the step
   never looks at a second input (`inputs_arity = 1`, `:69`).
2. **FASTQ branch** — if the input is a `FileArtifact` (`:84-85`): require
   `format == "fastq"` and `fastq_summary` truthy (`:86-87`), import
   `fastq_summary` (`:88`), build a cancellation callback that checks
   `ctx.task_dir / "cancel.requested"` (`:89-91`), call it with
   `phred_offset` and `record_bytes` (`:92-93`), project the ten `fields` in a fixed
   order (`:94`), build a `float64` `Form(dims=["mate","statistic"])` whose `mate` labels
   are the role names `r1`/`r2` (`:95-99`), store
   `{"kind": "fastq_qc", "mates": result, "paired": len(result) == 2}` (`:100`), emit the
   `fastq_qc` event (`:101`) and return (`:102`).
3. If a **form** input arrives with `fastq_summary: true` → `StepError`
   `fastq_summary requires a FASTQ file input` (`:103-104`).
4. Resolve `sequence_dim`, `position_dim`, `output` (`:105-107`).
5. Shape check (`:109-113`): `ndim == 2` **and** `dims[0] == sequence_dim` **and**
   `dims[1] == position_dim`; the message interpolates both dims without a space:
   `expected 2D [sequence,position], got [...]`.
6. Alphabet map (`:115-120`): `form.info["alphabet_map"]` must be a `dict`, else the step
   claims the form "is not a sequence_codes Form".
7. Code lookup (`:121-127`): iterate `("G","C","N")` in that order and store
   `int(alphabet_map[ch])`; any missing key aborts with the letter quoted.
8. Alphabet guard (`:129-133`): `info["alphabet"]` must be `dna` or `rna`; anything else
   is refused with `repr()` in the message, which is how `protein` is rejected.
9. Computation (`:135-152`): `valid = ~np.isnan(data)`, per-row `lengths`, GC mask
   `valid & (code==C | code==G)`, N mask `valid & (code==N)`, then the three ratios with
   a `safe` denominator (`:146`).
10. Stack in `_STAT_LABELS` order (`:154-156`) as `float32`; copy metadata via
    `project_metadata(form, derived=True)` and override `missing_code`,
    `representation`, `alphabet` (`:158-161`); build the `Form` with the input sequence
    labels and the statistic labels (`:163-172`).
11. Export (`:175-187`) and print a one-line summary to stdout (`:189-192`).

Contract disagreements found while reading:

- The input contract declares **no dims** (`:48-51`), so the engine cannot check
  `[sequence, position]`; the manual check at `:109-113` produces a `StepError` whose text
  is *not* the engine's contract wording. Two different failure texts exist for the same
  mistake.
- `output` is declared as `output_parameter` (`:71`) but is also read directly from
  `step_params` twice (`:95`, `:107`); a route that renames the step and sets no `output`
  gets the step name in both paths, so behaviour matches, but the two sites can drift.
- The FASTQ branch writes `float64` while the form branch writes `float32` (`:96` vs
  `:156`) — the contract only says `numeric: True`, so a downstream consumer must not
  assume a dtype.
- `info["representation"]` is rewritten to `sequence_stats` (`:160`): chaining into an
  operator whose contract demands `sequence_codes` (e.g. `motif_scan`) fails even though
  the row index still maps to the same sequences.

## 5. Mathematics

### 5.1 Nucleotide code path

Let row $i$ hold codes $c_{i1}\dots c_{iM}$ with $M$ = `data.shape[1]` (the form-wide
`max_position`) and padding encoded as `NaN`. Define the validity indicator
$v_{ij} = 1$ iff $c_{ij}$ is finite. Then, with $L_i = \sum_j v_{ij}$:

$$ \text{length}_i = L_i,\qquad
   \text{gc}_i = \frac{\sum_j v_{ij}\,[c_{ij}\in\{C,G\}]}{\max(L_i,1)},\qquad
   \text{n\_ratio}_i = \frac{\sum_j v_{ij}\,[c_{ij}=N]}{\max(L_i,1)},\qquad
   \text{valid\_ratio}_i = \frac{L_i}{M} $$

implemented as `lengths = valid.sum(axis=1)`, `gc_counts / safe`,
`n_counts / safe`, `lengths / float(max_len)` with `safe = np.where(lengths > 0,
lengths, 1.0)` (`library/seed/src/task/step/steps/sequence_stats.py:135-152`).

Assumptions, units, guards:

- **Units**: `length` is a count of positions (nt for DNA/RNA); the other three are
  dimensionless fractions in $[0,1]$. The table is `float32` (`:156`), i.e. ~7 decimal
  digits — do not diff ratios at $10^{-8}$.
- **Padding is `NaN`, not a letter.** Anything a producer encodes as a real code counts
  as sequence; anything left as `NaN` is dropped. If an upstream encoder pads with code
  `N`, `length` grows and `n_ratio` inflates (SILENT 1).
- **The GC denominator is `length`, i.e. it includes N.** For `GGNN`, `gc = 2/4 = 0.5`;
  the common "GC among A/C/G/T" definition would give `2/2 = 1.0`. For `ACGTN`,
  `gc = 2/5 = 0.4` vs `0.5` under the ACGT-only convention. Both are defensible; the
  number here is systematically **lower** when N's are present, which is the conservative
  direction for library complexity but the wrong number for primer design tools that
  assume ACGT-only.
- Only codes `C` and `G` count; ambiguity codes (`S` = G/C, `W` = A/T, `B`, `D`, `H`, `V`,
  `R`, `Y`, `K`, `M`) contribute to `length` but not to `gc`. Lowercase input is
  impossible on this path because `encode_sequences` upper-cases
  (`library/seed/src/task/step/steps/_protein_common.py:68` for the protein analogue;
  nucleotide readers store upper-case codes).
- **Zero-length row**: the `safe` guard gives `gc = n_ratio = 0.0`, not `NaN` — the row is
  indistinguishable from a real all-`AT` sequence of length 0 (SILENT 2).
- `valid_ratio` is measured against the **longest** sequence in the form, so it reports
  "share of the padded rectangle this row fills", not "fraction of this row that is
  valid" (that fraction is 1.0 by construction). Mixing a 10 nt and a 10 kb sequence in
  one form gives the short row `valid_ratio = 0.001`.
- `max_position = M` is exported (`:181`) so the denominator is recoverable:
  `length = valid_ratio * max_position`.

### 5.2 FASTQ path

Per mate role $r\in\{r1,r2\}$ over reads $k=1..R_r$ with sequence $s_k$ and quality
string $q_k$ (`library/seed/src/reader/readers/_sequencing.py:88-111`):

$$ B_r = \sum_k |s_k|,\quad
   \text{gc}_r = \frac{\sum_k \#\{G,C \text{ in } s_k\}}{B_r},\quad
   \text{n\_ratio}_r = \frac{\sum_k \#\{N \text{ in } s_k\}}{B_r} $$

$$ \bar q_r = \frac{1}{B_r}\sum_k\sum_{j} \big(\mathrm{ord}(q_{k,j}) - o\big),\quad
   q20_r = \frac{\#\{j : \mathrm{ord}(q_{k,j}) - o \ge 20\}}{B_r},\quad
   q30_r = \frac{\#\{j : \cdots \ge 30\}}{B_r} $$

with offset $o$ = `info["phred_offset"]`, default 33, and
`mean_length = B_r / R_r`, `min_length`, `max_length` (`:105-111`).

Assumptions and interpretations:

- $o=33$ is Phred+33 (Sanger/Illumina 1.8+). Older Phred+64 files silently produce
  qualities 31 too high unless the reader passes `phred_offset: 64`; every downstream
  number (`mean_quality`, `q20`, `q30`) then lies while nothing errors (SILENT 6).
- `mean_quality` and the Q20/Q30 rates are **base-weighted**, not read-averaged: a 300 nt
  read counts three times as much as a 100 nt read. Read-level averages need the
  histogram of per-read means, which this operator does not produce.
- Quality arithmetic assumes ASCII printable quality strings; no clamp is applied, so a
  non-ASCII or negative-offset input yields negative `mean_quality` rather than an error.
- `gc`/`n_ratio` count only upper-case `G`, `C`, `N` (`:93-94`). A lower-case FASTQ (some
  aligners emit soft-masked reads) reports `gc = 0` and `n_ratio = 0` with no warning
  (SILENT 3).
- Pairing is enforced: `zip_longest` over both mates with count and identifier equality
  (`:81-88`), so R1/R2 are guaranteed row-aligned in the output.
- No adapter/quality trimming, no dedup, no length filter — this is QC of the raw file.

### 5.3 What is *not* computed

There is no Shannon entropy $\big(-\sum_a p_a\log_2 p_a\big)$, no linguistic complexity,
no dinucleotide/k-mer spectrum, no GC skew, no N50/L50, no per-read quality distribution.
The four columns are exactly `_STAT_LABELS` (`:33`). If a route needs entropy or
complexity, it must be built from `protein_composition` (protein) or a k-mer operator —
asking `sequence_stats` for it silently returns different columns instead.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
|---|---|
| exactly one input connected | graph compile error |
| input is a `form` with `representation` in the enum (`sequence_codes`/`fastq`) | engine contract error before `run()` |
| code path: 2-D, dims `[sequence_dim, position_dim]` | `StepError` with the `expected 2D` text |
| code path: `alphabet_map` is a dict | `StepError` "not a sequence_codes Form" |
| code path: map contains `G`, `C`, `N` | `StepError` naming the missing letter |
| code path: `alphabet` ∈ {`dna`,`rna`} | `StepError`; protein is refused by design |
| FASTQ path: `FileArtifact`, `format == "fastq"`, `fastq_summary=true` | `StepError`; nothing is read |
| FASTQ path: mate counts/identifiers agree | `ReaderError` from `_sequencing` |
| FASTQ path: at least one read | `ReaderError("FASTQ contains no reads")` |

| error message (verbatim) | cause | fix |
|---|---|---|
| `sequence_stats需要 1 个输入，请连接全部端口。` | wrong edge count (`operon/planning/graph_compiler.py:228`) | connect exactly one producer |
| `info.representation 需要 sequence_codes / fastq；上游为 ['sequence_text']` | plain-text form wired in (engine contract, `src/core/contracts.py:119-201`) | put a `FastaReader`/`FastqReader` in front |
| `sequence_stats: file inputs require FASTQ and fastq_summary=true` | non-FASTQ file, or flag off (`library/seed/src/task/step/steps/sequence_stats.py:86-87`) | set `fastq_summary: true` and use a FASTQ artifact |
| `fastq_summary requires a FASTQ file input` | flag `true` with a form input (`:103-104`) | set `fastq_summary: false` |
| `sequence_stats: expected 2D [sequence,position], got ['sequence', 'position', 'design']` | 3-D design form wired directly (`:109-113`) | materialise sequences and re-enter via a reader |
| `sequence_stats: expected 2D [seq,pos], got ['sequence', 'position']` | `sequence_dim`/`position_dim` renamed (same check) | align the params with the producer's dims |
| `sequence_stats: input is not a sequence_codes Form (info.alphabet_map missing)` | hand-built form, or a form produced by another statistics step (`:117-120`) | rebuild through a reader / `encode_sequences` |
| `sequence_stats: alphabet_map missing code for 'G'` (or `'C'`, `'N'`) | map lacks a letter (`:124-125`) | do not hand-craft `alphabet_map`; let `encode_sequences` build it |
| `sequence_stats: GC requires dna/rna, got alphabet='protein'` | protein input (`:131-132`) | use `protein_composition` / `protein_properties` |
| `FASTQ artifact has no r1 file` | artifact without `r1` (`library/seed/src/reader/readers/_sequencing.py:73`) | use `FastqReader` |
| `Paired FASTQ files have different read counts` | truncated mate (`_sequencing.py:86`) | fix/re-pair the FASTQ |
| `Paired FASTQ identifiers disagree at read 12345` | mis-paired files (`_sequencing.py:88`) | verify mate pairing |
| `FASTQ contains no reads` | empty file (`_sequencing.py:106`) | check the input |
| `Run cancelled by user` | `cancel.requested` appeared (`_sequencing.py:84`, `sequence_stats.py:91`) | re-run |

Silent-wrong-answer boundaries:

1. **SILENT** — padding encoded as `N` instead of `NaN` inflates `length`, `n_ratio`, and
   depresses `gc` (`:141-148`). The row looks like a low-quality read, not like a bug.
2. **SILENT** — a zero-length row yields `gc = 0.0`, `n_ratio = 0.0` because of
   `safe = 1.0` (`:146`); `valid_ratio` is the only column that reveals it.
3. **SILENT** — lower-case bases in FASTQ are not counted (`_sequencing.py:93-94`), so
   `gc`/`n_ratio` come out 0 on soft-masked files.
4. **SILENT** — `valid_ratio` is relative to the form-wide maximum (`:149-150`); adding
   one long sequence changes every other row's value without any error.
5. **SILENT** — `info["representation"]` is overwritten (`:160`), so a downstream step
   that expects `sequence_codes` fails *later*, with a message about the wrong key, not
   about `sequence_stats`.
6. **SILENT** — `phred_offset` mismatch (Phred+64 data read as 33) shifts every quality
   metric by +31; no validation of the ASCII range exists.
7. **SILENT** — the `gc` value mixes in N (denominator `length`), so it is not comparable
   with tools that compute GC over A/C/G/T only; a 10 % N library reads ~10 % lower here.

## 7. Complexity and resources

- Time: code path $O(n_{seq}\cdot M)$ — `~np.isnan`, two mask builds and four sums are
  vectorised numpy passes (`library/seed/src/task/step/steps/sequence_stats.py:135-152`),
  so cost is a handful of scans over $n_{seq}M$ bytes/4 (int code dtype). FASTQ path
  $O(\sum |s_k|)$ in pure Python; roughly $10^6$ bases/s, dominated by the per-character
  quality loop (`library/seed/src/reader/readers/_sequencing.py:97-101`).
- Space: code path holds the input matrix, two boolean masks ($n\cdot M$ bytes each) and
  the $n\times4$ `float32` output ($16n$ B) — transient peak ≈ input + $2nM$ bytes.
  FASTQ path is streaming: peak ≈ `record_bytes` per mate plus fixed counters, i.e.
  `record_buffer_mb * 8 MiB` by the admission estimate (`:79`, chunk hint 65536 records).
- `estimate_memory` returns that buffer estimate only for a `FileArtifact`; for form
  inputs it defers to the engine's default (`:76-80`), so a 10 GB code form is *not*
  rejected by this operator's own estimate.
- Port cap 20 (`operon/planning/graph_models.py:67`); this operator uses exactly 1 input
  and 1 output, never a fan-out internally.
- GPU: not supported (`supports_cuda: False`, `:68`). Threads: numpy may use BLAS
  threads for the sums, but the arrays are 2-D small-integer; no thread control is
  exposed. `cpu` is not a parameter.

## 8. Environment, dependencies, resources

- environment `core`; imports `numpy` (`library/seed/src/task/step/steps/sequence_stats.py:25`)
  and `src.core`, `src.core.forms.metadata`. The FASTQ path additionally imports
  `src.reader.readers._sequencing` **inside the branch** (`:88`), so a broken Hi-C
  reader bundle cannot break the nucleotide path.
- descriptor `dependencies`: none; `dependency_imports`: none. There is no Biopython,
  no pysam, no external binary and no catalog.
- external resources: none. `Pfam`, model weights, GPUs — all irrelevant here.
- prepare command: none (the `core` environment ships with the app). If `core` were
  broken, `operon_workflow_check_environment` reports the step not ready before
  submission.
- degradation: no optional dependency, no fallback. The one environment-shaped failure is
  the FASTQ import; it is a hard `ModuleNotFoundError`, not a silent mode switch.

## 9. Recommended usage (verified recipes)

Shipped route fragment (`library/seed/routes/sequence_features/task.yaml:1-17`,
parameters at `library/seed/routes/sequence_features/parameters.json:11-21`):

```yaml
sources:
  seqs:
    path: input/sequences.fasta
    dims: [sequence, position]
    labels: {sequence: builtin, position: auto}
    reader: FastaReader
steps:
  - name: sequence_stats
    inputs: [seqs]
    params: {sequence_dim: sequence, position_dim: position,
             fastq_summary: false, record_buffer_mb: 1, output: stats}
  - name: histogram
    inputs: [stats]
    params: {dim: statistic, value_label: length, bins: 30, filename: seq_length_hist.png}
```

FASTQ variant — the artifact port must receive a `FileArtifact`, not a code form:

```yaml
sources:
  reads:
    path: input/reads_R1.fastq
    reader: FastqReader          # emits representation "fastq", kind file
steps:
  - name: sequence_stats
    inputs: [reads]
    params: {fastq_summary: true, record_buffer_mb: 16, output: qc}
```

Proving job: `exec-92f1d0aa6db04c919a77b95be0b84c9f` (`T01-IL7Ra`) is the **only**
recorded run, and it exercised the refusal path — a protein sequence was sent in and the
operator rejected it with the `GC requires dna/rna` guard, as designed. No recorded job
has produced numeric `length`/`gc`/`n_ratio`/`valid_ratio` values, and none has run the
FASTQ branch. Treat the arithmetic as code-reviewed, not field-verified.

| do | don't |
|---|---|
| feed a nucleotide code form (`[sequence, position]`, `alphabet` dna/rna) | feed protein sequences — the guard refuses them (this is the only verified behaviour) |
| keep `fastq_summary: false` for code forms | set `fastq_summary: true` on a form to "get more columns" — it raises |
| join results by `sequence` label | assume the output is still `sequence_codes` — its representation is `sequence_stats` |
| use `histogram` on the `length` statistic for length QC | expect entropy/complexity columns |

Reader before: `FastaReader` (nucleotide FASTA) or `FastqReader` (QC). Exporter after:
`export_results` with `format: csv` (code path) — the FASTQ path also exports, but the
`mate` axis has only `r1`/`r2` rows, so a table export is more useful than a plot.

## 10. Pitfalls

1. **Symptom:** `sequence_stats: expected 2D [sequence,position], got [...]` right after a
   design or structure step.
   **Root cause:** design/structure operators emit 3-D forms; the check is manual at
   `library/seed/src/task/step/steps/sequence_stats.py:109-113`.
   **Fix:** write the designed sequences to FASTA and re-enter through `FastaReader`.
   `zh:` 设计输出是三维的，先落 FASTA 再用 FastaReader 进来。
2. **Symptom:** a protein FASTA route fails at the first step.
   **Root cause:** GC is undefined for protein and the guard is explicit
   (`sequence_stats.py:129-133`).
   **Fix:** use `protein_composition` (20 AA counts) or `protein_properties`
   (length/MW/pI/GRAVY); do not try to force `alphabet`.
3. **Symptom:** `alphabet_map missing code for 'N'` on a form that clearly is a code form.
   **Root cause:** the G/C/N lookup runs **before** the alphabet check
   (`sequence_stats.py:121-127`), so a map built from a subset of letters fails with a
   letter-level message.
   **Fix:** never hand-build `alphabet_map`; run sequences through a reader /
   `encode_sequences`.
4. **Symptom:** `gc` is a few percent lower than a reference tool's GC.
   **Root cause:** denominator includes `N` (`sequence_stats.py:141-148`).
   **Fix:** recompute as `gc * length / (length - n_ratio * length)` if ACGT-only GC is
   required, and state the convention in the report.
5. **Symptom:** `valid_ratio` near zero for a perfectly good sequence.
   **Root cause:** it is `length / max_position` of the whole form (`:149-150`), not a
   per-row completeness.
   **Fix:** compare rows only within one form; split heterogeneous inputs.
6. **Symptom:** `mean_quality`/`q20` look too good on old FASTQ.
   **Root cause:** Phred+64 data read with the default offset 33 (`_sequencing.py:98`).
   **Fix:** pass `phred_offset: 64` in the reader args, or re-encode the FASTQ.
7. **Symptom:** a downstream step rejects the output with `info.representation 需要
   sequence_codes`.
   **Root cause:** `representation` is overwritten to `sequence_stats` (`:160`).
   **Fix:** branch the graph — statistics go to plotting/export, sequences stay on the
   reader port.

## 11. Pre-submit checklist

- [ ] `operon_validate` passes; one edge into `in-0`.
- [ ] code path: `alphabet` is `dna`/`rna` and the form is 2-D `[sequence, position]`.
- [ ] `fastq_summary` matches the input kind (false for forms, true for FASTQ artifacts).
- [ ] output is `[n, 4]` `float32` with labels `length, gc, n_ratio, valid_ratio`.
- [ ] `max_position` is read from the report when `valid_ratio` is interpreted.
- [ ] sanity: all-`A` 20-mer → `length 20, gc 0.0, n_ratio 0.0`; a 50 % GC 20-mer →
      `gc 0.5`; `GGNN` → `gc 0.5` under this operator's convention.
- [ ] FASTQ: `phred_offset` set for non-Illumina-1.8 data; `reads` matches `wc -l / 4`.

## 12. Evidence

- `exec-92f1d0aa6db04c919a77b95be0b84c9f` (`T01-IL7Ra`, note "protein 序列请求 GC 含量被拒")
  — the only recorded execution; it proves the `dna/rna` guard fires and the step fails
  cleanly instead of emitting a meaningless `gc`.
- Numeric `length`/`gc`/`n_ratio`/`valid_ratio` values: **UNVERIFIED** in
  `docs/ops-sop/_generated/verified_usage.json` — no job records them.
- FASTQ `fastq_summary` branch: **UNVERIFIED** by any recorded job; the implementation
  was read at `library/seed/src/reader/readers/_sequencing.py:68-112`.
- Because that rejection is the only recorded execution, no row of `length`/`gc`/
  `n_ratio`/`valid_ratio` has been observed end to end; there is no exported table and
  therefore no md5 to report for this operator.
- The guard that rejected it renders `{alphabet!r}`, so the protein case produces
  `sequence_stats: GC requires dna/rna, got alphabet='protein'`
  (`library/seed/src/task/step/steps/sequence_stats.py:129-133`). The wrapped
  `n_ratio`/`valid_ratio` columns would have been computable for that input; the whole
  step fails instead, because one statistic is undefined for the alphabet.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `sequence_stats`.
