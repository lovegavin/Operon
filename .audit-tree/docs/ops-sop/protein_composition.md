---
id: protein_composition
kind: operator
title: Protein amino-acid composition
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.protein_composition:ProteinCompositionStep
category: Proteomics
env: core
verified_jobs: [exec-00bce67270874891bc3dfc3578ef1139]
verified_tasks: [T01-IL7Ra]
verified_verdict: full
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`protein_composition` takes one protocol-v3 form of protein sequences
(`[sequence, position]`, codes plus `info.alphabet_map`) and returns a dense
`[sequence, residue]` form holding **counts** of the twenty standard amino acids, one
column per residue in `AA20` order with single-letter column labels
(`library/seed/src/task/step/steps/_protein_qc_utils.py:32-36`,
`library/seed/src/task/step/steps/protein_composition.py:63-68`). Unlike
`protein_properties` and `protein_instability`, this operator declares a **typed input
contract** (`numeric: True`, `info.representation` const `sequence_codes`,
`info.alphabet` const `protein`, `ndim: 2`), so the engine rejects incompatible forms
before `run()` is entered (`library/seed/src/task/step/steps/protein_composition.py:26-44`).
Nothing is normalised: the output is integers stored as `float32`, not fractions, and no
molecular weight, charge or GRAVY is computed here.

## 1. Identity and provenance

