---
id: structure_openmm_md_stability
kind: operator
title: Short OpenMM Langevin MD and drift statistics
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.structure_openmm_md_stability:StructureOpenmmMdStabilityStep
category: Structure
env: openmm81
verified_verdict: careful
sop_version: 1
verified_jobs: [exec-53a49f95897042148803842d741f53fd, exec-2cc9d1a1cdd84e98b1c91cf88ecfbac5, exec-292fb2663b584601886f9084294b729b, exec-4c2e08b7bb3f40dd8feec11b2469a658, exec-17ed4ac37b5f4c82a528e83a5da8659c, exec-1ed37aaa640f4397aa54a077dbce1f25, exec-1ef49af0e2734aed98fed1f567f360b7]
verified_tasks: [T01-IL7Ra, T03-AlphaFold2-pLDDT-confidence]
updated: 2026-11-29
---

# structure_openmm_md_stability — short implicit-solvent MD drift

## 0. Contract in one paragraph

`structure_openmm_md_stability` repairs a structure form with PDBFixer, parameterises it
with an AMBER force field in implicit solvent, minimises, equilibrates and then runs a
short Langevin (middle) integrator trajectory, sampling one row of scalar statistics every
`sample_every` steps. The output is a 2-D `[frame, statistic]` table with the columns
`time_ps`, `temperature_k`, `potential_energy_kj`, `rmsd_angstrom` and
`radius_of_gyration_angstrom`; RMSD is measured against the post-equilibration structure,
so it is a *drift* curve, not a deviation from the input crystal model. The step needs the
isolated `openmm81` environment; it is CPU-friendly and, with `platform: "auto"`, uses a
GPU only if the OpenMM build actually exposes one.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `structure_openmm_md_stability` |
| kind | operator (Step, SDK protocol v3) |
| entry point | `src.task.step.steps.structure_openmm_md_stability:StructureOpenmmMdStabilityStep` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| category | `Structure` |
| environment | `openmm81` (isolated; must be prepared before first use) |
| canonical source | `src/task/step/steps/structure_openmm_md_stability.py` (271 lines) |
| descriptor | `docs/ops-sop/_generated/descriptors/structure_openmm_md_stability.json` |
| inputs arity | `1` |
| declared dependencies | `openmm==8.1.1`, `numpy==1.26.4` |

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `[atom_dim, field_dim]`, default `["atom", "field"]` | open: reader-supplied | 2-D numeric structure form with `x`, `y`, `z`, `resname`, `chain`, `residue_number`, `atom_name`, `element` | yes | non-empty form guard: `structure_openmm_md_stability: the structure form is empty` (`src/task/step/steps/structure_openmm_md_stability.py:229-230`) |
| `out` | `[frame_dim, "statistic"]`, default `["frame", "statistic"]` | axis 0: `frame0`, `frame1`, …; axis 1: `time_ps`, `temperature_k`, `potential_energy_kj`, `rmsd_angstrom`, `radius_of_gyration_angstrom` | 2-D numeric `float32`, one row per sampled frame | produced | — |

