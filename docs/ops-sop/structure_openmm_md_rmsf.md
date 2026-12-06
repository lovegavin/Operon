---
id: structure_openmm_md_rmsf
kind: operator
title: Short OpenMM MD and per-residue flexibility (RMSF)
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.structure_openmm_md_rmsf:StructureOpenmmMdRmsfStep
category: Structure
env: openmm81
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-1ed37aaa640f4397aa54a077dbce1f25]
verified_tasks: [T03-AlphaFold2-pLDDT-confidence]
updated: 2026-11-29
---

# structure_openmm_md_rmsf — per-residue C-alpha fluctuation from a short MD

## 0. Contract in one paragraph

`structure_openmm_md_rmsf` repairs a structure with PDBFixer, parameterises it with AMBER
plus the GB-Neck2 implicit solvent, minimises, and runs a short Langevin trajectory. It
then superposes every sampled frame onto the first frame (Kabsch, rotation only) and
reports, for each residue, the root mean square fluctuation of the C-alpha position over
time, together with a radius of gyration. The output is a 2-D `[residue, statistic]` table
with the columns `rmsf_nm` and `mean_rg_nm`. **All lengths are in nanometres**, and
`mean_rg_nm` is the *same* scalar repeated on every row — it is a run-level summary, not a
per-residue quantity.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `structure_openmm_md_rmsf` |
| kind | operator (Step, SDK protocol v3) |
| entry point | `src.task.step.steps.structure_openmm_md_rmsf:StructureOpenmmMdRmsfStep` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| category | `Structure` |
| environment | `openmm81` (isolated; must be prepared before first use) |
| canonical source | `src/task/step/steps/structure_openmm_md_rmsf.py` (302 lines) |
| descriptor | `docs/ops-sop/_generated/descriptors/structure_openmm_md_rmsf.json` |
| inputs arity | `1` |
| declared dependencies | `openmm==8.1.1`, `numpy==1.26.4` |

