---
id: protein_properties
kind: operator
title: Protein properties
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.protein_properties:ProteinPropertiesStep
category: Omics
env: core
verified_jobs: [exec-a84c5ce4362d4f6b96493da065291fe3, exec-02e7a2675aa04866a7a4b40c2f6ca36c]
verified_tasks: [T01-IL7Ra, T02-GLP1R-ACTIVATE-VHH]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`protein_properties` takes exactly one input port carrying a sequence-code form
(2-D `[sequence, position]`, protein alphabet) and returns one dense 2-D form
`[sequence, statistic]` with five per-sequence numbers whose column order is fixed by
the label map `length=0, molecular_weight=1, isoelectric_point=2, gravy=3,
aromaticity=4` (`library/seed/src/task/step/steps/protein_properties.py:110-117`).
The caller must guarantee that the sequences are proteins made of the twenty standard
residues; there is no nucleotide support and no per-position output. Do **not** use it
when you need instability index, extinction coefficient, charge at a given pH, or any
per-residue profile — those are separate operators (`protein_instability`,
`protein_extinction`, `protein_charge_curve`, `protein_gravy_window`).

## 1. Identity and provenance

- kind `operator`, id `protein_properties`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.task.step.steps.protein_properties:ProteinPropertiesStep`.
- declaring module `library/seed/src/task/step/steps/protein_properties.py` (124 lines).
- documentation sidecar `protein_properties.ProteinPropertiesStep.md` (descriptor
  `documentation.status = generated`), summarized in
  `docs/ops-sop/_generated/descriptors/protein_properties.json`.
- shipped by the `seed` library bundle (`library/seed/operator_index.json`).
- related operators that are easy to confuse with this one:
  - `protein_instability` — same input form, one statistic (Guruprasad index) plus a
    `stable` flag; `protein_properties` does **not** compute instability.
  - `protein_extinction` — A280/extinction from Trp/Tyr/cystine, using
    `_protein_qc_utils.extinction_coefficients` (`library/seed/src/task/step/steps/protein_extinction.py:63`); not
    computed here.
  - `protein_composition` — returns per-residue **counts**, not summary numbers.
  - `protein_charge_curve` — pH→charge curve using a *different* pKa table
    (see §10 item 3).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | `[sequence, position]` (declared contract is empty, so the dim names are not enforced — see §4) | sequence labels become the output row labels; position labels are unused | `sequence_codes` with `info.alphabet_map`, or any form carrying `info.sequences` raw strings (adapted in-place) | yes, exactly 1 | `protein_properties需要 1 个输入，请连接全部端口。` (`operon/planning/graph_compiler.py:228`, node title interpolated) |
| out-0 | `[sequence, statistic]` | `statistic` = labels in §2b; `sequence` = input sequence labels | dense `float32` | — | — |

The declared output contract names the statistic columns exactly
(`library/seed/src/task/step/steps/protein_properties.py:110-117`):

| statistic index | label | unit |
|---|---|---|
| 0 | `length` | residues (standard only, see §6 SILENT 2) |
| 1 | `molecular_weight` | Da |
| 2 | `isoelectric_point` | pH units |
| 3 | `gravy` | dimensionless (Kyte–Doolittle) |
| 4 | `aromaticity` | fraction in [0, 1] |

`info` keys **read** by the implementation (all optional in practice):

| info key | written by | required | semantics |
|----------|-----------|----------|-----------|
| `representation` | `encode_sequences` / readers | no | `"sequence_codes"` short-circuits adaptation and the form is used as-is (`library/seed/src/task/step/steps/_protein_common.py:61`) |
| `sequences` | `FastaReader`, `construct_sequence_qc` | no | raw per-sequence strings; when present, codes are rebuilt from these instead of decoded (`library/seed/src/task/step/steps/_protein_common.py:63`) |
| `alphabet` | `encode_sequences` | no | defaults to `"protein"` when the form is adapted (`library/seed/src/task/step/steps/_protein_common.py:69`) |
| `alphabet_map` | `encode_sequences` | **yes** for code forms | character→code map; missing it aborts `decode_sequences` (`library/seed/src/task/step/steps/_sequence_common.py:57`) |
| `unknown_code` | `encode_sequences` | no | default `5`; that code decodes to `N` (`library/seed/src/task/step/steps/_sequence_common.py:61` and `:69-70`) |

Output `info` written: only `{"missing_code": np.nan}`
(`library/seed/src/task/step/steps/protein_properties.py:116-117`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `sequence_dim` | string | `sequence` | any dim name present in the input | no | name of the sequence axis, passed to adaptation and decode | `sequence input expected [<sequence_dim>, <position_dim>], got …` |
| `position_dim` | string | `position` | any dim name present in the input | no | name of the position axis; used only for validation/decoding | same as above |
| `output` | string | unset (`null`) | any step-unique name | no | output form name; `None` → `self.name` (the step name) | none |

### output

Resolution order: `output` param → operator name. Code:
`out_name = str(ctx.step_params.get("output", self.name) or self.name)` at
`library/seed/src/task/step/steps/protein_properties.py:99`; the name is then used verbatim as the
returned form name. Downstream steps and `export_results` must reference that exact
name, so when you override `output` on a canvas the edge is already rewired for you —
when you hand-write a route JSON (`library/seed/routes/*/parameters.json`), keep
`params.output` and the `inputs` of the next step in sync.

## 4. Code logic (step by step)

1. `run()` reads the two dimension names (`library/seed/src/task/step/steps/protein_properties.py:96-97`).
2. `ensure_sequence_codes(inputs[0], seq_dim, pos_dim)` is called first
   (`library/seed/src/task/step/steps/protein_properties.py:98`). If the form already declares
   `representation == "sequence_codes"` it is returned untouched; otherwise raw
   `info["sequences"]` are upper-cased, mapped to the `protein` alphabet and re-encoded
   (`library/seed/src/task/step/steps/_protein_common.py:61-90`). **Contract disagreement
   (first-class finding):** the operator declares an *empty* input contract
   (`library/seed/src/task/step/steps/protein_properties.py:77-82`, `numeric=False`, `info={}`, `dims=[]`),
   so nothing about the input is enforced by the engine; all type checks happen in this
   helper at run time.
3. `decode_sequences(form, seq_dim, pos_dim)` turns codes back into strings
   (`library/seed/src/task/step/steps/protein_properties.py:100`,
   `library/seed/src/task/step/steps/_sequence_common.py:45-74`). Decoding stops at the first
   non-finite cell (NaN padding), so trailing padding never becomes residues, and any
   code not present in `alphabet_map` becomes `"N"`.
4. Non-standard residues are dropped: `clean = "".join(aa for aa in seq if aa in _MW)`
   (`library/seed/src/task/step/steps/protein_properties.py:103`). Everything below uses `clean`.
5. `n = len(clean)`; `mw = Σ _MW[aa] − 18.01524·(n−1)` when `n > 0`
   (`library/seed/src/task/step/steps/protein_properties.py:104-105`).
6. `gravy = Σ _GRAVY[aa] / n`, and `aromaticity = #{F,W,Y} / n`, each guarded by a
   zero-length test that substitutes `nan` (`library/seed/src/task/step/steps/protein_properties.py:106-107`).
7. Isoelectric point: `_isoelectric(clean)` when `clean` is non-empty, otherwise the
   hard-coded fallback `7.0` (`library/seed/src/task/step/steps/protein_properties.py:108`).
8. The five numbers are packed into one row in the order above
   (`library/seed/src/task/step/steps/protein_properties.py:108`) and cast to `float32`
   (`library/seed/src/task/step/steps/protein_properties.py:109`).
9. Output form: dims `[sequence_dim, "statistic"]`, labels
   `{"length": 0, "molecular_weight": 1, "isoelectric_point": 2, "gravy": 3, "aromaticity": 4}`
   (`library/seed/src/task/step/steps/protein_properties.py:110-115`), `info.missing_code = NaN`
   (`library/seed/src/task/step/steps/protein_properties.py:116-117`).
10. `export()` reports `n_sequences` and the `statistics` label list
    (`library/seed/src/task/step/steps/protein_properties.py:120-121`).

## 5. Mathematics

Let $s = s_1\dots s_n$ be the decoded sequence restricted to the twenty standard
residues (`library/seed/src/task/step/steps/protein_properties.py:103`).

**Length.** $n$ = number of standard residues, *not* the number of input positions.

**Molecular weight (Da).** Average-residue masses $M_a$ from
`library/seed/src/task/step/steps/protein_properties.py:13-18`; one water molecule is lost per
peptide bond:

$$ \mathrm{MW} = \sum_{i=1}^{n} M_{s_i} - 18.01524\,(n-1), \qquad \mathrm{MW}(n=0) = 0.0 $$

Assumptions: linear chain, no N-formyl/Met cleavage, no disulfides, no PTMs, average
(not monoisotopic) masses. Units Da. Because the residues are the *residue* masses
already, the correction is $-(n-1)$ waters, not $-n$; for $n=1$ the formula returns the
free amino acid mass.

**GRAVY (grand average of hydropathicity).** Kyte–Doolittle hydropathies
$h_a$ (`library/seed/src/task/step/steps/protein_properties.py:19-24`):

$$ \mathrm{GRAVY} = \frac{1}{n}\sum_{i=1}^{n} h_{s_i}, \qquad \mathrm{GRAVY}(n=0)=\mathrm{NaN} $$

Range is $[-4.5, 4.5]$; positive means net hydrophobic. It is a *mean*, so a short
hydrophobic patch in a long hydrophilic protein averages away — use
`protein_gravy_window` for windows. No length normalisation by hydrophobicity scale
weighting beyond the arithmetic mean; unknown residues are already excluded by step 4.

**Aromaticity.** $\mathrm{ARO} = n_{F}+n_{W}+n_{Y}$ divided by $n$
(`library/seed/src/task/step/steps/protein_properties.py:107`), i.e. the fraction of Phe, Trp
and Tyr (Lobry & Gautier definition). Value in $[0,1]$; globular proteins typically
0.05–0.10. `NaN` only when $n=0$.

**Isoelectric point.** Charge as a function of pH uses independent
Henderson–Hasselbalch terms for every ionisable group, with the Bjellqvist/EMBOSS pKa
set hard-coded at `library/seed/src/task/step/steps/protein_properties.py:25-27`
(C 8.18, D 3.65, E 4.25, H 6.00, K 10.53, R 12.50, Y 10.07, N-term 9.69, C-term 2.34):

$$ q(\mathrm{pH}) = \underbrace{\frac{1}{1+10^{\mathrm{pH}-9.69}}}_{\text{N-term}}
- \underbrace{\frac{1}{1+10^{2.34-\mathrm{pH}}}}_{\text{C-term}}
+ \sum_{a\in\{K,R,H\}} \frac{n_a}{1+10^{\mathrm{pH}-\mathrm{p}K_a}}
- \sum_{a\in\{D,E,C,Y\}} \frac{n_a}{1+10^{\mathrm{p}K_a-\mathrm{pH}}} $$

which is exactly the branch structure of
`library/seed/src/task/step/steps/protein_properties.py:30-49` (N-term added at `:47`, C-term
subtracted at `:48`, basic residues `:42-46`, acidic `:34-40`). pI solves $q(\mathrm{pH})=0$
by bisection on $[0,14]$ with a fixed 60 iterations
(`library/seed/src/task/step/steps/protein_properties.py:52-60`):

```
lo, hi = 0.0, 14.0
for _ in range(60):
    mid = 0.5*(lo+hi)
    if q(mid) > 0: lo = mid      # protein still positive → pI is higher
    else:          hi = mid
return 0.5*(lo+hi)
```

Assumptions/guards:
- $q$ is strictly decreasing in pH, so the sign test is a valid bisection predicate;
  60 iterations halve the bracket to $14\cdot2^{-60}\approx1.2\times10^{-17}$, far below
  float32 resolution — the returned value is the root, not an approximation artefact.
- **Saturation:** if $q(0)<0$ the bracket collapses to `0.0`; if $q(14)>0$ it collapses
  to `14.0`. Both are reported without a warning (see §6 SILENT 4).
- **Empty fallback:** `n=0` yields the constant `7.0`
  (`library/seed/src/task/step/steps/protein_properties.py:108`).
- Free cysteines are treated as ionisable (pKa 8.18); disulfide-bonded cysteines are
  *not* removed, so pI of a cysteine-rich, disulfide-rich protein is biased low.
- No pKa for His-exposed vs buried microenvironments, no ionic-strength correction,
  no terminal-modification handling. The value is a sequence-level estimate; compare
  with `protein_charge_curve` knowing that operator uses a *different* pKa set (§10.3).

**What is deliberately not computed:** instability index, extinction coefficient,
charge at a fixed pH, hydrophobic moment, per-window GRAVY. Those are separate
operators; do not expect extra columns here.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
|---|---|
| exactly one connected input port | graph compile error `…需要 1 个输入，请连接全部端口。` |
| input is a form object (never a bare path) | readers must precede; a path string is not a form |
| 2-D sequence form, dims matching `sequence_dim`/`position_dim` | `StepError` from `decode_sequences` |
| `info.alphabet_map` present when `representation == "sequence_codes"` | `StepError`, no output form |
| residues are the 20 standard amino acids | non-standard residues are dropped from all five numbers (§6 SILENT 2), empty result → NaN/7.0 |
| protein (not nucleotide) alphabet | nucleotide codes decode to a garbage string of `A/C/G/T`, then most residues are dropped → `length`≈0 → `NaN`/`7.0`; **no error** (§6 SILENT 1) |

| error message (verbatim) | cause | fix |
|---|---|---|
| `protein_properties需要 1 个输入，请连接全部端口。` | wrong number of edges into the node (`operon/planning/graph_compiler.py:228`) | connect exactly one producer |
| `sequence input must be 2D, got ndim={form.data.ndim}` | 1-D (file) or 3-D (structure) form on the port (`library/seed/src/task/step/steps/_sequence_common.py:47`) | insert `FastaReader`/`construct_sequence_qc`/`structure_extract_chain` bridge |
| `sequence input expected [{sequence_dim}, {position_dim}], got {form.dims}` | dim names differ from the params (`library/seed/src/task/step/steps/_sequence_common.py:50-52`) | set `sequence_dim`/`position_dim` to the producer's names |
| `sequence input is not a sequence_codes Form` | form has no codes and no `info.sequences` (`library/seed/src/task/step/steps/_sequence_common.py:54`) | pass a code form; the operator cannot consume ordinary text |
| `sequence input has no info.alphabet_map` | code form built by hand without the map (`library/seed/src/task/step/steps/_sequence_common.py:57`) | rebuild through `encode_sequences`/a reader |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — nucleotide input: DNA codes are valid codes, so decoding yields a
   string like `ACGT…`; step 4 then keeps only `A`, `C`, `G`, `T` ∩ `_MW` = `{A, C, T}`
   and silently reports a truncated "protein". Fix: never route `dna`/`rna` forms here.
2. **SILENT** — non-standard residues (`B`, `Z`, `X`, `U`, `O`, `*`) are dropped by
   `library/seed/src/task/step/steps/protein_properties.py:103`, so `length`, `MW`, `GRAVY`
   and `aromaticity` describe a *shorter* sequence than the caller supplied. `length`
   is the tell: compare it with the reader's sequence length.
3. **SILENT** — unknown codes decode to `N`
   (`library/seed/src/task/step/steps/_sequence_common.py:69-70`) *before* the filter, so a
   character such as `X` may be counted as asparagine (mass 132.12, hydropathy −3.5)
   instead of being dropped. This is the most dangerous case: the numbers look
   plausible.
4. **SILENT** — pI saturation at exactly `0.0` or `14.0` for extremely acidic/basic
   sequences, and the `7.0` fallback for an empty cleaned sequence
   (`library/seed/src/task/step/steps/protein_properties.py:108`); neither is flagged.

## 7. Complexity and resources

- Time: $O(\sum_i n_i)$ residue operations per row plus $60\cdot n_i$ charge terms per
  sequence in `_isoelectric` (`library/seed/src/task/step/steps/protein_properties.py:52-60`) — i.e.
  $O(n)$ per sequence, $O(60\,\bar n\,n_{seq})$ overall. $n_{seq}$ = rows, $\bar n$ =
  mean length. No quadratic term, no threads.
- Space: dense `float32` output $n_{seq}\times5$ (40 B per sequence) — negligible; the
  decoded Python strings are the real cost.
- Practical limits: 100 000 short sequences run in seconds; port cap is 20
  (`operon/planning/graph_models.py:67`), only one input is used here.
- GPU: none. `resources.supports_cuda = false` in the descriptor.

## 8. Environment, dependencies, resources

- environment `core` (built-in interpreter; no isolated env to prepare).
- package pins: descriptor `dependencies = null`, no `dependency_imports`; the code
  needs only `numpy` (shipped with `core`) plus the library's own helpers.
- external binaries: none. No network endpoints, no catalog/resource ids.
- prepare command: nothing to install. `kind: core` steps are ready on a fresh
  installation; `operon_workflow_check_environment` returns them as ready.
- degradation: none — there is no optional resource, so the operator never degrades to
  a stub. If a dependency were missing the module import itself would fail at library
  load, not per step.

## 9. Recommended usage (verified recipes)

Reader → operator → exporter. Same shape as the shipped route
`library/seed/routes/proteome_properties/task.yaml:1-21` (which uses
`protein_composition`, `protein_extinction`, `protein_instability` in the identical
pattern):

```yaml
sources:
  seqs:
    path: input/designs.faa
    dims: [sequence, position]
    labels: {}                 # or {sequence: builtin, position: auto}
    reader: FastaReader
parameters_file: parameters.json
steps:
  - name: protein_properties
    inputs: [seqs]
    params: {output: props}
  - name: export_results
    inputs: [props]
    params: {format: csv, filename: protein_properties}
```

Proving jobs (8 designed sequences, 58 aa each, `T01-IL7Ra` step `props` and
`T02-GLP1R-ACTIVATE-VHH` step `props`): `exec-a84c5ce4362d4f6b96493da065291fe3`,
`exec-02e7a2675aa04866a7a4b40c2f6ca36c`. The CSV in that run was written as
`t01_properties_route_props.csv` with one row per sequence and the five statistic
columns.

| do | don't |
|---|---|
| bridge FASTA through `FastaReader` (dim `[sequence, position]`) | feed a `.pdb`/structure form or a bare path |
| read columns by label (`gravy`, `isoelectric_point`) | rely on positional order only |
| use it as a quick screening panel | expect instability or extinction here |
| confirm `length` equals the FASTA length | ignore `length` when non-standard residues are possible |

The output is tabular (`[sequence, statistic]`, both labeled) so
`export_results` writes it as CSV directly — no reshaping needed. For figures use the
`histogram`/`scatter` report nodes on the `statistic` axis.

## 10. Pitfalls

1. **Symptom:** the CSV has no instability/extinction columns.
   **Root cause:** only five statistics are assembled (`library/seed/src/task/step/steps/protein_properties.py:108`);
   those quantities belong to `protein_instability` and `protein_extinction`.
   **Fix:** add the other operator as a sibling step on the same `seqs` port.
   `zh:` 这个算子只给五项：长度/分子量/等电点/GRAVY/芳香性。
2. **Symptom:** `sequence input must be 2D, got ndim=3`, typically after ProteinMPNN or
   RFdiffusion.
   **Root cause:** those operators emit structure forms (`[design, atom, field]`); the
   property panel wants 1-D sequences (`library/seed/src/task/step/steps/_sequence_common.py:47`).
   **Fix:** insert `FastaReader` on the design FASTA (the verified workaround in
   `T01-IL7Ra` step `s7`), or `structure_extract_chain` + a sequence extractor.
3. **Symptom:** pI disagrees with the charge curve of the same sequence.
   **Root cause:** two pKa tables in the tree — `protein_properties` uses
   `{C 8.18, D 3.65, E 4.25, H 6.0, K 10.53, R 12.5, Y 10.07, N-term 9.69, C-term 2.34}`
   (`library/seed/src/task/step/steps/protein_properties.py:25-27`) while
   `protein_charge_curve` uses `_protein_props.PKA`
   `{Nterm 8.60, Cterm 3.60, D 3.90, E 4.10, C 8.50, Y 10.10, H 6.50, K 10.80, R 12.50}`
   (`library/seed/src/task/step/steps/_protein_props.py:14-17`). They agree only for Arg.
   **Fix:** treat pI as a sequence-level estimate from the EMBOSS/Bjellqvist set and do
   not require consistency with `protein_charge_curve`; if you need one number for a
   report, quote the source table with it.
4. **Symptom:** `length` is shorter than the FASTA sequence, `MW` looks low.
   **Root cause:** residues outside `_MW` are dropped
   (`library/seed/src/task/step/steps/protein_properties.py:103`), and unknown codes
   become `N` first (`library/seed/src/task/step/steps/_sequence_common.py:69-70`).
   **Fix:** clean sequences with `construct_sequence_qc` or check `length` against the
   reader's row length before publishing numbers.
5. **Symptom:** pI exactly `7.0` or `14.0`.
   **Root cause:** empty-sequence fallback (`library/seed/src/task/step/steps/protein_properties.py:108`) or
   bisection saturation (`library/seed/src/task/step/steps/protein_properties.py:52-60`).
   **Fix:** check `length > 0` and the sign of the charge at pH 7 first.
6. **Symptom:** route JSON runs but the downstream step sees `None`.
   **Root cause:** `output` was renamed in `params.output` while the next step still
   references the old name (`library/seed/src/task/step/steps/protein_properties.py:99`).
   **Fix:** update both names, or leave `output` unset and use the step name.

## 11. Pre-submit checklist

- [ ] `operon_validate` reports the step ready and the port count is 1 (`in-0` connected).
- [ ] producer dims are `[sequence, position]` (or set `sequence_dim`/`position_dim` to match).
- [ ] producer is a protein code form; no `dna`/`rna` form upstream.
- [ ] `output` name matches every downstream reference and the exporter filename.
- [ ] expected shape: `[n_sequences, 5]` float32, labels
      `length, molecular_weight, isoelectric_point, gravy, aromaticity`.
- [ ] sanity numbers: a 58-residue designed binder has `MW ≈ 6.2–6.6 kDa`, `GRAVY` in
      `[-1, 1]`, `aromaticity` in `[0.02, 0.15]`, `pI` in `[4, 11]`; `length == 58` when
      the input has no non-standard residues.

## 12. Evidence

- `exec-a84c5ce4362d4f6b96493da065291fe3` — `T01-IL7Ra` step `props`, 8 sequences →
  `t01_properties_route_props.csv` (GRAVY, pI, MW, aromaticity per sequence).
- `exec-02e7a2675aa04866a7a4b40c2f6ca36c` — `T02-GLP1R-ACTIVATE-VHH` step `props`,
  8 sequences, same five statistics.
- Cross-checks in the same workspace: `protein_instability` on those 8 designs returned
  `52.81 / 42.02 / 68.58 / 60.96 / 48.93 / 55.10 / 33.12 / 51.55`, all on 58 aa
  sequences — the `length` column of this operator is the internal consistency check.
- Exported table (T01) at
  `T01-IL7Ra/results/req-0d4118d02a02c5928c0bb854/artifacts/exports/2b4f399991594f258373dadce676dd03/t01_properties_route_props.csv`:
  727 B, md5 `142d7fc1c2acf47b1740b47d66906d58`, header
  `sequence,length,molecular_weight,isoelectric_point,gravy,aromaticity`, 8 rows x 58 aa,
  MW 6660.34-7051.29, pI 4.3817-9.4962 (one basic design), GRAVY -1.8431..-0.5707,
  aromaticity 0.01724-0.08621.
- Exported table (T02) at
  `T02-GLP1R-ACTIVATE-VHH/results/req-c7bf0ba6408acf89e31c78ec/artifacts/exports/4ba2c372b11c43b492eabfa20277bbe9/t02_props.csv`:
  717 B, md5 `507b5a2e8f56fe048d06a174643ebd84`, 8 rows x 58 aa, MW 6121.93-6943.84,
  pI 3.99188-4.99093, GRAVY -1.30172..+0.57241, aromaticity 0-0.06897.
- Both tables carry `length = 58.0` on every row, i.e. the 58-residue binder generated
  by the contig `B21-213/0 58`; the row count equals the number of MPNN sequences fed in.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `protein_properties`.
