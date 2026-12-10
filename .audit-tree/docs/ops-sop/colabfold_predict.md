---
id: colabfold_predict
kind: operator
title: ColabFold structure prediction
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.colabfold_predict:ColabfoldPredictStep
category: Machine Learning
env: colabfold
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-27980eb31c28448f809b024a9a86971b, exec-f51eef9c4c684da9b9f350b28e3938f3, exec-aeb2bb198a884d7bbc0bf0d87d3edebb, exec-62f1c9e5f00746bcb0060b838eb978cc, exec-90eb303d1eef4bebb361fc1d27799b2e]
verified_tasks: [T01-IL7Ra, T02-GLP1R-ACTIVATE-VHH, T03-AlphaFold2-pLDDT-confidence]
updated: 2026-11-29
---

# colabfold_predict — one sequence in, one rank-001 model out

## 0. Contract in one paragraph

`colabfold_predict` runs the official `colabfold_batch` runner on one amino-acid sequence
(optionally an N-chain heteromer built from `partner_fasta` plus `partner_fastas`) and returns the rank-001 PDB
as a structure form, with `mean_plddt`, `ptm`, `max_pae` and `n_residues` copied from the
ColabFold scores JSON. It owns no model code: MSA construction, the network and the
relaxation all happen inside `colabfold_batch`, which is why the operator's behaviour
depends on the mode (`single_sequence`, `mmseqs2_uniref`, `mmseqs2_uniref_env`), on whether
an MMseqs2 database is present locally, and on network access to the ColabFold MSA server.
The output port is a 2-D `[atom, field]` structure; the scores are additionally retained as
a JSON artifact.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `colabfold_predict` |
| kind | operator (Step, SDK protocol v3) |
| entry point | `src.task.step.steps.colabfold_predict:ColabfoldPredictStep` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| category | `Machine Learning` |
| environment | `colabfold` (isolated; must be prepared before first use) |
| canonical source | `src/task/step/steps/colabfold_predict.py` (546 lines) |
| descriptor | `docs/ops-sop/_generated/descriptors/colabfold_predict.json` |
| inputs arity | `1` |
| declared dependencies | `numpy>=1.24` (the heavy dependencies live in the environment) |

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[]` — a 0-D form, i.e. no axes | none | either a sequence form (codes over `sequence_dim`/`position_dim`) or a design form carrying raw strings in `info["sequences"]` | yes | empty sequence guard: `colabfold_predict: the input sequence is empty` (`src/task/step/steps/colabfold_predict.py:409`) |
| `out` | `["atom", "field"]` | from the PDB reader (`atom: auto`, `field: builtin`) | 2-D structure form rebuilt with `read_source` from the predicted PDB | produced | — |

The input contract declares `"dims": []` and `"numeric": True`
(`src/task/step/steps/colabfold_predict.py:381`) although the payload is a *sequence*. The
in-source comment at `:375-380` explains the dual accept: a ProteinMPNN design delivers one
row per design with the raw strings in `info["sequences"]`, whereas a FASTA reader delivers
sequence codes. `sequence_for_colabfold` prefers `info["sequences"]` when present
(`:81-88`) and otherwise decodes the codes. This is the only operator in this group whose
input port has no axes, so **a structure form cannot be wired into it**.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `mean_plddt` | `parse_scores` (`:126-142`) → `:508` | no | arithmetic mean of the per-residue pLDDT values in the scores JSON, on the 0–100 scale |
| `ptm` | same | no | predicted TM-score of the whole complex, 0–1; `NaN` when the JSON has no `ptm` |
| `max_pae` | same | no | largest predicted aligned error (Å); `NaN` when the JSON has no PAE |
| `n_residues` | same | no | `len(plddt)` (or the PAE dimension when pLDDT is absent) |
| `model_path` | `:512` | no | the retained `prediction.pdb` inside the job result directory |
| `scores_path` | `:513` | no | the retained `scores.json`, or `""` |
| `sequences` | `:514` | no | the exact string handed to `colabfold_batch`; a heteromer is `chainA:chainB` |
| `msa_mode` | `:515` | no | the effective MSA mode |
| `msa_host` | `:516` | no | the effective MSA server URL (`""` = ColabFold's default) |
| `msa_db1` / `msa_db2` | `:517-518` | no | the resolved local database prefixes, `""` when unused |
| `msa_a3m` | `:519` | no | the supplied alignment file, `""` when unused |
| `model_type` | `:533` | no | `alphafold2_ptm` by ColabFold default, `alphafold2_multimer_v3` for any heteromer (`partner_fasta`/`partner_fastas`) |
| `partner_fasta` | `:534` | no | the first partner FASTA, or `""` |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `sequence_dim` | string | `"sequence"` | axis name | no | axis carrying the sequence codes when `info["sequences"]` is absent | `colabfold_predict: expected exactly one sequence, got 3` |
| `position_dim` | string | `"position"` | axis name | no | position axis for the code decode | same |
| `colabfold_path` | string | `"colabfold_batch"` | PATH name or absolute path (a `.py` is run through `sys.executable`) | no | the runner binary (`:434-441`, `:282-285`) | `colabfold_predict: 'colabfold_batch' was not found on PATH; install ColabFold with 'pip install colabfold[alphafold]' and download the sequence databases (see docs/large_resources.md)` |
| `num_models` | integer | `1` | `1` – `5` | no | `--num-models` passed to the runner (`:291-292`) | schema validation |
| `num_recycles` | integer | `3` | `1` – `48` | no | `--num-recycle` (`:293-294`) | schema validation |
| `msa_mode` | string | `"mmseqs2_uniref_env"` | `mmseqs2_uniref_env`, `mmseqs2_uniref`, `single_sequence` | no | `--msa-mode` when no `msa_a3m` is given (`:296-297`) | `colabfold_predict: msa_mode must be one of mmseqs2_uniref_env, mmseqs2_uniref, single_sequence, got 'x'` |
| `msa_host` | string | `""` | http(s) URL | no | `--host-url` for the server MSA (`:301-303`) | `colabfold_predict: msa_host must be an http(s) URL such as 'https://api.colabfold.com', got 'api.colabfold.com'` |
| `device` | string | `"auto"` | `auto`, `cpu`, `cuda` | no | sets `CUDA_VISIBLE_DEVICES` (`:304-308`) and the `device` passed to the MSA search | `colabfold_predict: device must be 'auto', 'cpu' or 'cuda', got 'gpu'` |
| `timeout_seconds` | integer | `3600` | `60` – `86 400` | no | wall-clock cap for the runner **and** for the MSA search | `colabfold_predict: the predictor timed out after 3600 s` |
| `output` | string | `"structure"` | any context key | no | context key receiving the form | — |
| `msa_databases` | string | `""` | directory holding `uniref30_2302/` (and optionally `colabfold_envdb_202108/`) | no | resolves `msa_db1`/`msa_db2` (`:43-72`) | `colabfold_predict: msa_databases must hold uniref30_2302/uniref30_2302_db with its MMseqs2 index; '...' has no .dbtype or .index file` |
| `msa_db1` | string | `""` | explicit `uniref30_2302_db` prefix | no | local UniRef30 database, wins over `msa_databases` | same index check |
| `msa_db2` | string | `""` | explicit `colabfold_envdb_202108_db` prefix | no | local environmental database; adds `--db3` to the search | same |
| `sequence_index` | integer | `0` | `≥ 0` | no | row to pick from a multi-design form (`:75-105`) | `colabfold_predict: sequence_index 2 is outside the 1 sequences this design carries` |
| `mmseqs_path` | string | `""` | path to the `mmseqs` binary | no | passed as `--mmseqs` to `colabfold_search` (`:193-195`) | missing binary → `FileNotFoundError` from `subprocess` |
| `msa_threads` | integer | `8` | `≥ 1` | no | `--threads` for the MSA search | — |
| `msa_a3m` | string | `""` | path to an `.a3m` | no | skips MSA construction entirely and hands the a3m to the runner (`:265-269`) | `colabfold_predict: msa_a3m 'x.a3m' does not exist; point it at an a3m file produced by an MSA step such as alphafold2_msa_search` |
| `model_type` | string | `""` | any ColabFold model type | no | `--model-type`; empty means the runner default, except heteromers which get `alphafold2_multimer_v3` (`:431-432`) | — |
| `partner_fasta` | string | `""` | path to a FASTA with one sequence | no | first partner chain; builds `chainA:chainB` (`:412-415`, `:429-443`) | `colabfold_predict: partner_fasta 'x.fa' does not exist; point it at a FASTA file holding the partner chain sequence` |

### msa_mode

* `single_sequence` — no MSA at all; `msa_databases()` returns `("", "")` (`:56-57`) so no
  search runs. Fast, and the recorded use case is a de novo binder where no homology
  exists. Expect low pLDDT for anything larger than a small domain.
* `mmseqs2_uniref` — one local UniRef30 database, searched with `colabfold_search`.
* `mmseqs2_uniref_env` — UniRef30 plus the environmental database, passed as `--db3`.
* When **neither** `msa_databases` nor `msa_db1` is set, no local search happens and
  `colabfold_batch` falls back to its own default: the remote MMseqs2 server
  (`https://api.colabfold.com`, overridable with `msa_host`). This is the mode the archived
  ok jobs used, and it needs outbound HTTPS.