- kind `operator`, id `protein_composition`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.task.step.steps.protein_composition:ProteinCompositionStep`.
- declaring module `library/seed/src/task/step/steps/protein_composition.py` (85 lines);
  `provider = 'operon-core'` (`library/seed/src/task/step/steps/protein_composition.py:14`),
  `protocol_revision = 3.7` (`:17`).
- parameter sidecar declared as
  `protein_composition.ProteinCompositionStep.parameters.json`
  (`library/seed/src/task/step/steps/protein_composition.py:15`); documentation sidecar
  `protein_composition.ProteinCompositionStep.md` (`documentation.status = generated`).
- residue order and counting helpers live in
  `library/seed/src/task/step/steps/_protein_qc_utils.py` (87 lines) and
  `library/seed/src/task/step/steps/_diwv_table.py` (24 lines); decoding in
  `library/seed/src/task/step/steps/_sequence_common.py` (145 lines).
- shipped by the `seed` library bundle and used by the shipped route
  `library/seed/routes/proteome_properties/task.yaml:10-16`.
- related operators that are easy to confuse: `protein_properties` (five scalar
  statistics, no composition axis), `protein_instability` (dipeptide index),
  `protein_extinction` (A280 from Trp/Tyr/Cys counts), `sequence_stats` (nucleotide
  statistics only).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | `[sequence, position]`, `ndim: 2`, `numeric: True` (`library/seed/src/task/step/steps/protein_composition.py:26-44`) | sequence labels become output row labels; position labels unused | `info.representation` **const** `sequence_codes` (`:28-33`), `info.alphabet` **const** `protein` (`:34-38`), `info.missing_code` optional | yes, exactly 1 (`inputs_arity = 1`, `:47`) | `protein_composition需要 1 个输入，请连接全部端口。` (`operon/planning/graph_compiler.py:228`) |
| out-0 | `[sequence, residue]` (`:63-68`) | sequence → record names; residue → `{A:0, C:1, D:2, E:3, F:4, G:5, H:6, I:7, K:8, L:9, M:10, N:11, P:12, Q:13, R:14, S:15, T:16, V:17, W:18, Y:19}` (`:66`, order from `library/seed/src/task/step/steps/_diwv_table.py:2`) | dense `float32` (`:62`) | — | — |

Output `info` keys written: `missing_code = NaN`, `skipped_unsupported`
(`library/seed/src/task/step/steps/protein_composition.py:67`). The export dict adds
`n_proteins`, `skipped_unsupported`, `residues`, `total_residues`, `mean_length`
(`library/seed/src/task/step/steps/protein_composition.py:72-78`).

`info` keys **read** by the implementation:

| info key | written by | required | semantics |
|----------|-----------|----------|-----------|
| `representation` | `encode_sequences`, readers | **yes** (`const sequence_codes`, `library/seed/src/task/step/steps/protein_composition.py:28-33`) | anything else is rejected by the engine before `run()` (`src/core/contracts.py:186-208`) |
| `alphabet` | `encode_sequences`, readers | **yes** (`const protein`, `library/seed/src/task/step/steps/protein_composition.py:34-38`) | DNA/RNA code forms cannot be counted here; `sequence_stats` handles those |
| `sequences` | `FastaReader` | no | raw strings; preferred over decoding when `len(values) == len(labels)` (`library/seed/src/task/step/steps/_protein_qc_utils.py:58-64`) |
| `alphabet_map` | `encode_sequences` | no | needed only when `info.sequences` is absent, i.e. the decode path (`library/seed/src/task/step/steps/_sequence_common.py:56-61`) |
| `missing_code` | readers | no | accepted but unused: counting works on decoded letters, not on codes |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `sequence_dim` | string | `sequence` | must equal the producer's sequence axis name | no | names the input row axis and the output row axis (`library/seed/src/task/step/steps/protein_composition.py:55`) | `protein_composition input 1 (…) contract: 需要维度 <name>` |
| `position_dim` | string | `position` | must equal the producer's position axis name | no | names the input column axis (`:56`) | same message for the position name |
| `residue_dim` | string | `residue` | any dim name not already used on the output | no | names the new 20-wide residue axis (`:57`) | none |
| `output` | string | unset (`null`) | any step-unique name | no | name of the produced form; unset → step name (`:58`) | none |

### Why `sequence_dim`/`position_dim` fail differently here

Because the axis names are part of the **declared** contract (`dims: [{param
sequence_dim, default sequence}, {param position_dim, default position}]`,
`library/seed/src/task/step/steps/protein_composition.py:39-43`), a mismatch is caught by
the engine with `需要维度 <name>` before `run()` (`src/core/contracts.py:140-142`). The
decoder message `sequence input expected […], got […]`
(`library/seed/src/task/step/steps/_sequence_common.py:50-52`) is therefore essentially
unreachable for this operator: only `protein_properties` and `protein_instability`, whose
input contracts are empty, surface it.

### Why `output` has no fixed default

`output_parameter = 'output'` (`library/seed/src/task/step/steps/protein_composition.py:49`);
the engine registers the named output dynamically, so `None` means "use the step name"
(`src/task/runner.py:127-134`). Nothing downstream depends on the name, but the
`export_results` step must reference it by the same string.

## 4. Code logic (step by step)

1. The input is taken verbatim, with no adaptation: `form = inputs[0]`
   (`library/seed/src/task/step/steps/protein_composition.py:54`). There is no call to
   `ensure_sequence_codes`; contract enforcement already happened in the runner
   (`src/task/runner.py:118`).
2. Axis names are resolved from parameters (`:55-57`), then the output name (`:58`).
3. `prepare_sequences(form, seq_dim, pos_dim, "protein_composition")` (`:59-60`) decodes
   the rows: raw `info.sequences` are preferred when the counts match the label count
   (`library/seed/src/task/step/steps/_protein_qc_utils.py:71-73`), otherwise
   `decode_sequences` runs; names come from `form.labels[sequence_dim]` (`:74`); each
   sequence is cleaned inside `try/except StepError`, failures increment `skipped` and
   drop the row (`:78-83`); an empty survivor set raises
   `protein_composition: no protein sequences with standard residues` (`:86`).
4. One count vector per surviving sequence: `rows = [composition(seq) for seq in
   sequences]` (`library/seed/src/task/step/steps/protein_composition.py:61`). The helper
   indexes `AA20 = "ACDEFGHIKLMNPQRSTVWY"` and counts each residue
   (`library/seed/src/task/step/steps/_protein_qc_utils.py:32-36`,
   `library/seed/src/task/step/steps/_diwv_table.py:2`).
5. Rows are stacked and cast to `float32` (`:62`), then a form is built with
   `dims=[seq_dim, residue_dim]`, the row label map and the fixed residue label map
   (`:63-68`), validated (`:69`) and assigned to the output port (`:70`).
6. `total = int(data.sum())` (`:71`) and the export metadata `n_proteins`,
   `skipped_unsupported`, `residues`, `total_residues`, `mean_length = total /
   len(sequences)` (`:72-78`).

Contract disagreements and code-reading findings:

- The declared input contract (`:26-44`) is stricter than the helper actually needs:
  `prepare_sequences` could happily adapt a raw-text form, yet a form whose
  `info.representation` is `sequence_text` is rejected by the engine first. Use
  `protein_instability`/`protein_properties` (empty contracts) when you need that
  adaptation, or bridge with `FastaReader`.
- The output is **counts**, although the operator is titled "composition" and its
  documentation summary says "Amino-acid composition of protein sequences". Any fraction
  is the consumer's division; see §5.
- `total_residues` is derived from the already-cast `float32` tensor (`:71`), not from
  Python integers, so it shares the 24-bit exactness limit of §5.
- The residue axis is always `AA20` order and always labelled; it never inherits the
  upstream `alphabet_map` ordering, so selecting by index is safe only within this
  operator's conventions.

## 5. Mathematics

For a cleaned sequence $s_1\dots s_L$ over the twenty standard residues
$\mathcal{A}$ = `AA20` order, the operator computes

$$ c_a(s) \;=\; \#\{\, i \in \{1..L\} : s_i = a \,\}, \qquad a \in \mathcal{A} $$

and emits the row $(c_A, c_C, \ldots, c_Y)$
(`library/seed/src/task/step/steps/_protein_qc_utils.py:32-36`). Exact identities:

- $\sum_{a} c_a(s) = L(s)$ — the row sum recovers the sequence length.
- With $n$ surviving sequences, `total_residues` $= \sum_j L_j$ and
  `mean_length` $= \frac{1}{n}\sum_j L_j$ (`library/seed/src/task/step/steps/protein_composition.py:71-78`).
- The residue **fraction** is not computed: $f_a = c_a / \sum_{a'} c_{a'}$. Since
  `clean_sequence` rejects empty sequences (`library/seed/src/task/step/steps/_protein_qc_utils.py:24-25`)
  and such rows are dropped, the denominator is always $\ge 1$ downstream, but a
  consumer must guard against a zero row only if the form was built by hand.

Units and precision: counts are dimensionless integers. They are accumulated as Python
ints and cast once to `float32` (`library/seed/src/task/step/steps/protein_composition.py:62`),
so values are exact for counts up to $2^{24} = 16\,777\,216$ per residue per sequence;
beyond that the cast rounds to the nearest representable float and the row sum drifts
from $L$.

Guards and assumptions:

- Only the twenty standard letters are counted; anything else (`B`, `J`, `O`, `U`, `X`,
  `Z`, `*`) makes `clean_sequence` raise, and the whole sequence is dropped rather than
  having its odd residues ignored
  (`library/seed/src/task/step/steps/_protein_qc_utils.py:26-29,78-83`).
- Code forms are decoded first; unknown codes become `N`
  (`library/seed/src/task/step/steps/_sequence_common.py:69-70`), so a non-standard
  character that a reader encoded as an unknown code is counted as asparagine.
  `*` (stop) and lowercase are handled by the reader/encoder, not here.
- There is no positional weighting, no windowing and no length normalisation: a 58-mer
  and a 580-mer with the same composition produce identical rows.

Interpretation and biases:

- The vector is a *composition profile*: aromatic load is `F+W+Y`, cysteine availability
  for disulfides is `C` (pairs = `C//2`), flexibility is conventionally read from `G+P`,
  and the charged fraction from `D+E+K+R`.
