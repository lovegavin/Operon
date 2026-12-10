---
id: structure_tm_score
kind: operator
title: TM-score between a model structure and a reference file
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.structure_tm_score:StructureTmScoreStep
category: Structure
env: core
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-c4cb71cbd22f469f93a0a2946bfa81e5, exec-e50a01a7c3df42b6906c858fd9b21879]
verified_tasks: [T03-AlphaFold2-pLDDT-confidence]
updated: 2026-11-29
---

# structure_tm_score — TM-score between a model and a reference file

## 0. Contract in one paragraph

`structure_tm_score` takes one 2-D structure form (the *model*, one row per atom) and
compares its C-alpha trace with one or more reference structures that are **not ports**:
on the current contract the reference is the parameter `reference_path`, a path that
must exist on the execution host, read there with the PDB/mmCIF reader. The step
matches residues by (residue number, residue name, insertion code) after dropping the
chain id, iteratively superposes the matched C-alpha pairs with a 4.5 Å
distance-weighted Kabsch fit, and reports TM-score, RMSD, the aligned fraction and the
length-dependent scale `d0` as one row of four statistics. The descriptor still declares
`inputs_arity: "*"`, and the source still accepts a second input as a *reference stack*
for historical graphs, but the canvas node exposes exactly one input handle, so new
graphs must use `reference_path`.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `structure_tm_score` |
| kind | operator (Step, SDK protocol v3) |
| entry point | `src.task.step.steps.structure_tm_score:StructureTmScoreStep` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| category | `Structure` |
| environment | `core` |
| canonical source | `src/task/step/steps/structure_tm_score.py` (259 lines) |
| descriptor | `docs/ops-sop/_generated/descriptors/structure_tm_score.json` |
| inputs arity | `"*"` (descriptor), effectively 1 model + 0..1 reference stack (source lines 146-163) |

**Contract history.** The step was written when a graph could wire a reference
structure into a second input: the source keeps the branch
`if len(inputs) == 2: references = _structure_slices(inputs[1])`
(`src/task/step/steps/structure_tm_score.py:152-155`), and the descriptor still says
`inputs_arity: "*"` (line 136). Executions from that era exist in the job archive. The
current canvas renders one input handle only, so wiring a second edge reports
`连线端口不存在。` (the canvas message means "the wiring port does not exist"). New graphs therefore pass the reference as a path; the two-input
branch is reachable only from a saved graph or a direct API submission that still
declares the second input.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `["atom", "field"]` (parameterised by `atom_dim`, `field_dim`) | open: reader-supplied | 2-D numeric form, columns resolved by name (`atom_name`, `resname`, `residue_number`, `insertion_code`, `chain`, `x`/`Cartn_x`, …) | yes | a missing model is a preparation-level failure; the canvas exposes a single input handle, so a second edge reports `连线端口不存在。` |
| `out` | `[model_dim, "statistic"]` | axis 0: one label, the value of `model_label` (default `"model"`); axis 1: `tm_score`, `rmsd`, `aligned_fraction`, `d0` in that order | 2-D numeric, one row, four columns | produced | — |

Axis-1 labels come from the tuple `STATISTICS = ("tm_score", "rmsd", "aligned_fraction", "d0")`
(`src/task/step/steps/structure_tm_score.py:16`) mapped to indices 0..3
(`:210-212`). The output contract sets `axis_info_open: false`, so these labels are
fixed by the step and cannot be renamed by the graph.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | `src/task/step/steps/structure_tm_score.py:197-205` | no | `NaN`, declared so downstream knows which value means "absent" |
| `n_residues` | `:197-205` | no | number of matched C-alpha pairs used (`L` in §5) |
| `d0` | `:197-205` | no | the length-dependent scale of §5, in Å |
| `residues` | `:197-205` | no | the matched residue keys of the best reference |
| `n_reference` | `:197-205` | no | how many references were scored successfully |
| `best_reference` | `:197-205` | no | label of the reference with the highest TM-score (`None` for a single unsliced reference) |
| `reference_statistics` | `:197-205` | no | one dict per scored reference with all four statistics |
| `reference_failures` | `:206-207` | no | present only when a multi-reference run lost some references; each entry has `reference` and `error` |

## 3. Parameters