### msa_databases, msa_db1, msa_db2

A root directory is expanded to `<root>/uniref30_2302/uniref30_2302_db` and, only when the
environmental database is indexed, `<root>/colabfold_envdb_202108/colabfold_envdb_202108_db`
(`src/task/step/steps/colabfold_predict.py:62-66`). The UniRef30 prefix **must** carry
`.dbtype`/`.index` siblings (`:67-71`); the search additionally requires `_h`, `_seq` and
`_aln` parts (`:179-189`).

| `partner_fastas` | array of strings | `[]` | zero or more FASTA paths | no | additional partner chains, appended after `partner_fasta`; builds `chainA:chainB:chainC...` (`:416-422`, `:429-443`) | `colabfold_predict: chain 3 FASTA 'x.fa' does not exist; point partner_fasta / partner_fastas at one FASTA per partner chain` |

### msa_a3m versus partner_fasta

`msa_a3m` supplies one alignment for the first chain and suppresses `--msa-mode`
(`:296-297`); a heteromer needs one alignment **per chain**, so combining the two is
rejected (`:425-429`). Choose one: either a precomputed alignment for a monomer, or a
`partner_fasta`/`partner_fastas` with on-the-fly MSA.

### device

`resolve_device` maps `auto`/`gpu`/`cuda:0` to `cuda` when torch or JAX reports an
available device, else `cpu` (`library/seed/src/task/step/steps/_device_common.py`). A
`cuda` run without a visible GPU fails inside the runner (non-zero exit), not with a
dedicated guard. The recorded CUDA jobs took ≈150–200 s for a 76-residue chain.