Axis-1 labels come from `STATISTICS`
(`src/task/step/steps/structure_openmm_md_stability.py:18`) and are also echoed in
`info.statistics` (`:266`); frame labels are generated as `frame{i}` (`:263`). The output
contract sets `axis_info_open: false`, so the column order is fixed.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | `src/task/step/steps/structure_openmm_md_stability.py:266` | no | `NaN` |
| `n_frames` | `drift_summary` `:72-85` | no | sampled frames, `1 + ⌊steps / sample_every⌋` (one extra row when `steps` is not a multiple) |
| `mean_temperature_k` | same | no | mean of the instantaneous temperatures derived from kinetic energy |
| `rmsd_final_angstrom` | same | no | RMSD of the last frame against the reference |
| `rg_change_angstrom` | same | no | last minus first radius of gyration (positive = swelling) |
| `seed` | same | no | the integrator seed that was used |
| `n_particles` | `:164-173` | no | OpenMM particle count after PDBFixer added hydrogens |
| `n_forces` | same | no | forces in the created system |
| `temperature` | same | no | the requested temperature (K) |
| `steps` | same | no | requested integration steps |
| `step_size_fs` | same | no | requested timestep |
| `statistics` | `:266` | no | the column order of axis 1 |

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `atom_dim` | string | `"atom"` | axis name | no | atom axis of the input and of the intermediate PDB | wrong rank → the PDB writer fails, not with a dedicated StepError |
| `field_dim` | string | `"field"` | axis name | no | all column reads | missing column → `the PDB form has no 'resname' column` family |
| `ph` | number | `7.0` | `0` – `14` | no | protonation state used by `addMissingHydrogens(ph)` (`:116`) | non-numeric fails schema validation |
| `temperature` | number | `300.0` | `250` – `450` K | no | thermostat set point; also the velocity-initialisation temperature (`:130`) | same |
| `friction` | number | `1.0` | `0.1` – `50` ps⁻¹ | no | Langevin collision frequency (`:120-122`) | same |
| `step_size_fs` | number | `2.0` | `0.5` – `4` fs | no | integrator timestep; converted to ps by `* 0.001` (`:121`) | same |
| `steps` | integer | `500` | `10` – `200 000` | no | number of integration steps **after** equilibration | same |
| `sample_every` | integer | `50` | `1` – `10 000` | no | sampling stride, in steps | same |
| `minimize_iterations` | integer | `500` | `0` – `100 000` | no | passed as `max(500, value)` to the minimiser (`:129`) — values below 500 are raised to 500 | same |
| `seed` | integer | `0` | `0` – `1 000 000` | no | integrator seed **and** velocity seed (`:123`, `:130`) | same |
| `platform` | string | `"auto"` | `auto`, `CUDA`, `OpenCL`, `CPU`, `Reference` | no | OpenMM platform selection with `precision="double"` (`:124-126`) | unavailable platform → `OpenMM platform 'CUDA' is not available; found ['CPU', 'Reference']` (a `RuntimeError`, not a `StepError`) |
| `threads` | integer | `0` | `0` – `256` | no | CPU threads; also honours `OPERON_CPU_LIMIT` / `OPERON_THREADS` / `OMP_NUM_THREADS` | same |
| `forcefield` | string | `"amber14-all.xml,implicit/gbn2.xml"` | comma-separated force-field XML names | no | `ForceField(*value.split(","))` (`:251`) — **no whitespace trimming** | a leading space in `" amber14-all.xml"` makes OpenMM reject the file name |
| `frame_dim` | string | `"frame"` | axis name | no | name of axis 0 of the output | — |
| `output` | string | `"frames"` | any context key | no | context key receiving the table | — |
| `remove_water` | boolean | `true` | `true` / `false` | no | drops `HOH`/`WAT`/`DOD` rows before writing the PDB (`:233-234`) — but PDBFixer removes them again, see §10 | — |
| `equilibrate_steps` | integer | `500` | `0` – `100 000` | no | equilibration steps before the reference frame is captured (`:131-132`) | same |

### steps, sample_every and the number of frames

Frames are appended at step 0, then whenever `step % sample_every == 0`, and once more at
`step == steps` (`src/task/step/steps/structure_openmm_md_stability.py:158-162`). Hence

```
n_frames = 1 + floor(steps / sample_every)                 if steps % sample_every == 0
n_frames = 1 + floor(steps / sample_every) + 1             otherwise
```

With the recorded recipe `steps: 5000`, `sample_every: 50` the table has exactly **101
rows** and covers **10 ps**, because `time_ps = step · step_size_fs · 0.001` and
`5000 · 2 fs = 10 000 fs` (`:150`).

### seed