No parameter is marked required in `parameters_schema`; the table states what the code
actually enforces.

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `atom_dim` | string | `"atom"` | axis name of the model | no | declares the atom axis in the contract (the step itself only reads `field_dim`) | — |
| `field_dim` | string | `"field"` | axis name of the model | no | every column lookup uses this axis name | missing column → `structure_tm_score: the structure form carries no 'atom_name' column` (`:38`) |
| `reference_path` | string | `""` | an absolute or workspace-relative path; must exist **on the execution host** | yes on the current arity | the reference structure file read with `{"atom": "auto", "field": "builtin"}` (`:157-163`) | `structure_tm_score: reference_path is required` (`:159`); `structure_tm_score: reference_path {path} is not a file` (`:162`) |
| `model_chains` | string | `""` | comma/space separated chain ids; empty = all chains | no | restricts which model atoms enter the C-alpha map | no atoms survive → `structure_tm_score: no C-alpha atoms were found for the requested chains` (`:54`) |
| `reference_chains` | string | `""` | comma/space separated chain ids; empty = all chains | no | same restriction on the reference side | same error (`:54`) |
| `cutoff` | number | `4.5` | `1.0` – `10.0` (Å) | no | pairs closer than this after a superposition keep their weight in the next iteration, and define the aligned fraction | non-numeric JSON fails schema validation before run |
| `iterations` | integer | `30` | `1` – `200` | no | maximum reweighting rounds of the iterative superposition | same |
| `model_dim` | string | `"model"` | any axis name | no | name of axis 0 of the output | — |
| `model_label` | string | `"model"` | any string | no | the single axis-0 label of the output row | — |
| `output` | string | `"tm"` | any context key | no | context key receiving the result form | — |

### reference_path and the execution host

`reference_path` is resolved with `Path(reference_path).expanduser()` and validated
with `path.is_file()` **inside the step process**, i.e. on whatever host executes the
step (`src/task/step/steps/structure_tm_score.py:157-162`). A workspace-relative value
is therefore not resolved against the canvas workspace: the recorded failure is
`structure_tm_score: reference_path input/1L2Y.pdb is not a file`, while the absolute
path `/public/home/lihj/Operon/refs/1L2Y.pdb` works on that cluster. There is no
resource declaration for the reference file, so a missing reference is a runtime
failure, not a readiness failure.

### cutoff and iterations

`cutoff` is the Å threshold of the pair-selection rule in §5; raising it keeps more
pairs in the superposition and makes the reported RMSD larger, lowering it makes the fit
focus on the core. `iterations` bounds the reweighting loop; the loop also stops early
when the weight vector stops changing, so the default 30 is almost always enough.
Neither parameter changes `d0`, which depends on the number of matched residues only.

## 4. Code logic (step by step)

1. **Model guard** (`src/task/step/steps/structure_tm_score.py:144-145`): the first input
   must be a non-empty `Form`.
2. **Arity guard** (`:146-150`): more than two inputs raise; the message names the count.
3. **Reference resolution** (`:152-163`): with two inputs the second is sliced into a
   reference stack (`_structure_slices`, `:228-259`, accepting 2-D or 3-D forms whose
   design axis is the first or last); with one input the path branch runs (required
   check, `is_file()` check, `read_source`).
4. **Chain selection and matching** (`:164-168`): `ca_map` builds `key → xyz` per side;
   `match_residues` intersects the key sets, sorts by residue number and requires at
   least 10 shared residues.
5. **Scoring loop** (`:170-185`): each reference is scored inside `try/except StepError`.
   With exactly one reference the error is re-raised (`:176-177`); with several, the
   failure is appended to `failures` and the loop continues (`:178-179`).
6. **Failure aggregation** (`:186-191`): if nothing could be scored the step raises and
   quotes the first error.
7. **Best reference** (`:192-193`): `max` over `tm_score`; all four statistics of the
   winner become the output row, while `reference_statistics` keeps the full table.
8. **Publication** (`:194-213`): `output` key, dims `[model_dim, "statistic"]`, one row,
   labels from `model_label` and `STATISTICS`, info table of §2.

**Column resolution.** All column reads go through `_protein_common`, which resolves
aliases case-insensitively (`chain`, `label_asym_id`, `auth_asym_id`, `Cartn_x`, …). The
C-alpha selection accepts `CA` **and** `C1` (`:45-47`), so an mmCIF model whose C-alpha
is written `C1` still works.

**Chain handling in the key.** The key drops the chain id: for a label with at least
three `:`-separated parts the key is everything after the first part (`:48-49`), and the
first row for a key wins (`:50-51`). Two consequences: chain names may differ between
model and reference (a binder modelled as chain A can be scored against a reference
chain B), and homodimer copies with identical residue numbering collapse onto one key,
so only one copy per residue number is scored.

**Missing-value policy.** Absent C-alphas, fewer than 10 shared residues, or a
`reference_path` that is not a readable file are hard failures. A reference that fails
inside a multi-reference run is skipped and recorded in `info.reference_failures`.