## 4. Code logic (step by step)

1. **Sequence extraction** (`src/task/step/steps/colabfold_predict.py:402-409`):
   `sequence_index`, `info["sequences"]` preference, code decode, then the empty guard.
2. **Heteromer assembly** (`:411-444`): `partner_fasta` must exist and hold a sequence, must
   not be combined with `msa_a3m`, is upper-cased and appended as `sequence:partner`
   (`:430`), and switches the default model type to `alphafold2_multimer_v3`.
3. **Binary resolution** (`:434-441`): `shutil.which(binary)` or an existing file; a `.py`
   path is later launched through `sys.executable` (`:282-285`).
4. **Parameter normalisation** (`:442-466`): numbers, `msa_mode`, `msa_host` URL shape,
   `msa_databases`, `msa_a3m` existence, `resolve_device`, timeout, and finally the
   `_MSA_MODES` membership check.
5. **Working directory** (`:468`): `tempfile.mkdtemp(prefix="operon_colabfold_")`, removed
   in a `finally` (`:525-526`).
6. **`predict`** (`:240-344`): writes `query.fasta`; chooses the query (supplied a3m, or an
   MMseqs2 search result, or the plain FASTA); builds the command with `--num-models`,
   `--num-recycle`, `--msa-mode` (unless an a3m was supplied), `--model-type`,
   `--overwrite`, `--host-url`; sets `CUDA_VISIBLE_DEVICES`; runs with the timeout; maps
   `FileNotFoundError`/`TimeoutExpired`/non-zero exit to distinct errors (`:318-329`); picks
   the rank-001 PDB preferring `*_relaxed_rank_001_*` over `*_unrelaxed_rank_001_*`
   (`:116-123`, `:330-342`); returns the first `*scores_rank_001*.json` if present
   (`:343-344`).