`seed` is used twice: `integrator.setRandomNumberSeed(seed)` (`:123`) and
`context.setVelocitiesToTemperature(T, seed)` (`:130`), so a fixed seed makes the run
reproducible **on the same platform and build**. Different seeds move the trajectory: in
the archived seed sweep the standard deviation of the mean RMSD across seeds was 0.155 Å
(seeds 1/2/3 at 101 frames each: mean RMSD 1.097 / 1.379 / 1.349 Å),
which is the scale at which seed-to-seed differences must be judged.

### platform and threads

`select_platform` (`library/seed/src/task/step/steps/_openmm_platforms.py:39-68`) resolves
`auto` to the first available platform in the order CUDA → OpenCL → HIP → CPU → Reference.
On a CPU-only OpenMM build that means CPU; an explicit `CUDA` on such a host raises a
`RuntimeError`. `precision="double"` applies to GPU platforms; the CPU platform is always
double precision. Recorded runs that requested `CUDA` failed, and an `OpenCL` run sat at
0 % for 12 minutes before being cancelled.

## 4. Code logic (step by step)

1. **Import guard** (`src/task/step/steps/structure_openmm_md_stability.py:21-32`): the
   OpenMM imports happen lazily; if they fail the error names the pip command.
2. **Empty-form guard** (`:229-230`).
3. **Optional water removal** (`:233-234`, helper `:49-60`): rows whose resname is
   `HOH`/`WAT`/`DOD` are dropped and the atom axis is relabelled `atomN`; an all-kept or
   all-dropped form is returned unchanged.
4. **PDB round trip** (`:235-237`): the form is written to a temporary `input.pdb` with the
   shared `write_pdb` helper, inside a `TemporaryDirectory` that is removed afterwards.
5. **PDBFixer repair** (`:108-116`): `removeHeterogens(False)` → `findMissingResidues` →
   `findNonstandardResidues` → `replaceNonstandardResidues` → `removeHeterogens(True)` →
   `findMissingAtoms` → `addMissingAtoms` → `addMissingHydrogens(ph)`. The second
   `removeHeterogens(True)` call is what actually strips water and ligands.
6. **System creation** (`:118-119`): `ForceField(*forcefield_files)` then
   `createSystem(topology, nonbondedMethod=NoCutoff, constraints=HBonds)` — a
   **non-periodic, implicit-solvent** system with all bonds to hydrogen constrained.
7. **Integrator** (`:120-123`): `LangevinMiddleIntegrator(T, friction/ps,
   step_size_fs·0.001 ps)` with the seed set.
8. **Platform** (`:124-126`): `select_platform(openmm, platform, threads,
   precision="double")`.
9. **Context, minimisation, velocities, equilibration** (`:127-132`):
   `setPositions`, `LocalEnergyMinimizer.minimize(1.0, max(500, minimize_iterations))`,
   `setVelocitiesToTemperature(T, seed)`, then `integrator.step(equilibrate_steps)`.
10. **Reference frame** (`:157`): positions are captured **after** equilibration, so every
    RMSD in the table is drift relative to the equilibrated structure.
11. **Sampling loop** (`:158-162`): `frames = [sample(0)]`, then one
    `integrator.step(1)` per Python-loop iteration, sampling on the stride and at the final
    step.
12. **Per-frame sample** (`:134-155`): positions (Å), potential energy (kJ/mol), kinetic
    energy (kJ/mol), a finite-value guard that raises the divergence error, a Kabsch RMSD
    against the reference, the instantaneous temperature from the kinetic energy with
    `dof = 3·n_particles − n_constraints`, `time_ps`, and the radius of gyration.
13. **Summary** (`:164-173`): `drift_summary` plus particle/force counts and the requested
    settings.
14. **Table assembly and publication** (`:253-267`): rows are flattened in the fixed
    `STATISTICS` order, cast to `float32`, and published with the info table.

**Missing-value policy.** There is no partial result: a divergence aborts the whole run
rather than emitting a truncated table. `missing_code` is declared for schema uniformity.

## 5. Mathematics

### Langevin (middle) dynamics

Each step integrates the Langevin equation

```
m · dv/dt = F(x) − γ · m · v + sqrt(2 · m · γ · k_B · T) · ξ(t)
```