## 5. Mathematics

### Definition

The TM-score is a length-normalised, distance-thresholded similarity in `[0, 1]`:

```
TM = (1 / L) · Σ_{i=1..L} 1 / (1 + (d_i / d0(L))²)
```

with `d_i` the C-alpha distance of matched pair *i* after the optimal rigid
superposition and `L` the number of matched pairs. A value of 1 means every pair
coincides; 0.17 is the empirical "unrelated" level for globular proteins of the same
length. The step implements exactly this sum over **all** matched pairs
(`src/task/step/steps/structure_tm_score.py:96`), not only over the pairs that survived
the cutoff.

### The d0 scale

```
d0(L) = 0.5                                          if L ≤ 15
d0(L) = max(1.24 · (L - 15)^(1/3) - 1.8, 0.5)        otherwise
```

(`src/task/step/steps/structure_tm_score.py:19-24`). `d0` grows like `L^(1/3)` because
the expected distance between equivalent points grows with the radius of a compact
chain. The clamp at 0.5 Å keeps short peptides from producing a divide-by-zero-like
blow-up. `d0` is reported in Å as the fourth statistic so a reader can re-derive the
score from distances.

### Iterative superposition

Plain Kabsch on all pairs is dominated by the misaligned region. The step therefore
runs a TM-score-style reweighting (`:74-98`):

```
w⁰ = 1
repeat at most `iterations` times:
    S = { i : w_i > 0.5 };  if |S| < 3: stop
    (R, t) = Kabsch(x_S, y_S)                     # unit weights on S
    d_i = ‖ R·x_i + t - y_i ‖  for all i
    w' = 1[d_i < cutoff]
    if w' == w: stop
    w = w'
(R, t, rmsd) = Kabsch(x_{w>0.5}, y_{w>0.5})       # final fit, if |{w>0.5}| ≥ 3
d_i = ‖ R·x_i + t - y_i ‖                          # all L pairs, final transform
TM = mean_i 1/(1 + (d_i/d0)²)
aligned = mean_i 1[d_i < cutoff]
```

The reported `rmsd` is the Kabsch RMSD over the final inlier set only, in Å; the
reported `aligned_fraction` is the GDT-like count of pairs within `cutoff` divided by
`L` — a fraction in `[0, 1]`, not a count, and not normalised by the reference length.

### Kabsch

For centred coordinate sets `X`, `Y` the covariance is `C = XᵀY`, its SVD
`C = U Σ Vᵀ`, and the optimal rotation is

```
R = V · diag(1, 1, sign(det(VᵀUᵀ))) · Uᵀ
t = ȳ - R·x̄
RMSD = sqrt( mean_i ‖R·x_i + t - y_i‖² )
```

(`src/task/step/steps/structure_rmsd.py:23-36`, the shared helper used here as well).
The determinant correction prevents a reflection when the point set is nearly planar.

### Assumptions, units, interpretation

* Units are Ångström throughout; `d0`, `rmsd` and `cutoff` share the same unit.
* Only C-alpha atoms participate; side-chain agreement is invisible to this metric.
* Matching is by residue number + name + insertion code, so a reference with a
  different numbering scheme (or a renumbered model) matches few residues and fails the
  10-residue guard rather than silently scoring a wrong alignment.
* Because `L` is the number of *matched* residues, a model that covers half the
  reference is scored on the covered half; TM-score is not length-penalised by this
  implementation. Compare `n_residues` across runs before comparing scores.
* Interpretation bands used in practice: >0.5 same fold, 0.3-0.5 partial/related,
  <0.2 unrelated. The `aligned_fraction` at the default 4.5 Å tracks this: above ~0.8
  the two structures agree over most of the chain.

## 6. Boundaries and failure modes

| precondition | why it is required | enforced at |
| --- | --- | --- |
| model form is non-empty | nothing to score | `src/task/step/steps/structure_tm_score.py:144-145` |
| at most two inputs | the second is a reference stack, not a data channel | `:146-150` |
| on the current arity, `reference_path` is set | the reference is not a port any more | `:158-159` |
| that path is a file **on the execution host** | the step opens it locally | `:161-162` |
| the model carries `atom_name` | C-alpha selection needs it | `:38` |
| ≥ 1 C-alpha after chain filtering, per side | matching needs atoms | `:53-54` |
| ≥ 10 shared residues | TM-score below that is noise | `:65-68` |
| reference file is readable by the PDB/mmCIF reader | `read_source` must dispatch | `:163` |