7. **Result ingestion** (`:487-501`): the PDB is read back with
   `read_source(path, ["atom","field"], {"atom":"auto","field":"builtin"})`; the scores JSON
   and the PDB are copied to `output_directory(ctx, "colabfold")` as `scores.json` and
   `prediction.pdb`.
8. **Metrics** (`:502-506`, `:126-142`): all-`NaN` with `n_residues = 0` when no scores file
   was produced; otherwise mean pLDDT, pTM, max PAE and residue count.
9. **Publication** (`:507-539`): `info`, two retained artifacts (`structure`/`pdb`,
   `scores`/`json`), the context form and an export dict.

**Missing-value policy.** A missing scores file is not an error: the form is published with
`NaN` metrics and `n_residues = 0`, while the PDB is still valid. Always read
`info.n_residues` before trusting `mean_plddt`.

## 5. Mathematics

The operator itself performs no numeric modelling; every quantity is parsed from
ColabFold's `*scores_rank_001*.json`. The definitions that matter for interpretation:

### Mean pLDDT

```
mean_plddt = (1/L) · Σ_{i=1..L} pLDDT_i          pLDDT_i ∈ [0, 100]
```

(`parse_scores`, `src/task/step/steps/colabfold_predict.py:137-142`). AlphaFold's pLDDT is
a per-residue confidence in the *local* geometry, derived from the predicted distance-error
distribution; it is not calibrated per chain and it does **not** measure whether the chain
is placed correctly relative to a partner. The mean is unweighted, so a long disordered
terminus drags it down. Conventional bands: > 90 very high, 70–90 confident, 50–70 low,
< 50 very low.

### pTM and the interface variant

The TM-score of a model against itself under the optimal superposition is

```
TM = (1/L) · Σ_i 1 / (1 + (d_i / d0)²)
d0(L) = 1.24 · (L − 15)^(1/3) − 1.8      for L > 15, and 0.5 for L ≤ 15
```

with `d_i` the distance between model and reference residue `i` after superposition. In
AlphaFold the "reference" is the model itself, and the *predicted* TM-score `pTM` is the
model head's estimate of that quantity, `pTM ∈ [0,1]`; `ipTM` is the same estimate
restricted to inter-chain pairs. ColabFold writes both into the scores JSON; this operator
copies only `ptm` (`:139`). A recorded two-chain binder complex reported `pTM 0.44` and
`ipTM 0.43` — a plausible but unconfirmed interface.

### PAE

The predicted aligned error `PAE_ij` is the expected positional error (Å) of residue `j`
when the prediction is aligned on residue `i`. ColabFold stores the full `L × L` matrix;
this operator keeps only its maximum (`:141`), which is dominated by the least-confident
pair and therefore a coarse upper bound — the same matrix summarised row-wise by
`structure_pae_summary` is far more informative.

### Assumptions, guards, interpretation