with `γ` = `friction` (ps⁻¹), `T` = `temperature` (K) and `ξ` white noise. The
"middle" scheme is a splitting integrator that keeps the configurational sampling accuracy
of BAOAB-like schemes while using one force evaluation per step. With `constraints=HBonds`
all X–H bonds are rigid, which is what allows a 2 fs timestep; going beyond 2–3 fs without
additional constraints produces the `constraints`/drift failures of §6.

Units: OpenMM works in nm and ps; the boundary converts positions to Å
(`value_in_unit(unit.angstrom)`, `:136`) and energies to kJ/mol (`:137-138`).

### Instantaneous temperature

```
T_inst = 2 · KE / (N_dof · R)
N_dof  = 3 · N_particles − N_constraints
R      = 0.008314462618 kJ·mol⁻¹·K⁻¹
```

(`temperature_from_kinetic`, `src/task/step/steps/structure_openmm_md_stability.py:42-46`;
`dof` at `:147`). The gas constant is the kJ/mol value, which is why the energy must be in
kJ/mol. Comparing `mean_temperature_k` with the requested `temperature` is the cheapest
sanity check on the run: a large deficit means the system is still relaxing or the
timestep is too large.

### Radius of gyration

```
Rg = sqrt( (1/M) · Σ_{a=1..M} ‖ p_a − p̄ ‖² )
```

(`:35-39`) with `p̄` the unweighted centroid of **all** particles, hydrogens included. It
is a size measure, not a shape measure; `rg_change_angstrom` > 0 means the structure
expanded. Because hydrogens are added by PDBFixer, `Rg` is not directly comparable with an
`Rg` computed on heavy atoms only.

### RMSD against the equilibrated frame

```
RMSD(t) = sqrt( (1/M) · Σ_a ‖ R·p_a(t) + t⃗ − p_a(t_ref) ‖² )
```

with `(R, t⃗)` the Kabsch transform that superposes the current frame onto
`p(t_ref)` (`:146`; Kabsch as in `structure_rmsd`). The reference is the post-equilibration
snapshot, so `RMSD(0) = 0` by construction and the curve measures *drift*, not deviation
from the input model. A structure that relaxes strongly during equilibration can therefore
look "stable" at 0.5 Å even though it moved several Å away from the crystal structure.

### Drift summary

```
n_frames            = len(frames)
mean_temperature_k  = mean_i T_inst(i)
rmsd_final_angstrom = RMSD(last frame)
rg_change_angstrom  = Rg(last) − Rg(first)
seed                = the seed used
```

(`drift_summary`, `:72-85`). There is no exponential fit, no block averaging and no
error estimate: this is a *drift report*, not a stability free energy.

### Assumptions, guards, interpretation

* Implicit solvent (`implicit/gbn2.xml`) with `NoCutoff`: no periodic box, no salt, no
  explicit waters. A trajectory that unfolds in vacuum-like conditions is not evidence
  that the fold is wrong.
* `HBonds` constraints plus 2 fs is the intended operating point; the guard for
  non-finite coordinates or energy (`:140-145`) fires when the integration blows up, and
  the suggested remedy in the message (lower the timestep or the temperature) is the
  correct one.
* Interpretation: over 10 ps, a well-folded domain typically drifts 1–3 Å RMSD with
  `|ΔRg|` below ~1 Å; a rapid rise above ~5 Å within the first picoseconds signals a
  clash, a missing ligand or a bad protonation state, not a folding event.
* Seed sensitivity: 0.155 Å SD on the mean RMSD across three seeds, so differences below ~0.3 Å between two
  runs are not meaningful.

## 6. Boundaries and failure modes