- Do not read the counts as concentrations: `N` counts include any residue decoded from
  an unknown code (§6 SILENT 1), and sequence-level dropping means the reported columns
  describe only the survivors.
- For derived physical quantities use the operators that implement them:
  molecular weight, GRAVY, aromaticity fraction, pI and extinction coefficient are in
  `protein_properties`/`protein_extinction` (see
  `library/seed/src/task/step/steps/protein_properties.py:103-108`), not here.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
|---|---|
| exactly one input port connected | graph compile error `…需要 1 个输入，请连接全部端口。` |
| input is a 2-D numeric form | engine contract error `需要 2 维数据` / `需要数值张量` |
| input dims carry the names given by `sequence_dim`/`position_dim` | engine contract error `需要维度 <name>` |
| `info.representation == "sequence_codes"` | engine contract error listing the upstream value |
| `info.alphabet == "protein"` | engine contract error; DNA/RNA forms are refused |
| at least one sequence with standard residues | `StepError` `protein_composition: no protein sequences with standard residues` |
| unique sequence labels | duplicate names collapse the row label map (see §6 SILENT 3) |

| error message (verbatim) | cause | fix |
|---|---|---|
| `protein_composition需要 1 个输入，请连接全部端口。` | wrong edge count (`operon/planning/graph_compiler.py:228`; a node display title replaces `protein_composition` when set) | connect exactly one producer |
| `protein_composition input 1 (proteins) contract: 需要 2 维数据` | 3-D design/structure form on the port (`src/core/contracts.py:134-136`) | bridge through `FastaReader` |
| `protein_composition input 1 (proteins) contract: 需要数值张量` | textual form (`src/core/contracts.py:137-138`) | pass a code form |
| `protein_composition input 1 (proteins) contract: 需要维度 sequence` | `sequence_dim`/input dim mismatch (`src/core/contracts.py:140-142`) | align the parameter with the producer |
| `protein_composition input 1 (proteins) contract: 缺少 info.representation` | hand-built form without metadata (`src/core/contracts.py:145-149`) | rebuild via a reader/`encode_sequences` |
| `protein_composition input 1 (proteins) contract: info.representation 需要 sequence_codes；上游为 ['sequence_text']` | raw-text form (`src/core/contracts.py:150-155`) | `FastaReader` (or `protein_instability`, whose contract is empty) |
| `protein_composition input 1 (proteins) contract: info.alphabet 需要 protein；上游为 ['dna']` | nucleotide form (`src/core/contracts.py:150-155`) | use `sequence_stats` for nucleotide statistics |
| `protein_composition: no protein sequences with standard residues` | every row had a non-standard residue (`library/seed/src/task/step/steps/_protein_qc_utils.py:86`) | clean the FASTA; no output is produced |
| `protein_composition需要 1 个输入，请连接全部端口。` (repeated with a different count) | a second edge on `in-0` | one edge only; the port cap is 20 but `inputs_arity` is 1 |