* One sequence (or one two-chain complex) per call. `num_models > 1` produces several
  models inside the runner, but only **rank-001** is returned.
* Relaxation is whatever the runner did; the operator prefers relaxed models
  (`:116-123`), so bond lengths are already corrected.
* `mean_plddt` is on the 0–100 scale; do not compare it with a 0–1 probability.
* The model is a prediction: no ligand, no post-translational modification, no explicit
  solvent, and a single static conformer. Downstream `structure_openmm_md_stability` can
  relax it, but that does not validate the fold.

## 6. Boundaries and failure modes

| precondition | why it is required | enforced at |
| --- | --- | --- |
| isolated environment `colabfold` installed | `colabfold_batch` must exist | readiness: `isolated environment 'colabfold' is not installed` |
| `colabfold_batch` on PATH (or `colabfold_path`) | the runner is an external binary | `src/task/step/steps/colabfold_predict.py:434-441` |
| a non-empty sequence | nothing to fold | `:409` |
| `partner_fasta` readable and non-empty | heteromer sequence | `:414-422` |
| `partner_fastas` readable and non-empty | extra chains, in order | `:416-422` |
| `msa_a3m` absent when any partner chain is set | one alignment per chain | `:423-428` |
| local DB prefixes indexed when used | `colabfold_search` needs `.dbtype`/`.index` | `:67-71`, `:173-189` |
| outbound HTTPS when no local DB is configured | the runner falls back to the MSA server | `:301-303` (only when `msa_host` is set) |
| a CUDA device when `device: "cuda"` | the runner needs the GPU | no guard — runner exit code |

| verbatim error | condition |
| --- | --- |
| `colabfold_predict: the input sequence is empty` | empty sequence (`:409`) |
| `colabfold_predict: partner_fasta 'x.fa' does not exist; point it at a FASTA file holding the partner chain sequence` | bad partner path (`:416-419`) |
| `colabfold_predict: partner_fasta 'x.fa' holds no sequence` | empty FASTA (`:421-424`) |
| `colabfold_predict: a heteromer fold needs one alignment per chain; msa_a3m only covers the first chain, so leave it empty` | `msa_a3m` + `partner_fasta` (`:425-429`) |
| `colabfold_predict: 'colabfold_batch' was not found on PATH; install ColabFold with 'pip install colabfold[alphafold]' and download the sequence databases (see docs/large_resources.md)` | binary missing (`:434-441`) |
| `colabfold_predict: msa_mode must be one of mmseqs2_uniref_env, mmseqs2_uniref, single_sequence, got 'x'` | bad enum (`:463-466`) |
| `colabfold_predict: msa_host must be an http(s) URL such as 'https://api.colabfold.com', got 'api.colabfold.com'` | scheme-less host (`:36-39`) |
| `colabfold_predict: msa_a3m 'x.a3m' does not exist; point it at an a3m file produced by an MSA step such as alphafold2_msa_search` | bad a3m path (`:452-460`) |
| `colabfold_predict: msa_databases must hold uniref30_2302/uniref30_2302_db with its MMseqs2 index; '...' has no .dbtype or .index file` | unindexed DB root (`:67-71`) |
| `colabfold_predict: the predictor timed out after 3600 s` | `timeout_seconds` exceeded (`:323-324`) |
| `colabfold_predict: the predictor failed with exit code 1: ...` | runner failure, last 1500 chars of output (`:325-329`) |
| `colabfold_predict: the predictor produced no rank-001 structure under ...; no log.txt was written` | no rank-001 file (`:330-342`) |
| `colabfold_predict: the MMseqs2 search timed out after 3600 s` | MSA search timeout (`:208-209`) |
| `colabfold_predict: colabfold_search failed with exit code 1: ...` | search failure (`:210-215`) |
| `colabfold_predict: sequence_index 2 is outside the 1 sequences this design carries` | bad index (`:93-96`) |
| `isolated environment 'colabfold' is not installed` | environment not prepared |