| precondition | why it is required | enforced at |
| --- | --- | --- |
| isolated environment `openmm81` installed | the step imports OpenMM | preparation: `isolated environment 'openmm81' is not installed` |
| non-empty structure form | nothing to simulate | `src/task/step/steps/structure_openmm_md_stability.py:229-230` |
| `resname` column present | water filtering and PDB writing | `:49-60` |
| the form writes a valid PDB | PDBFixer re-reads it | `:235-237` |
| the requested platform exists | OpenMM platform availability | `:124-126` (`_openmm_platforms.select_platform`) |
| the force-field files are loadable | parameterisation | `:118` |
| the trajectory stays finite | a blown-up integration cannot be summarised | `:140-145` |
| `steps ≥ 10`, `sample_every ≥ 1` | schema bounds | descriptor `parameters_schema` |

| verbatim error | condition |
| --- | --- |
| `structure_openmm_md_stability: the structure form is empty` | empty input (`:230`) |
| `structure_openmm_md_stability: openmm is required; install them with 'python -m pip install openmm'` | OpenMM missing from the interpreter (`:28-32`) |
| `OpenMM platform 'CUDA' is not available; found ['CPU', 'Reference']` | explicit platform not present (**RuntimeError**, not StepError) |
| `structure_openmm_md_stability: the trajectory diverged (non-finite coordinates or energy at step N); lower the timestep or the temperature` | NaN/inf coordinates or energy (`:141-145`) |
| `isolated environment 'openmm81' is not installed` | readiness/preparation gate before the run |

**SILENT** — a wrong but non-failing result:

* **SILENT** `remove_water: false` does not keep water: `md_run` calls
  `removeHeterogens(True)` (`:112`) after the non-standard-residue replacement, so all
  heterogens are stripped regardless. The flag only saves a preprocessing pass.
* **SILENT** `minimize_iterations` below 500 is silently raised to 500 (`:129`), so a
  "quick" minimisation is not quicker.
* **SILENT** `forcefield` values are split without trimming (`:251`); a value like
  `"amber14-all.xml, implicit/gbn2.xml"` fails with an OpenMM file-not-found that does
  not mention the whitespace.
* **SILENT** the RMSD reference is the *equilibrated* frame (`:157`); a large
  equilibration relaxation is invisible in the table and can make a drifting model look
  stable.
* **SILENT** `Rg` includes hydrogens added by PDBFixer, so it is not comparable with a
  heavy-atom `Rg` computed elsewhere.

## 7. Complexity and resources

Let *N* be the number of particles after hydrogens are added (roughly 1.5–2× the heavy
atom count), *S* = `steps` and *F* = number of sampled frames.

* System creation, minimisation, equilibration: `O(N)` memory, `O(N²)` force evaluation
  for the **implicit-solvent** non-bonded part with `NoCutoff` (all pairs) — this is the
  dominant per-step cost and the reason large complexes are slow on CPU.
* Trajectory: `S` Python-level iterations, each calling `integrator.step(1)`
  (`src/task/step/steps/structure_openmm_md_stability.py:158-162`), i.e. one Python-level
  call per MD step; the interpreter overhead is measurable at `S = 10⁵`.
* Sampling: `O(N)` per sampled frame (positions + one Kabsch); only **scalars** are kept
  in `frames`, so the output memory is `O(F)`, not `O(F·N)`.
* Output: `F × 5` `float32`.
* Practical limit: the archived runs are the best guide — 5 000 steps on a small
  single-chain model with CPU threads completed; a 25 000-step CPU run was cancelled when
  the execution lease was reclaimed, and a full-atom complex run failed after 61 minutes
  with `environment bridge timed out after 3660s` while producing no progress output. Keep
  `steps·N` modest (≲ 10⁶ particle-steps per CPU core for a same-day result) and prefer
  `sample_every` ≥ 50.

Port count: 1 input (limit 20); the resource limit that matters is wall time, not ports.

## 8. Environment, dependencies, resources

* **Environment**: `openmm81` (`library/seed/operon/environments.json`), Python 3.11,
  requirements `openmm==8.1.1`, `numpy==1.26.4`, `setuptools>=68,<81`, `wheel`,
  `pydantic>=2.7`, `psutil>=5.9`; `venv_shared: true`. Notes in that file record that the
  OpenMM 8.1.1 wheels use the NumPy 1 ABI and that PDBFixer 1.9 is bundled inside the
  operator library.