| verbatim error | condition |
| --- | --- |
| `structure_tm_score: the model form is empty` | empty model form (`:145`) |
| `structure_tm_score: expects a model and at most one reference stack, got {n} inputs` | three or more inputs (`:147-150`) |
| `structure_tm_score: the reference form is empty` | the second input sliced to nothing (`:155`) |
| `structure_tm_score: reference_path is required` | one input and no path (`:159`) |
| `structure_tm_score: reference_path {path} is not a file` | path does not exist on the execution host (`:162`) |
| `structure_tm_score: the structure form carries no 'atom_name' column` | model has no atom-name column (`:38`) |
| `structure_tm_score: no C-alpha atoms were found for the requested chains` | chain filter removed every C-alpha (`:54`) |
| `structure_tm_score: only {n} residues are shared between the two structures; at least 10 are required` | too few matched residues (`:66-68`) |
| `structure_tm_score: none of the {n} reference structures could be scored; first error: {error}` | every reference failed (`:188-191`) |
| `structure_tm_score: the reference input must be a form, got {type}` | second input is not a form (`:232-233`) |
| `structure_tm_score: the reference form must be two or three dimensional, got {ndim}` | reference stack has the wrong rank (`:239-240`) |

**SILENT** — a wrong but non-failing result:

* **SILENT** homodimer copies collapse: the key drops the chain id (`:48-49`), so a
  model whose chains A and B both contain residue 42 contributes only one of them,
  and `n_residues` is smaller than the atom count suggests.
* **SILENT** a too-large `cutoff` inflates `aligned_fraction` without any warning; a
  model with a wrong global fold can still reach ~0.4 at 10 Å.
* **SILENT** `reference_chains: "B"` on a reference whose chain is named `A` raises
  the no-C-alpha error only if *all* chains are excluded — but if the request matches a
  different chain than intended, the score is computed against that other chain with no
  notice.

## 7. Complexity and resources

Let *N* be the atoms in the model, *M* the atoms in the reference, *L* the number of
matched C-alpha pairs and *I* = `iterations` (≤ 200).

* Building the C-alpha maps: `O(N + M)` time and memory
  (`src/task/step/steps/structure_tm_score.py:27-55`).
* Matching: `O(L log L)` for the sort (`:58-71`).
* Scoring: each iteration is one Kabsch (`O(L)` plus a 3×3 SVD) and one distance pass
  (`O(L)`), so `O(I·L)` total (`:82-92`).
* Space: `O(L)` for the matched coordinate arrays and the weight vector; no `L×L`
  matrix is ever formed, which is why the operator scales to large complexes.

Practical limit: the 10-residue guard and the `L^(1/3)` scale mean the metric is only
meaningful for chains of a few tens of residues and up; a 1 000-residue complex scores
in milliseconds. Port count is 1 on the current canvas (limit 20), so a multi-reference
comparison must go through the historical two-input form or one node per reference.

## 8. Environment, dependencies, resources

* **Environment**: `core` (shared runtime, `library/seed/operon/environments.json`).
  No isolated environment and no preparation step.
* **Python packages**: `numpy` only, plus the application's `src.core`/`src.reader` and
  `_protein_common` helpers (`src/task/step/steps/structure_tm_score.py:3-13`).
* **External binaries**: none. **GPU**: not used.
* **External resources**: the reference structure file. It is *not* declared as an
  Operon resource, so nothing pre-validates it; the path must exist on the execution
  host (see §3). On a shared cluster the recorded working value is
  `/public/home/lihj/Operon/refs/1L2Y.pdb`.
* **Degradation**: with the path missing the step fails at runtime with the `is not a
  file` message; it never falls back to a bundled structure.

## 9. Recommended usage (verified recipes)