**SILENT** — wrong but non-failing:

* **SILENT** a missing scores JSON yields `mean_plddt = NaN` and `n_residues = 0` with a
  valid PDB (`:502-506`). A pipeline that plots pLDDT will plot nothing without an error.
* **SILENT** only rank-001 is returned. With `num_models: 5` the other four models are
  discarded, so `num_models` changes nothing in the output except runtime.
* **SILENT** `msa_mode: mmseqs2_uniref_env` with no local database silently becomes a
  **server** MSA run: the operator passes `--msa-mode` but no `--db1`, and the runner's own
  default is the remote server. The result then depends on network access and on the
  server's current database release.
* **SILENT** `max_pae` is a maximum over the whole matrix; a single bad pair can hide a
  well-determined core.
* **SILENT** `mean_plddt` is on 0–100 while `ptm` is 0–1.
* **UPSTREAM (environment)**: the local ColabFold database set is incomplete on the
  recorded host — readiness reports `资源未齐备（12/13）` ("resources not ready, 12 of 13 present") and `colabfold_envdb_202108` is
  absent — so `msa_databases`-based local modes cannot run there; the recorded jobs all
  used either `single_sequence` or the server MSA.

## 7. Complexity and resources

Let *L* be the total sequence length (sum of both chains for a heteromer), *M* =
`num_models`, *R* = `num_recycles`, *N_db* the size of the MMseqs2 database.

* Cost is dominated by the runner: roughly `O(M · R · L²)` attention work on the chosen
  device, plus a constant per-model Evoformer stack; `L ≲ 1000` is the practical envelope
  for a single GPU job.
* MSA search adds `O(L · log N_db)` MMseqs2 work plus network time; the local search is
  CPU-bound and parallelised by `msa_threads`.
* Memory: the operator holds one PDB plus the scores JSON; the form is `O(atoms)`.
* Wall time on record: a 76-residue chain on CUDA ≈150–200 s including MSA; a 517-residue
  two-chain complex (`58 + 459`) completed within the default 3600 s timeout.
* The operator buffers `stdout`/`stderr` of the runner (`capture_output=True`,
  `:311-318`) and keeps only the last 1500 characters on failure.

Port count: 1 input (limit 20).

## 8. Environment, dependencies, resources

* **Environment**: `colabfold`, Python 3.11, from `library/seed/operon/environments.json`:
  `colabfold[alphafold]==1.5.5`, `pydantic==2.14.3`, `jsonschema==4.26.0`, `pandas==1.5.3`,
  `numpy==1.26.4`, `psutil>=5.9`, `jax==0.4.23`, `chex==0.1.86`; conda packages `mmseqs2`,
  `cuda-cudart=12.2`, `cuda-cupti=12.2`, `cudnn=8.9`, `libcusolver=11.5.2`,
  `libcusparse=12.1.2`; `torch_cpu: true`. The file also notes that colabfold 1.5.5 needs
  `pandas<2` and `dm-haiku 0.0.10`, that `colabfold_batch` lives in the environment's bin
  directory, and that the MMseqs2/UniRef databases stay external.
* **Preparation**: `operon_workflow_prepare_environment`, or
  `operon_environments_prepare(names=["colabfold"])`; readiness otherwise blocks with
  `isolated environment 'colabfold' is not installed`.
* **External binaries**: `colabfold_batch` (required), `colabfold_search` and `mmseqs`
  (only for a local MSA). `docs/large_resources.md` names the root variable
  `OPERON_COLABFOLD_PATH` and the install line `pip install "colabfold[alphafold]"`.
* **External data**: `uniref30_2302` and `colabfold_envdb_202108` MMseqs2 databases for
  local MSA. On the recorded host the environmental database is missing, so only
  `single_sequence` and server-MSA modes are usable.
* **Network**: `https://api.colabfold.com` (default) or the `msa_host` override, over HTTPS.
  Air-gapped hosts must bring a local database or a precomputed `msa_a3m`.