Silent-wrong-answer boundaries:

1. **SILENT** — a sequence containing a non-standard residue is dropped wholesale, not
   corrected (`library/seed/src/task/step/steps/_protein_qc_utils.py:78-83`). Only
   `info.skipped_unsupported` / export `skipped_unsupported` reveal it; the surviving
   matrix silently has fewer rows, so a positional join is wrong.
2. **SILENT** — unknown codes decode to `N`
   (`library/seed/src/task/step/steps/_sequence_common.py:69-70`), inflating the Asn column
   without any warning.
3. **SILENT** — duplicate record names collapse the row labels
   (`library/seed/src/task/step/steps/protein_composition.py:64`); the data still has *n*
   rows, but `labels[sequence_dim]` has fewer entries, and only `out.validate()` (`:69`)
   stands between that and a mislabelled table.
4. **SILENT** — counts read as fractions. A row summing to 58 is a length, not 100 %;
   dividing by 100 or plotting as a percentage produces plausible but wrong figures.
5. **SILENT** — precision: at >16.7 M residues of one residue type in one row the
   `float32` cast rounds and `total_residues` no longer equals the sum of lengths.

## 7. Complexity and resources

- Time: $O(\sum_j L_j)$ — one pass per sequence with a tuple lookup per residue
  (`library/seed/src/task/step/steps/_protein_qc_utils.py:32-36`); construction of the
  `n × 20` matrix adds $O(20n)$.
- Space: `float32` output $n \times 20$ = 80 B per sequence, plus the Python strings
  produced by `prepare_sequences`. The output is small even for $10^5$ sequences
  (≈ 8 MB).
- `estimate_memory` returns a constant `(4 MiB, 1 MiB)`
  (`library/seed/src/task/step/steps/protein_composition.py:80-82`), i.e. it does not
  scale with $n$; the plan admits the step on that fixed estimate.
- Port cap: 20 (`operon/planning/graph_models.py:67`); this operator uses exactly 1.
- Threads/GPU: none — `memory_modes: ['full']`, `supports_cuda: False`
  (`library/seed/src/task/step/steps/protein_composition.py:45-46`), single-threaded
  Python.

## 8. Environment, dependencies, resources

- environment `core` (`resources.environment`); nothing to install. Imports: `numpy`
  (`library/seed/src/task/step/steps/protein_composition.py:10-12`) and the library
  helpers `_protein_qc_utils`, `_diwv_table`, `_sequence_common`.
- descriptor `dependencies`: none (`null`); no `dependency_imports`, no binaries, no
  catalogs, no model weights.
- prepare command: none — the `core` environment ships with the application. If it were
  broken, `operon_workflow_check_environment` marks the step not ready before submission.
- degradation: none; the operator is offline and deterministic, and its result depends
  only on the input letters.

## 9. Recommended usage (verified recipe)

Shipped route fragment (`library/seed/routes/proteome_properties/task.yaml:10-16`,
parameters at `library/seed/routes/proteome_properties/parameters.json:8-17`):

```yaml
sources:
  proteins:
    path: input/protein.faa
    dims: [sequence, position]
    labels: {}
    reader: FastaReader
steps:
  - name: protein_composition
    inputs: [proteins]
    params: {output: composition}
  - name: export_results
    inputs: [composition]
    params: {format: csv, filename: protein_composition}
```

Proving job: `exec-00bce67270874891bc3dfc3578ef1139` (`T01-IL7Ra`, extra step):
"binder sequence composition, 174 residues total, mean length 58"
(`docs/ops-sop/_generated/verified_usage.json` → `protein_composition`), i.e. three
58 aa binders with `total_residues = 174` and `mean_length = 58.0`, which is exactly the
identity $\sum_j L_j = n\bar L$ of §5.