* **Preparation** (required once per host): `operon_workflow_prepare_environment` on the
  route, or `operon_environments_prepare(names=["openmm81"])`. Until it succeeds,
  readiness blocks with `isolated environment 'openmm81' is not installed`.
* **Python packages used**: `openmm` (integrator, platforms, `LocalEnergyMinimizer`),
  `pdbfixer` (bundled), `numpy`.
* **External binaries**: none — no CUDA toolkit is required for the CPU platform.
* **GPU**: optional. `platform: "auto"` picks a GPU platform when the build exposes one;
  on a CPU-only build the run is CPU. Explicit `CUDA`/`OpenCL` on such a host fails.
* **Resources**: none on disk; the input PDB is written into a temporary directory and
  deleted.
* **Degradation**: without the environment nothing runs; with a broken platform name the
  failure is a `RuntimeError` from the platform selector rather than a `StepError`.

## 9. Recommended usage (verified recipes)

```json
{
  "schema_version": 2,
  "name": "10 ps implicit-solvent drift check",
  "base_dir": "examples/quickstart",
  "nodes": [
    {"id": "model", "kind": "source", "title": "model",
     "source": {"reader": "PdbReader", "path": "data/model.pdb",
                "dims": ["atom", "field"], "labels": {"atom": "auto", "field": "builtin"}}},
    {"id": "md", "kind": "operator", "operator": "structure_openmm_md_stability",
     "title": "MD drift",
     "params": {"atom_dim": "atom", "field_dim": "field",
                "temperature": 300.0, "step_size_fs": 2.0,
                "steps": 5000, "sample_every": 50,
                "equilibrate_steps": 500, "minimize_iterations": 500,
                "platform": "auto", "threads": 4, "seed": 0,
                "remove_water": true, "output": "frames"}}
  ],
  "edges": [
    {"id": "m-md", "source": "model", "target": "md",
     "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

| do | don't |
| --- | --- |
| prepare `openmm81` before submitting | submit first and read `isolated environment 'openmm81' is not installed` |
| keep `step_size_fs` at 2 with `HBonds` constraints | raise it to 4 fs "to go faster" — the trajectory diverges |
| compare `mean_temperature_k` with `temperature` | trust `rmsd_angstrom` alone |
| treat 101 rows / 10 ps as a *drift* report | call a 10 ps run a stability or folding measurement |
| request `platform: "auto"` | hard-code `CUDA` unless the host is known to expose it |

**Proving jobs**: `exec-2cc9d1a1cdd84e98b1c91cf88ecfbac5`, `exec-292fb2663b584601886f9084294b729b`
and `exec-1ed37aaa640f4397aa54a077dbce1f25` (T03, including the `md-seeds.s2` sweep),
status `ok`. Counter-examples in the same archive: `exec-53a49f95897042148803842d741f53fd`
(failed, CUDA unavailable), `exec-4c2e08b7bb3f40dd8feec11b2469a658` and
`exec-17ed4ac37b5f4c82a528e83a5da8659c` (cancelled), `exec-1ef49af0e2734aed98fed1f567f360b7`
(failed after 61 min, `environment bridge timed out after 3660s`).
Preceding reader: a PDB/mmCIF reader or `colabfold_predict`; following exporter:
`artifact_export` (the frame table) or a plot step on `time_ps` vs `rmsd_angstrom`.

## 10. Pitfalls

1. **Readiness blocked.** Symptom: `isolated environment 'openmm81' is not installed`.
   Root cause: the environment was never prepared on this host. Fix:
   `operon_workflow_prepare_environment` (or `operon_environments_prepare`).
2. **CUDA requested on a CPU host.** Symptom:
   `OpenMM platform 'CUDA' is not available; found ['CPU', 'Reference']`. Root cause:
   `select_platform` raises a `RuntimeError` (`library/seed/src/task/step/steps/_openmm_platforms.py:39-68`).
   Fix: `platform: "auto"`.
3. **Trajectory diverged.** Symptom: the divergence `StepError` naming the step index.
   Root cause: timestep too large for the constraints, or a bad initial geometry. Fix:
   `step_size_fs: 1`, lower `temperature`, or raise `minimize_iterations`.
4. **Long run, no output, then a lease/bridge failure.** Symptom:
   `environment bridge timed out after 3660s` or a cancelled run at 0 %. Root cause: the
   step prints nothing during the trajectory and has no `timeout_seconds`
   (`src/task/step/steps/structure_openmm_md_stability.py:158-162`); the host reclaims the
   worker. Fix: shrink `steps`, raise `sample_every`, and prefer a small single-chain model.
5. **Water did not go away.** `remove_water: false` cannot keep it — `md_run` calls
   `removeHeterogens(True)` (`:112`). Fix: accept implicit solvent, or a different operator.
6. **Force-field name rejected.** Symptom: an OpenMM `ValueError` about the file. Root
   cause: `split(",")` without `strip()` (`:251`). Fix: no spaces after commas.
7. **`remove_water` vs `resname`.** A form without `resname` fails while filtering water
   (`:49-60`) before any MD starts. Fix: use a reader that emits `resname`.

## 11. Pre-submit checklist

- [ ] `operon_environments` lists `openmm81` as `ready`.
- [ ] `operon_context` shows one edge into `in-0`.
- [ ] `platform` is `auto` unless the host is known.
- [ ] `steps`/`sample_every` give the intended frame count (`1 + steps/sample_every`).
- [ ] After the run: `info.n_frames` matches the formula, `mean_temperature_k` is within
      ~10 % of `temperature`, the first `rmsd_angstrom` is 0.0, and the table has the five
      expected columns.
- [ ] Sanity number: 5 000 steps × 2 fs = 10 ps and 101 rows at `sample_every: 50`.
- [ ] Expected output shape: `F × 5` `float32`, rows `frame0…frame{F−1}`.

## 12. Evidence

| item | value |
| --- | --- |
| tasks | `T01-IL7Ra`, `T03-AlphaFold2-pLDDT-confidence` |
| ok jobs | `exec-2cc9d1a1cdd84e98b1c91cf88ecfbac5`, `exec-292fb2663b584601886f9084294b729b`, `exec-1ed37aaa640f4397aa54a077dbce1f25`, `exec-1ef49af0e2734aed98fed1f567f360b7` |
| failed / cancelled jobs | `exec-53a49f95897042148803842d741f53fd` (CUDA), `exec-4c2e08b7bb3f40dd8feec11b2469a658`, `exec-17ed4ac37b5f4c82a528e83a5da8659c` |
| exported evidence | `export()` returns `rows` (the full frame table), `summary` and `statistics` (`src/task/step/steps/structure_openmm_md_stability.py:270-271`) |
| coverage | `docs/ops-sop/_generated/verified_usage.json`, key `structure_openmm_md_stability` |

### Artifact checksums

| artifact | bytes | md5 | what it proves |
| --- | --- | --- | --- |
| `T03-AlphaFold2-pLDDT-confidence/results/req-88e1e8188a9f391fbc74a24c/results/artifacts/exports/cbc9e5b8aaa44421beec37648b1f74fb/t03_md_frames.csv` | 9765 | `657e8e12f92d87aa74e60eb4ded39814` | trajectory summary export, header `frame,time_ps,temperature_k,potential_energy_kj,rmsd_angstrom,radius_of_gyration_angstrom` |
| `T03-AlphaFold2-pLDDT-confidence/results/req-8707ca187b23daf01199482d/results/artifacts/exports/992a639ddec34572bfeef8fae171527e/t03_md_seed1.csv` | 9756 | `ef7b1ad0615e1a6475b6ffc08bc636d6` | seed-1 replicate of the same run (seed sweep) |