* **GPU**: strongly recommended; `device: "cuda"` requires a visible device, and the runner
  is what fails when there is none.
* **Artifacts**: `prediction.pdb` and `scores.json` in the job's `colabfold` output
  directory, registered as the `structure` and `scores` result files (`:528-530`).

## 9. Recommended usage (verified recipes)

Monomer with server MSA (the mode that works without local databases):

```json
{
  "schema_version": 2,
  "name": "fold one designed binder",
  "base_dir": "examples/quickstart",
  "nodes": [
    {"id": "seq", "kind": "source", "title": "binder",
     "source": {"reader": "FastaReader", "path": "data/binder.fa",
                "dims": ["sequence", "position"], "labels": {}}},
    {"id": "fold", "kind": "operator", "operator": "colabfold_predict",
     "title": "ColabFold",
     "params": {"num_models": 1, "num_recycles": 3,
                "msa_mode": "mmseqs2_uniref_env",
                "msa_host": "https://api.colabfold.com",
                "device": "cuda", "timeout_seconds": 3600,
                "output": "structure"}}
  ],
  "edges": [
    {"id": "s-fold", "source": "seq", "target": "fold",
     "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

Heteromer: keep the first chain on the input port and point `partner_fasta` at an absolute
path on the execution host, with `msa_mode: mmseqs2_uniref_env` (server) and
`num_models: 1`.

| do | don't |
| --- | --- |
| use `single_sequence` for a de novo binder with no homology | expect high pLDDT from `single_sequence` on a 400-residue target |
| keep `partner_fasta` absolute, on the execution host | pass a workspace-relative path |
| read `info.n_residues` before trusting `mean_plddt` | treat `NaN` as 0 |
| prefer `structure_pae_summary` for interface confidence | judge an interface by `max_pae` alone |
| leave `msa_host` empty to use the ColabFold default, or set it explicitly | write `api.colabfold.com` without the scheme |
| combine `msa_a3m` with a monomer only | combine `msa_a3m` with `partner_fasta` |

**Proving jobs**: `exec-f51eef9c4c684da9b9f350b28e3938f3` (T01: 58-aa binder against the
459-aa IL7Rα, `alphafold2_multimer_v3`, server MSA — mean pLDDT 52.50 over 517 residues,
pTM 0.44, ipTM 0.43), `exec-aeb2bb198a884d7bbc0bf0d87d3edebb` and
`exec-62f1c9e5f00746bcb0060b838eb978cc` (T02: four design–GLP-1R complexes),
`exec-90eb303d1eef4bebb361fc1d27799b2e` and `exec-27980eb31c28448f809b024a9a86971b` (T01
old route / T03 monomer with `single_sequence`). Preceding reader: `FastaReader` or
`proteinmpnn`; following steps: `structure_pae_summary`, `structure_rmsd`,
`minibinder_interface`.

## 10. Pitfalls

1. **Cannot wire a structure in.** Symptom: the canvas refuses the edge or the step reports
   a missing sequence. Root cause: the input contract declares no axes
   (`src/task/step/steps/colabfold_predict.py:381`) and the step expects sequence codes or
   `info["sequences"]`. Fix: feed a FASTA/design form, not a PDB.
2. **Local MSA vanishes into a network call.** Symptom: an unexplained delay, then either a
   model or a timeout. Root cause: no `msa_databases`/`msa_db1` means no local search and
   the runner's default remote server is used. Fix: provide a local DB root, or set
   `msa_host` deliberately.
3. **`colabfold_envdb_202108` missing.** Symptom: readiness reports
   `资源未齐备（12/13）`, or the index check fails on the envdb part. Root cause: the
   environmental database was never downloaded. Fix: download it, or use
   `msa_mode: mmseqs2_uniref`.
4. **CUDA requested without a GPU.** Symptom: the runner exits non-zero and the error
   carries its tail. Root cause: `device: "cuda"` (`:304-308`) with no visible device. Fix:
   `device: "auto"`, or run on a GPU node.
5. **Heteromer rejected.** Symptom:
   `a heteromer fold needs one alignment per chain; msa_a3m only covers the first chain`.
   Root cause: both `partner_fasta` and `msa_a3m` set. Fix: clear `msa_a3m`.
6. **Confidence numbers look like zeros.** Symptom: `mean_plddt: NaN`. Root cause: the
   runner wrote no `*scores_rank_001*.json` (`:502-506`). Fix: inspect `model_path` and the
   runner log; `n_residues == 0` is the tell.
7. **`num_models` does not give more structures.** Only rank-001 is returned
   (`:116-123`). Fix: run separate jobs, or read the runner output yourself.
8. **Timeout on a large complex.** The 3600 s default covers both MSA and the network.
   Symptom: `the predictor timed out after 3600 s`. Fix: raise `timeout_seconds` (max
   86 400) and keep `num_recycles` low.
9. **Path resolution is on the execution host.** `partner_fasta` and `msa_a3m` are checked
   with `Path(...).is_file()` in the step process (`:414-419`, `:454-460`), so a
   workspace-relative value can fail on a remote worker.

## 11. Pre-submit checklist

- [ ] `operon_environments` shows `colabfold` as `ready`.
- [ ] `colabfold_batch` resolves inside that environment (`colabfold_path` or PATH).
- [ ] `msa_mode` matches what the host can actually do (`single_sequence` always works).
- [ ] `partner_fasta`/`msa_a3m` are absolute paths on the execution host, and never both.
- [ ] `device` matches the node (`auto` is safe).
- [ ] `operon_context` shows one edge into `in-0`.
- [ ] After the run: `info.n_residues` equals the chain length (sum for a heteromer) and
      `mean_plddt` is on 0–100.
- [ ] Sanity number: a 76-residue chain on CUDA ≈150–200 s; a 517-residue two-chain complex
      completed inside 3600 s.
- [ ] Expected output shape: `n_atoms × n_fields` structure form plus two artifacts
      (`prediction.pdb`, `scores.json`).

## 12. Evidence

| item | value |
| --- | --- |
| tasks | `T01-IL7Ra`, `T02-GLP1R-ACTIVATE-VHH`, `T03-AlphaFold2-pLDDT-confidence` |
| ok jobs | `exec-27980eb31c28448f809b024a9a86971b`, `exec-f51eef9c4c684da9b9f350b28e3938f3`, `exec-aeb2bb198a884d7bbc0bf0d87d3edebb`, `exec-62f1c9e5f00746bcb0060b838eb978cc`, `exec-90eb303d1eef4bebb361fc1d27799b2e` |
| recorded metrics | binder:IL7Rα complex, 517 residues, mean pLDDT 52.50, pTM 0.44, ipTM 0.43 |
| artifacts | `prediction.pdb` (`structure`), `scores.json` (`scores`) in the `colabfold` output directory |
| exported evidence | `export()` returns `result_files`, `mean_plddt`, `ptm`, `max_pae`, `n_residues` (`src/task/step/steps/colabfold_predict.py:533-539`) |
| coverage | `docs/ops-sop/_generated/verified_usage.json`, key `colabfold_predict` |

### Artifact checksums

| artifact | bytes | md5 | what it proves |
| --- | --- | --- | --- |
| `T01-IL7Ra/results/native/colabfold/bc6fac7d227d4b2a9fae002bb4e047db/prediction.pdb` | 38637 | `cbd6cbceb5dd8bf3f496cfa8937e8cba` | rank-001 model, `result_file("structure", "pdb")` |
| `T01-IL7Ra/results/native/colabfold/bc6fac7d227d4b2a9fae002bb4e047db/scores.json` | 21343 | `d7a4eb7a39400b494ced895735be6036` | ColabFold scores payload, `result_file("scores", "json")` |