The descriptor `title` is a Chinese string (`src/task/step/steps/structure_openmm_md_rmsf.py:212`);
this SOP uses an English title because repository documentation is English-only.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[atom_dim, field_dim]`, default `["atom", "field"]` | open: reader-supplied | 2-D numeric structure form with `x`, `y`, `z`, `atom_name`, `resname`, `chain`, `residue_number`, `element` | yes | empty-form guard: `structure_openmm_md_rmsf: the structure form is empty` (`src/task/step/steps/structure_openmm_md_rmsf.py:245-246`) |
| `out` | `[residue_dim, "statistic"]`, default `["residue", "statistic"]` | axis 0: `A:ALA:12`-style residue keys; axis 1: `rmsf_nm`, `mean_rg_nm` | 2-D numeric `float32`, one row per C-alpha-bearing residue | produced | — |

Residue keys are built as `f"{chain.id}:{residue.name}:{residue.id}"`, i.e.
`A:ALA:12` with **no insertion code** (`src/task/step/steps/structure_openmm_md_rmsf.py:183`).
Because only C-alpha atoms are sampled (`:147-153`), one row exists per residue that
survives PDBFixer, and the row order is the topology order.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | `:277` | no | `NaN` |
| `mean_rmsf_nm` | `:279` | no | arithmetic mean of the per-residue RMSF values |
| `max_rmsf_nm` | `:280` | no | largest per-residue RMSF |
| `n_residues` | `:281` | no | number of residues (rows) |
| `n_frames` | `:282` | no | number of sampled frames, `ceil(steps / report_interval)` |
| `temperature_k` | `:283` | no | the requested temperature |
| `steps` | `:284` | no | the requested number of integration steps |
| `timestep_fs` | `:285` | no | the requested timestep |
| `trajectory` | `:286` | no | absolute path of a `.npy` file holding the C-alpha coordinates (on the execution host, **not** a retained artifact) |
| `prepared_pdb` | `:287` | no | absolute path of the PDBFixer-prepared PDB in the step's temporary directory |
| `ca_indices` | `:288` | no | atom indices of the sampled C-alpha atoms |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `atom_dim` | string | `"atom"` | axis name | no | atom axis of the input form | wrong rank → PDB writer failure, no dedicated guard |
| `field_dim` | string | `"field"` | axis name | no | column lookup for the intermediate PDB — **hard-coded as `"field"`** in `write_pdb` (`:23-27`), so renaming the axis breaks the writer | `KeyError`/`StepError` from `decode_column`, not a named check |
| `chains` | string | `""` | comma- or semicolon-separated chain ids | no | keeps only the listed chains; the filter runs twice (pre-check `:248-252`, `Modeller.delete` `:138-146`) | `structure_openmm_md_rmsf: chain(s) B are not in the structure` |
| `temperature` | number | `300.0` | `200` – `400` K | no | thermostat set point and initial velocities (`:85`) | schema validation |
| `timestep_fs` | number | `2.0` | `0.5` – `4` fs | no | integrator timestep, passed as `value * unit.femtoseconds` (`:78`) | schema validation |
| `steps` | integer | `5000` | `100` – `100 000` | no | total integration steps (the loop stops at or beyond `steps`) | schema validation |
| `report_interval` | integer | `50` | `10` – `5 000` | no | steps per chunk; one frame is recorded after each chunk (`:165-171`) | schema validation |
| `platform` | string | `"auto"` | `auto`, `CUDA`, `OpenCL`, `CPU`, `Reference` | no | OpenMM platform, `precision="double"` (`:79-81`) | `OpenMM platform 'CUDA' is not available; found ['CPU', 'Reference']` (RuntimeError) |
| `threads` | integer | `0` | `0` – `256` | no | CPU threads; falls back to `OPERON_CPU_LIMIT`/`OPERON_THREADS`/`OMP_NUM_THREADS` | — |
| `residue_dim` | string | `"residue"` | axis name | no | name of axis 0 of the output | — |
| `output` | string | `"flexibility"` | any context key | no | context key receiving the table | — |

### steps and report_interval

The loop is `while step < steps: chunk = min(report_interval, steps - step)`, so the run
always ends exactly at `steps` and records `ceil(steps / report_interval)` frames
(`src/task/step/steps/structure_openmm_md_rmsf.py:165-171`). With the defaults
`5000 / 50` that is **100 frames** — unlike `structure_openmm_md_stability` there is no
row for time zero, because the first frame is recorded *after* the first chunk of steps.

### chains

The chain list is normalised by replacing `;` with `,` and stripping blanks (`:137`), and
it is applied with `Modeller.delete` on the repaired topology. The pre-check compares the
requested names against the `chain` column of the *input* form (`:248-252`); a chain that
exists in the input but whose residues are dropped by PDBFixer's heterogen removal will
pass the check and then contribute nothing.

### platform and threads

`select_platform` resolves `auto` to CUDA → OpenCL → HIP → CPU → Reference
(`library/seed/src/task/step/steps/_openmm_platforms.py:39-68`); the recorded job ran on
CPU. A requested platform that the build does not expose raises a `RuntimeError`, not a
`StepError`.

### Not exposed

`prepare()` defaults to `ph=7.0` and the operator never passes a `ph`
(`src/task/step/steps/structure_openmm_md_rmsf.py:48-64`), so protonation is fixed. The
Langevin friction is hard-coded to `1.0 / ps` (`:78`), and the energy-minimisation budget
is fixed at `tolerance=1.0, maxIterations=500` (`:84`). There is no `seed`: velocities are
drawn from `setVelocitiesToTemperature(T)` (`:85`), so repeated runs are **not**
bit-reproducible.

## 4. Code logic (step by step)

1. **Empty-form guard** (`src/task/step/steps/structure_openmm_md_rmsf.py:245-246`).
2. **Chain pre-check** (`:247-252`): every requested chain must appear in the input
   `chain` column.
3. **PDB write** (`:253-255`): `write_pdb` builds fixed-column ATOM records from
   `atom_name`, `resname`, `chain`, `residue_number`, `element` and the first three data
   columns, inserting `TER` at each chain change (`:20-45`). The function hard-codes the
   field axis name `"field"` (`:23-27`).
4. **PDBFixer repair** (`:48-64`): `removeHeterogens(False)` → `findMissingResidues` →
   `findNonstandardResidues` → `replaceNonstandardResidues` → `removeHeterogens(True)` →
   `findMissingAtoms` → `addMissingAtoms` → `addMissingHydrogens(7.0)`.
5. **Chain selection** (`:137-146`): chains not requested are deleted with `Modeller`.
6. **C-alpha selection** (`:147-153`): atom indices whose name is exactly `CA`; fewer than
   three aborts (`:154-155`).
7. **Prepared PDB and simulation** (`:156-161`): the repaired system is written to
   `prepared.pdb`, then `build_simulation` creates the force field, the `NoCutoff`/`HBonds`
   system, the Langevin integrator (friction `1.0/ps`), the platform and the `Simulation`,
   sets positions, minimises and sets velocities (`:67-86`).
8. **Trajectory loop** (`:165-171`): `simulation.step(chunk)`, then read positions in
   **nanometre**, keep only the selected C-alpha rows, append. Only C-alpha coordinates
   are retained, so memory is `O(frames × residues × 3)`.
9. **RMSF** (`:173`, `:89-106`): Kabsch-align each frame to frame 0, take the temporal
   mean position of each atom, and compute the root mean square deviation about that mean.
10. **Radius of gyration** (`:174`, `:109-111`) of the **C-alpha-only** coordinate cloud,
    per frame.
11. **Trajectory file** (`:175-176`): the coordinate array is saved as `frames.npy` inside
    the step's temporary directory, which is **not** removed; `info.trajectory` points at
    it but it is not a retained artifact.
12. **Publication** (`:267-290`): rows `[rmsf_nm, mean_rg_nm]` are built per residue; note
    that the same scalar `mean_rg_nm` is written into every row (`:267`), and axis 1 is
    labelled `{"rmsf_nm": 0, "mean_rg_nm": 1}` (`:275`).

## 5. Mathematics

### Alignment

Each frame *t* is centred on its own centroid and rotated onto the centred first frame:

```
X_t ← X_t − mean(X_t)                      (row-wise centroid removal)
C   = X_t^T · X_0                          (3×3 covariance)
U S V^T = SVD(C)
R_t = U · V^T , and if det(R_t) < 0 then flip the last column of U and recompute
Y_t = (X_t − mean(X_t)) · R_t
```

(`src/task/step/steps/structure_openmm_md_rmsf.py:92-104`). Only the rotation is applied:
the translation is the centroid removal, which is exact because both clouds are centred.
The determinant fix prevents a reflection. There is no per-residue or per-domain
superposition — one global frame for the whole selected structure, so inter-domain motion
appears as high RMSF in both domains.

### Fluctuation

```
RMSF_i = sqrt( (1/T) · Σ_t ‖ Y_t,i − mean_t(Y_·,i) ‖² )
```

(`:105-106`) with `i` a C-alpha atom and `T` the number of frames; the deviation is a
3-vector norm, squared and averaged over frames, then square-rooted. Because each `i` is a
C-alpha, `RMSF_i` is reported per residue. Units: **nm**, because positions were read with
`value_in_unit(unit.nanometer)` (`:170`). To compare with a B-factor table in Å² use

```
B_i ≈ (8π²/3) · ⟨u_i²⟩ = (8π²/3) · RMSF_i²  · 100        (Å² if RMSF is in Å)
```

The `8π²/3` factor (rather than `8π²`) comes from isotropically averaging a 3-D
displacement; the operator does not apply it, so any correlation with B-factors must be
computed after this conversion.

### Radius of gyration (C-alpha)

```
Rg(t) = sqrt( (1/M) · Σ_{i=1..M} ‖ x_i(t) − mean_j x_j(t) ‖² )
```

(`:109-111`) over the `M` selected C-alpha atoms of frame *t*, unweighted. This is a
*C-alpha* Rg: it is systematically smaller than an all-atom or heavy-atom Rg and must not
be compared with `structure_openmm_md_stability`'s all-particle
`radius_of_gyration_angstrom`. `mean_rg_nm` is the time average over frames.

### Assumptions, guards, interpretation

* Implicit solvent (GB-Neck2), `NoCutoff`, `HBonds` constraints, 2 fs default timestep.
* The first frame is the alignment reference and is recorded after `report_interval`
  steps, so the earliest part of the trajectory (including the relaxation out of the
  minimised state) is inside the average.
* RMSF measures *flexibility of the sampled ensemble*, not disorder: a 100-frame, 5000-step
  run at 300 K samples picoseconds, so loops and termini dominate and rigid cores sit near
  0.05–0.15 nm.
* Validation observations for this operator: per-residue RMSF correlates with
  crystallographic B-factors at ρ ≈ 0.50 for 1UBQ, and with AlphaFold pLDDT at ρ ≈ −0.71
  (higher confidence → lower fluctuation). These are measured correlations
  (not derivable from the source) and they are moderate, not one-to-one: RMSF is a
  dynamical quantity and B-factor/pLDDT are static.
* Without a seed the run is not reproducible; frame-to-frame differences of a few
  hundredths of a nm are within sampling noise.

## 6. Boundaries and failure modes

| precondition | why it is required | enforced at |
| --- | --- | --- |
| isolated environment `openmm81` installed | the step imports OpenMM/PDBFixer | readiness: `isolated environment 'openmm81' is not installed` |
| non-empty structure form | nothing to simulate | `src/task/step/steps/structure_openmm_md_rmsf.py:245-246` |
| `atom_name`, `resname`, `chain`, `residue_number`, `element` columns | fixed-column PDB writer | `:23-27` via `decode_column` |
| requested `chains` present in the input | early typo detection | `:248-252` |
| ≥ 3 C-alpha atoms remain | Kabsch needs three non-collinear points | `:154-155` |
| the platform exists | OpenMM availability | `:79-81` |
| the trajectory stays finite | `SVD` of a NaN cloud silently yields NaN | **no guard** — see SILENT |

| verbatim error | condition |
| --- | --- |
| `structure_openmm_md_rmsf: the structure form is empty` | empty input (`:246`) |
| `structure_openmm_md_rmsf: chain(s) B are not in the structure` | chain not in the input (`:251`) |
| `structure_openmm_md_rmsf: fewer than three C-alpha atoms remain after chain selection` | `chains` too narrow, or a structure without CA (`:155`) |
| `structure_openmm_md_rmsf: openmm is required; install it with 'python -m pip install openmm'` | OpenMM/PDBFixer missing (`:52-54`, `:128-131`) |
| `OpenMM platform 'CUDA' is not available; found ['CPU', 'Reference']` | explicit platform absent (`RuntimeError`) |
| `isolated environment 'openmm81' is not installed` | environment not prepared |

**SILENT** — wrong but non-failing:

* **SILENT** `mean_rg_nm` is a single run-level scalar copied into every residue row
  (`:267`). Treating it as a per-residue value, averaging it, or plotting it against the
  residue index produces a flat line that looks like data.
* **SILENT** an exploded trajectory (NaN positions) is not detected in this operator — the
  Kabsch/SVD path propagates `NaN` into every RMSF, and the table is still published.
  `structure_openmm_md_stability` has such a guard; this operator does not.
* **SILENT** the Rg is C-alpha-only and in nm, so it is not comparable with heavy-atom or
  all-atom values in Å.
* **SILENT** `field_dim` is honoured everywhere except `write_pdb`, which hard-codes
  `"field"` (`:23-27`); renaming the axis works for the pre-check and then fails (or
  mis-reads) in the writer.
* **SILENT** no `seed`, so two runs with identical parameters differ.
* **SILENT** `info.trajectory` and `info.prepared_pdb` point into a temporary directory that
  is never deleted; the paths work for the life of the host's temp storage but are not
  retained artifacts and will not appear in the job artifact index.

## 7. Complexity and resources

Let *N* be the number of particles after hydrogens (repair adds them), *M* the number of
selected C-alpha atoms, *S* = `steps`, *I* = `report_interval`, *T* = `ceil(S/I)` frames.

* Force evaluation: `O(N²)` per step (implicit solvent, `NoCutoff` — all pairs) and `S`
  steps executed in `T` calls of `simulation.step(chunk)` (`:165-168`), so the Python
  overhead is `O(T)`, not `O(S)`.
* Recorded coordinates: `O(T · M)` doubles, both in the in-memory list and in
  `frames.npy` (`:171-176`). Only C-alpha rows are copied.
* RMSF: `T` SVDs of a 3×3 matrix plus `O(T·M)` arithmetic (`:92-106`); Rg `O(T·M)`.
* Output: `M × 2` `float32`.
* Practical limit: the same as `structure_openmm_md_stability` — cost scales with
  `S · N²`; a 5 000-step run on a small single-chain model is the recorded working point,
  and `report_interval` trades temporal resolution against memory, not against compute.

Port count: 1 input (limit 20).

## 8. Environment, dependencies, resources

* **Environment**: `openmm81`, Python 3.11, `openmm==8.1.1`, `numpy==1.26.4`,
  `setuptools>=68,<81`, `wheel`, `pydantic>=2.7`, `psutil>=5.9`
  (`library/seed/operon/environments.json`). PDBFixer 1.9 is bundled inside the operator
  library and imported as `._pdbfixer` (`src/task/step/steps/structure_openmm_md_rmsf.py:51-54`).
* **Preparation**: `operon_workflow_prepare_environment` on the route, or
  `operon_environments_prepare(names=["openmm81"])`; until then readiness reports
  `isolated environment 'openmm81' is not installed`.
* **Python packages**: `openmm`, bundled `pdbfixer`, `numpy`.
* **External binaries**: none.
* **GPU**: optional; `auto` picks a GPU platform if the build exposes one.
* **Resources**: writes `prepared.pdb` and `frames.npy` into a temporary directory it does
  not clean up; both are referenced from `info`.
* **Degradation**: without the environment nothing runs; a platform mismatch raises a
  generic `RuntimeError`.

## 9. Recommended usage (verified recipes)

```json
{
  "schema_version": 2,
  "name": "5 ps MD flexibility profile",
  "base_dir": "examples/quickstart",
  "nodes": [
    {"id": "model", "kind": "source", "title": "model",
     "source": {"reader": "PdbReader", "path": "data/model.pdb",
                "dims": ["atom", "field"], "labels": {"atom": "auto", "field": "builtin"}}},
    {"id": "flex", "kind": "operator", "operator": "structure_openmm_md_rmsf",
     "title": "RMSF",
     "params": {"atom_dim": "atom", "field_dim": "field", "chains": "",
                "temperature": 300.0, "timestep_fs": 2.0,
                "steps": 5000, "report_interval": 50,
                "platform": "auto", "threads": 4,
                "residue_dim": "residue", "output": "flexibility"}}
  ],
  "edges": [
    {"id": "m-flex", "source": "model", "target": "flex",
     "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

| do | don't |
| --- | --- |
| prepare `openmm81` first | submit and read the readiness error |
| read `rmsf_nm` as nm and convert before comparing with B-factors | compare nm against Å directly |
| take `mean_rg_nm` from `info` (or row 0) once | average the `mean_rg_nm` column |
| keep `timestep_fs` at 2 with `HBonds` | push to 4 fs |
| expect run-to-run variation (no seed) | treat two runs as identical |
| treat `info.trajectory` as ephemeral | cite it as a retained artifact |

**Proving job**: `exec-1ed37aaa640f4397aa54a077dbce1f25` (T03, status `ok`). The same job id
appears in the stability archive, so both operators were run on the same model. Preceding
reader: a PDB/mmCIF reader or `colabfold_predict`; following step: a per-residue join
against pLDDT or B-factors.

## 10. Pitfalls

1. **`mean_rg_nm` looks like a per-residue curve.** Symptom: column 2 is constant. Root
   cause: `values = [[value, result["mean_rg_nm"]] for value in result["rmsf"]]`
   (`src/task/step/steps/structure_openmm_md_rmsf.py:267`). Fix: read `info.mean_rg_nm`.
2. **Units mismatch.** Symptom: RMSF values near 0.1 when 1.0 was expected, or a
   comparison with Å² B-factors that is off by 100×. Root cause: nm positions (`:170`) and
   nm Rg (`:109-111`). Fix: multiply by 10 for Å.
3. **Chain filter rejected.** Symptom:
   `structure_openmm_md_rmsf: chain(s) B are not in the structure`. Root cause: the
   pre-check reads the input `chain` column (`:248-252`), so `chains` must use the same
   chain ids as the reader produced. Fix: inspect the port labels first.
4. **Too few C-alpha atoms.** Symptom:
   `fewer than three C-alpha atoms remain after chain selection`. Root cause: `chains`
   selects a chain with no CA, or a nucleic-acid-only selection. Fix: widen `chains`.
5. **Nothing happens for a long time.** The step prints nothing during the trajectory and
   the loop is chunked only for sampling, not for progress reporting (`:165-171`); a
   `report_interval` larger than `steps` produces a single frame after the whole run.
   Fix: keep `report_interval` small enough to get a usable frame count
   (`T = ceil(steps/report_interval)`).
6. **Renamed field axis breaks the writer.** `write_pdb` hard-codes `"field"` (`:23-27`).
   Fix: keep `field_dim: "field"`.
7. **Not reproducible.** No seed (`:85`). Fix: accept noise, or average several runs.
8. **UPSTREAM: temporary paths in `info`.** `trajectory`/`prepared_pdb` point into a temp
   directory that is not cleaned (`:175-176`, `:156-160`); do not treat them as artifacts.

## 11. Pre-submit checklist

- [ ] `operon_environments` shows `openmm81` as `ready`.
- [ ] `operon_context` shows one edge into `in-0`.
- [ ] `chains` matches the reader's chain ids (or is empty).
- [ ] Frame count `ceil(steps/report_interval)` is what you want (5 000/50 → 100).
- [ ] After the run: `info.n_residues` equals the table row count, `mean_rmsf_nm` lies
      between the row min and max, and `max_rmsf_nm` > `mean_rmsf_nm`.
- [ ] Sanity number: a folded single-domain protein at 300 K gives `mean_rmsf_nm` around
      0.1–0.3 nm; ≥ 1 nm suggests a broken or exploded trajectory.
- [ ] Expected output shape: `n_residues × 2` `float32`, columns `rmsf_nm`, `mean_rg_nm`.

## 12. Evidence

| item | value |
| --- | --- |
| tasks | `T03-AlphaFold2-pLDDT-confidence` |
| ok job | `exec-1ed37aaa640f4397aa54a077dbce1f25` |
| exported evidence | `export()` returns `rows` (`residue`, `rmsf_nm`), `mean_rmsf_nm`, `mean_rg_nm`, `trajectory` (`src/task/step/steps/structure_openmm_md_rmsf.py:291-299`, `:301-302`) |
| correlations | ρ(RMSF, B-factor) ≈ 0.50 for 1UBQ; ρ(RMSF, pLDDT) ≈ −0.71 — measured in the validation sweep, not derivable from source |
| coverage | `docs/ops-sop/_generated/verified_usage.json`, key `structure_openmm_md_rmsf` |

### Artifact checksums

| artifact | bytes | md5 | what it proves |
| --- | --- | --- | --- |
| `T03-AlphaFold2-pLDDT-confidence/results/req-8feef1e54bc6609e34894bbb/results/artifacts/exports/64dc8840e6b744cda19665550e3f8ba1/t03_md_flexibility.csv` | 3759 | `8fa6f1f96a1d5448d4491818bc763603` | per-residue flexibility export, header `residue,rmsf_nm,mean_rg_nm` |