| do | don't |
|---|---|
| feed a `FastaReader` source (`[sequence, position]`, protein alphabet) | wire a 3-D `[design, atom, field]` structure form (fails `需要 2 维数据`) |
| divide by the row sum to obtain fractions, and state that you did | present the raw counts as percentages |
| select residues by label (`A`, `C`, …) | assume the column order matches another tool's alphabet |
| read `skipped_unsupported` before joining | assume one output row per input record |
| use `protein_properties` for MW/GRAVY/pI | reconstruct molecular weight from the counts by hand |

Reader before: `FastaReader`. Exporter after: `export_results` with `format: csv` — the
matrix is already 2-D and labelled, so no reshape step is needed.

## 10. Pitfalls

1. **Symptom:** a composition table whose rows do not sum to 1 (or to 100).
   **Root cause:** the operator emits counts, not fractions
   (`library/seed/src/task/step/steps/protein_composition.py:61-62`).
   **Fix:** divide each row by its sum (equivalently by the sequence length).
   `zh:` 输出是计数不是比例，需要自己按行求和再除。
2. **Symptom:** `… contract: info.representation 需要 sequence_codes；上游为
   ['sequence_text']`.
   **Root cause:** a text-producing reader was wired straight in; this operator's
   contract is const `sequence_codes`
   (`library/seed/src/task/step/steps/protein_composition.py:28-33`).
   **Fix:** put `FastaReader` in between, or compute the same counts through
   `protein_instability`-style adaptation.
3. **Symptom:** `… contract: 需要维度 seq`.
   **Root cause:** `sequence_dim` was changed but the producer still labels its axis
   `sequence` (`library/seed/src/task/step/steps/protein_composition.py:39-43`).
   **Fix:** keep `sequence_dim: sequence` unless the whole pipeline renames the axis.
4. **Symptom:** `protein_composition: no protein sequences with standard residues`.
   **Root cause:** every input record holds a residue outside the 20 standard letters
   (`library/seed/src/task/step/steps/_protein_qc_utils.py:86`).
   **Fix:** clean the FASTA first (`construct_sequence_qc` reports the offenders).
5. **Symptom:** fewer rows than FASTA records, counts shifted by one row.
   **Root cause:** per-sequence skipping
   (`library/seed/src/task/step/steps/_protein_qc_utils.py:78-83`).
   **Fix:** join by the sequence label, and check `skipped_unsupported`.
6. **Symptom:** Asn count looks too high for a construct.
   **Root cause:** unknown alphabet codes are decoded as `N`
   (`library/seed/src/task/step/steps/_sequence_common.py:69-70`).
   **Fix:** make the reader emit real residue letters (or a larger `alphabet_map`).
7. **Symptom:** two records with the same name are indistinguishable in the output.
   **Root cause:** label dict comprehension over names
   (`library/seed/src/task/step/steps/protein_composition.py:64`).
   **Fix:** unique FASTA headers.

## 11. Pre-submit checklist

- [ ] `operon_validate` passes; exactly one edge into `in-0`.
- [ ] producer dims `[sequence, position]`, `info.representation = sequence_codes`,
      `info.alphabet = protein`.
- [ ] output is `[n, 20]` `float32`; verify one row sum equals the sequence length.
- [ ] `n_proteins + skipped_unsupported == number of input records`.
- [ ] report states "counts", and any fraction shown was computed downstream.
- [ ] if MW/pI/GRAVY are also needed, add `protein_properties` rather than deriving them
      from counts.

## 12. Evidence

- `exec-00bce67270874891bc3dfc3578ef1139` — `T01-IL7Ra` extra step: composition of the
  binder sequences, `total_residues = 174`, `mean_length = 58`
  (`docs/ops-sop/_generated/verified_usage.json` → `protein_composition`).
- Step export on disk: `T01-IL7Ra/results/qc/02_protein_composition.json`, also copied to
  `T01-IL7Ra/results/req-674992525397851ca67f521e/runs/20261127T090009-1021d8eb0664/steps/02_protein_composition.json`,
  payload `{"n_proteins": 3, "skipped_unsupported": 0, "residues": [A,C,D,E,F,G,H,I,K,L,M,N,P,Q,R,S,T,V,W,Y],
  "total_residues": 174, "mean_length": 58.0}` — 174 / 3 = 58.0 exactly, so the export is
  arithmetically self-consistent and the residue axis is `AA20` order.
- That run fed a downstream operator instead of `export_results`, so no
  `protein_composition.csv` exists to hash; the count table's column labels follow
  `library/seed/routes/proteome_properties/parameters.json:8-17` when it is exported.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `protein_composition`
  (1 task, 1 job).