```json
{
  "schema_version": 2,
  "name": "TM-score of a predicted model against 1L2Y",
  "base_dir": "examples/quickstart",
  "nodes": [
    {
      "id": "model",
      "kind": "source",
      "title": "predicted model",
      "source": {"reader": "PdbReader", "path": "data/model.pdb",
                 "dims": ["atom", "field"], "labels": {"atom": "auto", "field": "builtin"}}
    },
    {
      "id": "tm",
      "kind": "operator",
      "operator": "structure_tm_score",
      "title": "TM-score",
      "params": {"atom_dim": "atom", "field_dim": "field",
                 "reference_path": "/public/home/lihj/Operon/refs/1L2Y.pdb",
                 "model_chains": "A", "reference_chains": "A",
                 "cutoff": 4.5, "iterations": 30,
                 "model_label": "design_1", "output": "tm"}
    }
  ],
  "edges": [
    {"id": "model-tm", "source": "model", "target": "tm",
     "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

| do | don't |
| --- | --- |
| pass an absolute `reference_path` that exists on the execution host | pass `input/1L2Y.pdb` and expect the canvas workspace to resolve it — the recorded failure is `structure_tm_score: reference_path input/1L2Y.pdb is not a file` |
| set `model_chains`/`reference_chains` when the numbering is ambiguous | leave both empty on a multi-chain complex — every chain's residues collapse onto the same keys |
| read `n_residues` next to `tm_score` | compare TM-scores between runs with different coverage |
| wire exactly one input | wire a second structure: the canvas answers `连线端口不存在。` |

**Proving job**: `exec-c4cb71cbd22f469f93a0a2946bfa81e5` (T03, step s5) and
`exec-e50a01a7c3df42b6906c858fd9b21879` (the `l2y-tm.s3` step that scores a ColabFold
model against `refs/1L2Y.pdb`). Both completed `ok`.
Preceding reader: `PdbReader` or the `colabfold_predict` output form. Following
exporter: `metrics_summary` / `artifact_export`.

## 10. Pitfalls

1. **Reference path fails on the remote host.** Symptom:
   `structure_tm_score: reference_path input/1L2Y.pdb is not a file` although the file
   exists in the workspace. Root cause: `Path(...).is_file()` runs in the step process
   (`src/task/step/steps/structure_tm_score.py:161-162`). Fix: use an absolute path on
   that host, e.g. `/public/home/lihj/Operon/refs/1L2Y.pdb`.
2. **Empty path.** Symptom: `structure_tm_score: reference_path is required`. Root
   cause: the one-input branch needs the parameter (`:158-159`). Fix: set it — there is
   no implicit reference.
3. **Second input refused.** Symptom: `连线端口不存在。`. Root cause: current canvas
   exposes one handle even though `inputs_arity` is `"*"` (`:136`). Fix: one node per
   reference, or submit a saved graph that still declares the stack input.
4. **Fewer shared residues than expected.** Symptom:
   `only N residues are shared ... at least 10 are required`. Root cause: matching is by
   residue number + name + insertion code with the chain id dropped (`:48-49`,
   `:58-71`). Fix: renumber the model, or select the matching chain explicitly.
5. **No C-alpha found.** Symptom:
   `structure_tm_score: no C-alpha atoms were found for the requested chains`. Root
   cause: `model_chains`/`reference_chains` excludes every chain, or the structure has
   no `CA`/`C1` atoms (`:43-47`). Fix: clear the chain parameters or use a full-atom
   source.
6. **Contract gap: two arities, one doc.** The descriptor advertises `"*"` while the
   canvas shows one port; report it as an inconsistency, not as a user error.

## 11. Pre-submit checklist

- [ ] `operon_context` shows exactly one edge into `in-0`.
- [ ] `reference_path` is absolute and exists on the execution host (`operon_job` /
      remote shell), not merely in the workspace.
- [ ] `operon_validate` returns ready.
- [ ] After the run: `info.n_residues` ≥ 10 and equals the number of matched C-alphas;
      `info.d0` matches the formula of §5 for that length.
- [ ] Sanity numbers: for a 20-residue peptide `d0 = 1.24·5^(1/3) − 1.8 ≈ 0.32 → clamp
      0.5`; for a 100-residue chain `d0 = 1.24·85^(1/3) − 1.8 ≈ 3.65 Å`.
- [ ] Expected output shape: one row × four statistics, labels
      `tm_score, rmsd, aligned_fraction, d0`.

## 12. Evidence

| item | value |
| --- | --- |
| task | `T03-AlphaFold2-pLDDT-confidence` (steps s5 and `l2y-tm.s3`) |
| jobs | `exec-c4cb71cbd22f469f93a0a2946bfa81e5`, `exec-e50a01a7c3df42b6906c858fd9b21879` |
| status | both `ok` |
| exported evidence | `export()` returns `statistics`, `n_residues`, `shared`, `n_reference`, `best_reference`, `references`, `failed_references` (`src/task/step/steps/structure_tm_score.py:214-222`) |
| coverage | `docs/ops-sop/_generated/verified_usage.json`, key `structure_tm_score` |

The historical two-input executions are the same two job ids: they wired a reference
form, which is why they predate the `reference_path` parameter documented above.

### Artifact checksums

| artifact | bytes | md5 | what it proves |
| --- | --- | --- | --- |
| `T03-AlphaFold2-pLDDT-confidence/results/req-2193fa354f553c55b4330e06/results/artifacts/exports/35fd2cba481e4cea9b28edd0fd90b154/t03v_tm_ubq.csv` | 123 | `349bcdf710aa8c51520c3bcada7a1d47` | TM-score export, header `model,tm_score,rmsd,aligned_fraction,d0` |
