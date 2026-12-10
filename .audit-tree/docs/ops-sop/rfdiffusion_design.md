---
id: rfdiffusion_design
kind: operator
title: RFdiffusion backbone design
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.rfdiffusion_design:RfdiffusionDesignStep
category: Machine Learning
env: rfdiffusion
verified_jobs: [exec-27980eb31c28448f809b024a9a86971b, exec-c9724da4f1274ce9b78a0064c63be8e5]
verified_tasks: [T01-IL7Ra, T02-GLP1R-ACTIVATE-VHH]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`rfdiffusion_design` takes exactly one structure form (`[atom, field]`, or a
`FileArtifact` in `pdb`/`ent`/`cif`/`mmcif`, or a host path in `structure_path`),
re-emits that form as a PDB when necessary, shells out to the official
`scripts/run_inference.py` of an RFdiffusion checkout with hydra overrides for
`contigs`, `num_designs`, `input_pdb`, `ppi.hotspot_res` and the checkpoint, and
returns the generated backbones as one dense `float32` table —
`[design, atom, field]` for the whole batch, or `[atom, field]` when
`design_index` selects one design
(`library/seed/src/task/step/steps/rfdiffusion_design.py:299-306`). It computes no
score, no RMSD and no ranking: design order is file order, the atom axis is
synthetic (`atom1…atomN`), and residue identity lives only in the `field`
columns. Hotspot runs need an explicit `checkpoint` pointing at
`Complex_beta_ckpt.pt`; the default `Complex_base_ckpt.pt` is not distributed by
this library (`library/seed/src/task/step/steps/rfdiffusion_design.py:93-99`).
The step is GPU-bound in practice and its `device` parameter is *not* read by the
implementation.

## 1. Identity and provenance

- kind `operator`, id `rfdiffusion_design`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.task.step.steps.rfdiffusion_design:RfdiffusionDesignStep`.
- declaring module `library/seed/src/task/step/steps/rfdiffusion_design.py`
  (333 lines); `provider = "operon-core"`
  (`library/seed/src/task/step/steps/rfdiffusion_design.py:155`),
  `protocol_revision = 3.7` (`:160`), icon `ShareNetwork` (`:175`).
- parameter sidecar `rfdiffusion_design.RfdiffusionDesignStep.parameters.json`
  (120 lines, declared at `library/seed/src/task/step/steps/rfdiffusion_design.py:157`);
  documentation sidecar `rfdiffusion_design.RfdiffusionDesignStep.md`
  (`documentation.status = authored`).
- helper modules: `_port_inputs` (port → path),
  `_protein_common` (form → PDB, design selection),
  `_resources_common` (resource check), `_native_results` (saved PDBs),
  `_device_common` is **not** imported here.
- shipped by the `seed` library bundle. There is **no** shipped template route
  that uses it (`grep -rln "rfdiffusion_design" library/seed/routes` returns
  nothing); the only end-to-end graphs are the task workspaces
  `T01-IL7Ra/route.json` and `T02-GLP1R-ACTIVATE-VHH/route.json`.
- related operators: `structure_extract_chain` (normal producer of the input),
  `proteinmpnn_design` (consumer, needs `design_index` on its own port),
  `rfdiffusion_binder`-style wrappers that add scoring.
- stale page warning: `docs/operators/rfdiffusion_design.md:5` still says
  "(249 lines)", `docs/operators/rfdiffusion_design.md:26` still declares
  `schema={"ndim": 3, …}` and `docs/operators/rfdiffusion_design.md:35` still
  says `device` defaults to `cpu`. The current source has 333 lines, declares no
  `ndim`, and defaults `device` to `auto`; trust the source lines cited here.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | `[atom, field]` (declared contract `numeric: True`, dims from the `atom_dim`/`field_dim` params, `labels: []`, `library/seed/src/task/step/steps/rfdiffusion_design.py:178`) | none declared; field columns are whatever the upstream PDB reader emits (`x`, `y`, `z`, `residue_number`, `atom_name`, `resname`, `chain`, …) | engine form, or `FileArtifact` in `pdb`/`ent`/`cif`/`mmcif` (`library/seed/src/task/step/steps/_port_inputs.py:20`); a form is re-emitted to a temporary PDB (`library/seed/src/task/step/steps/_protein_common.py:108-131`) | yes, exactly 1 (`inputs_arity = 1`, `library/seed/src/task/step/steps/rfdiffusion_design.py:194`) | `rfdiffusion_design需要 1 个输入，请连接全部端口。` (`operon/planning/graph_compiler.py:228`) |
| out-0 | `[design, atom, field]` when `design_index = 0`; `[atom, field]` when `design_index = k ≥ 1` (`library/seed/src/task/step/steps/rfdiffusion_design.py:299-306`) | `design` = `design1…designN` (`:134`); `atom` = synthetic `atom1…atomN` in PDB order (`:125-127`); `field` = the reader's PDB columns, label-encoded, inverse maps in `info.encoders` (`:116-121`) | dense `float32` (`:135`) | — | — |

Output `info` keys written (`library/seed/src/task/step/steps/rfdiffusion_design.py:311-320`):

| info key | type | semantics |
|----------|------|-----------|
| `missing_code` | `NaN` | marker for absent entries; the table itself has no holes |
| `n_designs` | int | designs **produced by the run**, not the number kept after `design_index` (`:313`) |
| `design_index` | int | the selection that was applied; `0` means "all" (`:314`) |
| `n_atoms` | int | atoms per design; `0` for an empty result (`:147`, `:315`) |
| `designs` | list of dicts | per design `{index, path, n_atoms}`, 1-based `index` (`:136-138`, `:316`) |
| `encoders` | dict | inverse maps for the label-encoded text columns, taken from the first design's reader form (`:116-121`, `:317`) |
| `contigs` | string | the exact string passed to hydra (`:318`) |
| `rfdiffusion_path` | string | resolved checkout root (`:319`) |

`info` keys **read** from the input form (only when the port carries a form, not
a path): `labels[field]` plus the label-encoded column names that
`write_structure_pdb` decodes — `atom_name`, `resname`, `chain`, `element`,
`altloc`, `insertion_code` — and the numeric columns `x`, `y`, `z`,
`occupancy`, `bfactor`, `residue_number`
(`library/seed/src/task/step/steps/_protein_common.py:194-208`). Water residues
(`HOH`, `WAT`, `DOD`, `H2O`) are dropped on the way out
(`library/seed/src/task/step/steps/_protein_common.py:229-230`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `atom_dim` | string | `atom` | name of the input atom axis | no | dimension name used by the declared input contract (`library/seed/src/task/step/steps/rfdiffusion_design.py:178`); **not** forwarded to the form→PDB conversion, which hard-codes `atom` (`:202`) | contract: `需要维度 atom` when the form uses another name |
| `field_dim` | string | `field` | name of the input field axis | no | same as above | contract: `需要维度 field` |
| `structure_path` | string | `""` | path on the run host; empty means "use the port" | no | fallback PDB when no port is wired; a wired port always overwrites it (`:201-202`) | `rfdiffusion_design: structure_path {path} is not a file` (`:209-211`) |
| `contigs` | string | `""` | characters `[A-Za-z0-9/,()\- ]` and at least one digit (`:27`, `:39-45`) | **yes** | passed verbatim as `contigmap.contigs=[…]` (`:86`) | `rfdiffusion_design: contigs is required, for example 'A1-100' or '50-80 A1-100,0'` (`:35-38`); `… contains characters RFdiffusion does not accept …` (`:40-43`); `… declares no residue range` (`:45`) |
| `num_designs` | integer | `1` | 1–100 | no | `inference.num_designs` (`:85`); the runner writes that many PDBs | schema-level (JSON Schema min/max); a non-integer fails parameter validation before the step runs |
| `design_index` | integer | `0` | 0–100 | no | `0` keeps every design as 3-D `[design, atom, field]`; `k ≥ 1` keeps design *k* in run order as 2-D (`:281-288`, `:299-306`) | `rfdiffusion_design: design_index {k} is outside the {n} design(s) the run produced` (`:284-287`) |
| `device` | string | `auto` | `auto`, `cpu`, `cuda` | no | **no effect** — the module never reads it (`grep -n device` over the file returns nothing); the runner's hydra config decides | schema enum only; the parameter is silently ignored |
| `rfdiffusion_path` | string | `""` | checkout root containing `scripts/run_inference.py` | no | overrides the resolved resource root (`:215-217`) | `rfdiffusion_design: {runner} is missing from the checkout` (`:219-220`), or the resource message below |
| `python_executable` | string | `""` | absolute path to an interpreter | no | interpreter for `run_inference.py`; a bare name such as `python` is treated as empty (`:226-231`) | `rfdiffusion_design: interpreter '{python}' is not available` (`:261-264`) |
| `timeout_seconds` | integer | `3600` | 60–86400 | no | wall-clock cap on the subprocess (`:233`, `:253-258`) | `rfdiffusion_design: the designer timed out after {n} s` (`:265-268`) |
| `output` | string | `designs` | any new form name | no | name of the produced form (`:203`) | — |
| `hotspots` | string | `""` | comma-separated `A45`-style tokens matching `[A-Za-z0-9]{1,4}[-:]?[0-9]+` (`:66`) | no | passed as `ppi.hotspot_res=[…]` (`:90-92`); requires `checkpoint` | `rfdiffusion_design: hotspot {part} must look like A45 or A45-47` (`:67-69`); `rfdiffusion_design: hotspot runs need checkpoint=<path to Complex_beta_ckpt.pt>; the default Complex_base_ckpt.pt is not distributed` (`:94-99`) |
| `checkpoint` | string | `""` | path to a `.pt` checkpoint | required with `hotspots` (else optional) | `inference.ckpt_override_path` (`:100-101`) | same hotspot/checkpoint error when missing |

## 4. Code logic step by step

1. **Port first.** If a port is connected, `params["structure_path"]` is
   overwritten with the path produced by `_port_inputs.structure(...)`
   (`library/seed/src/task/step/steps/rfdiffusion_design.py:201-202`). The
   fallback string in `structure_path` is therefore only used for unwired ports,
   and a stacked 3-D input fails here, not later: `_port_inputs.structure` calls
   `_protein_common.structure_file(..., design_index=0)`
   (`library/seed/src/task/step/steps/_port_inputs.py:55-57`), which reaches
   `design_frame` and raises
   `… the structure form carries {N} designs (dims …); set design_index …`
   (`library/seed/src/task/step/steps/_protein_common.py:156-160`) with no way to
   pass an index from this operator.
2. **Resolve the structure.** `structure_path` is expanded and resolved; a
   missing file fails (`:204-211`). Note it is resolved before the resource
   lookup, so path errors report before resource errors.
3. **Validate the two free-text knobs early** (`:212-213`): `parse_contigs`
   (required, character set, at least one digit) and `parse_hotspots` (format
   only). Both are validated a second time when the command is built
   (`:86`, `:90`).
4. **Resolve the checkout.** `require("rfdiffusion_design", "rfdiffusion", root)`
   returns the resource and its root, or raises with the resource remedy
   (`library/seed/src/task/step/steps/_resources_common.py:743-757`); the runner
   must be `<root>/scripts/run_inference.py` (`:217-220`).
5. **Resolve the interpreter** (`:222-232`): a value without a path separator is
   discarded (this is the code comment's point — `python` from the bridge PATH
   would silently lose the checkout's interpreter), then
   `<checkout>/env/bin/python` if present, else `sys.executable`.
6. **Choose the device:** nowhere. `device` is not read, and no
   `inference.device` override is added (`grep -n device` over the module
   returns nothing). The runner's hydra defaults apply.
7. **Build the command** in `design_command` (`:73-102`):
   `python run_inference.py inference.output_prefix=<tmp>/out/design
   inference.num_designs=N contigmap.contigs=[<contigs>]`, then
   `inference.input_pdb=<path>` when a structure exists (`:88-89`), then
   `ppi.hotspot_res=[A45,A67]` (`:90-92`), then the checkpoint gate
   (`:93-99`) and `inference.ckpt_override_path=<path>` (`:100-101`).
8. **Environment and cwd** (`:238-251`): `PYTHONPATH` gets the checkout root
   prepended; `LD_LIBRARY_PATH` is rebuilt from `sys.prefix` and the chosen
   interpreter's prefix plus any existing value; `cwd` is the checkout root
   (`:255`). This is what makes the checkout's vendored `dgl`/`e3nn` imports work.
9. **Run and classify failures** (`:252-274`): `FileNotFoundError` → interpreter
   error; `TimeoutExpired` → timeout error; non-zero return code → error with the
   last 1500 characters of stderr/stdout.
10. **Collect and select** (`:275-288`): `design_paths` globs `design*.pdb`, falls
    back to `*.pdb`, and sorts by the **trailing number of the file stem**
    (`:49-59`); an empty glob is an error; `design_index` is 1-based over that
    sorted list.
11. **Stack** (`:105-149`, called at `:289`): each PDB is read with
    `read_source(path, ["atom", "field"], {"atom": "auto", "field": "builtin"})`
    (`:115`); the first design fixes the `field` labels and `info.encoders`
    (`:116-121`); later designs must carry an identical field label map
    (`:122-123`) and an identical atom count (`:128-133`); atom labels are
    renamed `atom1…atomN` by position (`:124-127`); the frames are stacked on a
    new leading axis (`:139-143`).
12. **Persist** (`:290-297`): every kept design is copied into the step's
    `rfdiffusion` output directory and registered as `design-{i}` /
    `design_{i-1}.pdb` / title `Backbone {i}`, then remembered as native results.
13. **Shape the result** (`:299-321`): selected → `data[0]`, drop the `design`
    labels, dims `[atom, field]`; otherwise dims `[design, atom, field]`. `info`
    is filled from the stack summary and the parameters; the form is assigned to
    `ctx[output]` and kept for `export()` (`:322-333`).

Contract disagreements worth knowing: the declared output shape is a bare
`declare` with no `ndim` because the operator legitimately returns 2-D or 3-D
(`:180-189`); `atom_dim`/`field_dim` are contract-only (step 1 hard-codes
`atom`/`field`); `n_designs` counts produced designs even after selection; and
`device` is schema-only.

## 5. Mathematics

No mathematical transformation is applied to the coordinates: the operator
forwards parameters to hydra and concatenates PDB tables. What it does compute
is arithmetic and indexing, and those are the only quantities that can be checked
from its output:

- **Length arithmetic of the contig string.** For a contig expression the total
  modelled length is
  $$L = \sum_{m \in \text{motif segments}} (\text{end}_m - \text{start}_m + 1) + \sum_{g \in \text{generated segments}} n_g$$
  where a `<chain><start>-<end>` segment is a motif carved out of
  `inference.input_pdb` and a bare integer is de novo length. The verified T01
  request `B21-213/0 58` is therefore $193 + 58 = 251$ residues, and the produced
  PDB has $4 \times 251 = 1004$ atoms — four backbone atoms (N, CA, C, O) per
  residue, which is exactly what RFdiffusion writes. Units: residues for $L$,
  atoms for $A$, Ångström for the coordinate columns.
- **Atom-count guard.** Stacking requires every design to have the same $A$
  (`library/seed/src/task/step/steps/rfdiffusion_design.py:128-133`). Since $A$
  is determined by $L$ and every design of one run shares the contigs, this holds
  for fixed-length contigs; a variable-length contig expression (e.g. `50-80`)
  can produce designs of different length and then fails, so select a single
  design instead of stacking.
- **Selection index.** `design_index = k` maps to the $k$-th entry of the sorted
  file list, i.e. zero-based `k-1` on the stacked axis (`:288`, `:302`); the
  guard is $1 \le k \le D$ where $D$ is the produced count.
- **Diffusion timesteps are not exposed.** RFdiffusion denoises for a configurable
  number of steps $T$ (the published inference default is 50, set through
  `diffuser.T`); this operator passes no `diffuser.T` override, so $T$ is
  whatever the checkout's config says. There is no parameter for $T$, for
  `deterministic`, or for guidance scale — shortening or lengthening diffusion
  requires editing the checkout, and that edit is invisible to the workflow's
  provenance.
- **Hotspot conditioning.** `ppi.hotspot_res` supplies the set $H$ of target
  residues the generated chain is steered towards. Only the complex-beta
  checkpoint was trained with that conditioning, which is why the operator
  refuses hotspot runs without `checkpoint` (`:93-99`). Nothing in the operator
  scores the result against $H$; the designs are not ranked by hotspot contact.
- **Design order carries no meaning.** `design_paths` sorts by the trailing
  digits of the file stem (`:49-59`), i.e. by write order. There is no
  score sort, no contact filter, and no guarantee that `design_0` is the design
  that best satisfies the hotspots; two runs of the same contigs have produced
  byte-identical sizes with different MD5s and different behaviour downstream
  (see §12).

## 6. Boundaries and failure modes

Preconditions:

| precondition | why | consequence if violated |
|--------------|-----|-------------------------|
| an RFdiffusion checkout with `scripts/run_inference.py` and a checkpoint under `models/` | the operator only shells out | resource error, § below |
| a GPU-enabled interpreter in the `rfdiffusion` environment | the designer allocates a CUDA model | run fails inside the runner (exit code + traceback tail) |
| a contig expression that RFdiffusion's `contigmap` parser accepts | only character-level validation happens here (`:39-45`) | loud hydra error, reported through the exit-code branch |
| hotspot runs: `checkpoint` set to `Complex_beta_ckpt.pt` | base checkpoint is not trained for hotspot conditioning | explicit `hotspot runs need checkpoint=…` error |
| `num_designs × designs` fits the working disk | PDBs are written to a temp dir, then copied | temp-dir exhaustion, loud |

Verbatim errors (from the module, all prefixed with the operator id):

| error (verbatim) | trigger | line |
|------------------|---------|------|
| `rfdiffusion_design: contigs is required, for example 'A1-100' or '50-80 A1-100,0'` | empty/whitespace `contigs` | `library/seed/src/task/step/steps/rfdiffusion_design.py:35-38` |
| `rfdiffusion_design: contigs {value!r} contains characters RFdiffusion does not accept (letters, digits, '-', '/', ',', parentheses and spaces)` | character outside `_CONTOG` | `:40-43` |
| `rfdiffusion_design: contigs {value!r} declares no residue range` | no digit in the string | `:45` |
| `rfdiffusion_design: hotspot {part!r} must look like A45 or A45-47` | hotspot token fails `[A-Za-z0-9]{1,4}[-:]?[0-9]+` | `:67-69` |
| `rfdiffusion_design: hotspot runs need checkpoint=<path to Complex_beta_ckpt.pt>; the default Complex_base_ckpt.pt is not distributed` | `hotspots` set, `checkpoint` empty | `:94-99` |
| `rfdiffusion_design: structure_path {path} is not a file` | path given and absent | `:209-211` |
| `rfdiffusion_design: {runner} is missing from the checkout` | checkout lacks `scripts/run_inference.py` | `:219-220` |
| `rfdiffusion_design: interpreter {python!r} is not available` | `FileNotFoundError` from `subprocess.run` | `:261-264` |
| `rfdiffusion_design: the designer timed out after {n} s` | `timeout_seconds` exceeded | `:265-268` |
| `rfdiffusion_design: the designer failed with exit code {rc}: {tail}` | non-zero return code; `tail` = last 1500 chars | `:269-274` |
| `rfdiffusion_design: the designer produced no PDB under {outdir}` | glob found nothing | `:276-279` |
| `rfdiffusion_design: design_index {k} is outside the {n} design(s) the run produced` | `k > D` | `:283-287` |
| `rfdiffusion_design: the designs carry different field columns` | designs have different field label maps | `:122-123` |
| `rfdiffusion_design: design {i} has {a} atoms, expected {b}; the designs of one run must share an atom set, or set design_index to keep a single design` | unequal atom counts while stacking | `:128-133` |
| `rfdiffusion_design: resource 'rfdiffusion' is missing …; set OPERON_RFDIFFUSION_PATH …; install: …` | resource check failed | `library/seed/src/task/step/steps/_resources_common.py:724-757` |

Silent-wrong cases (**SILENT**):

| symptom | mechanism | line |
|---------|-----------|------|
| `device: cpu` still runs on the GPU (or `device: cuda` runs on CPU) | the parameter is never read | `—` (absent from the module) |
| `design_0` is treated as "the best design" | selection is file order, not a score | `:49-59`, `:288` |
| report says `n_designs: 4` while the form holds 1 design | `n_designs` is the produced count | `:313` |
| downstream code looks for residue numbers in the atom labels and finds `atom1…` | atom labels are synthetic | `:124-127` |
| `structure_path` is ignored although set | a wired port overwrites it | `:201-202` |
| a hotspot range `A45-47` is accepted by the regex but the designer expects single residues | character-level validation only | `:66` |
| the same `design_0.pdb` name holds different coordinates in two jobs | each job samples independently | §12 D16 |

## 7. Complexity and resources

- Let $D$ = `num_designs` (≤ 100), $L$ = modelled residues, $A = 4L$ atoms per
  design (backbone only), $F$ = number of field columns of the upstream reader.
- Output size: `4 · A · F` bytes per design (float32) plus labels; $D$
  designs are stacked when `design_index = 0`, so the form holds $D \cdot A \cdot F$
  floats. The verified runs used $D = 4$, $L = 251$, $A = 1004$, $F \approx 20$ for
  the T01 structure, i.e. about 320 KB of table for four designs, plus four PDBs
  of 67 268 B each.
- Runtime: dominated by the designer (model load + $T$ denoising steps × $D$
  designs), not by the operator. Denoising cost grows super-linearly with $L$
  (pair attention) and linearly with $D$ and $T$. The step exports no timing
  field, so read the job log for wall time; `timeout_seconds` (default 3600) is
  the only budget control.
- Memory: the checkpoint is ~483 MB on disk and the model is loaded once per
  run; GPU memory must hold the model plus the $L$-residue graph. The operator
  allocates nothing beyond the PDB tables and the stacked array.
- Port cap: the engine allows at most 20 input ports
  (`operon/planning/graph_models.py:67`), this step declares 1; connect the
  target structure to `in-0`.
- Host cost: $D$ PDB writes to a temp directory plus $D$ copies into the task
  directory; design files dominate the artifact volume.

## 8. Environment, dependencies, external resources

- environment: `rfdiffusion` (descriptor `resources.environment`), mapped in
  `library/seed/operon/environment_assignments.json` to this operator. The step
  process itself runs in the engine's environment; the designer runs in the
  interpreter resolved in step 5 of §4 — by default the checkout's own
  `env/bin/python`.
- declared dependencies: `numpy>=1.24` (`dependency_imports: ["numpy"]`);
  everything else (torch, hydra, e3nn, dgl) belongs to the checkout's own
  environment, not to the operator.
- external resource `rfdiffusion` (`library/seed/src/task/step/steps/resources.json`,
  entry starting at line 619): kind `code+weights`, required files
  `scripts/run_inference.py` and `models/Complex_beta_ckpt.pt`, env var
  `OPERON_RFDIFFUSION_PATH`, default root
  `~/.local/share/operon/resources/rfdiffusion`, `link_unit: tree` (link an
  existing checkout instead of downloading). The download manifest includes
  `models/Base_ckpt.pt` (483 616 107 B) and `models/Complex_beta_ckpt.pt`
  (483 380 617 B) from `files.ipd.uw.edu`; only the complex-beta file is in the
  required list, which is why hotspot runs work as soon as the resource reports
  `ok`.
- prepare commands: fetch or link the resource once, outside the project tree —
  `operon_resource_download('rfdiffusion')` (MCP) or the Resource panel/CLI
  equivalent, alternatively `operon_resource_link(name='rfdiffusion', source=…)`
  for an existing RFdiffusion checkout; verify with
  `python scripts/check_resources.py`, which prints `OK`/`PARTIAL`/`MISSING`, the
  resolved directory and the install command
  (`docs/large_resources.md:93-105`). Then prepare the isolated environment
  (`operon_environments_prepare(names=["rfdiffusion"])` / desktop Environment
  panel) so the subprocess interpreter has torch with CUDA.
- GPU: required in practice. The operator exposes no device switch (§5), so the
  runner's hydra config selects the device; a CPU-only environment will either
  be very slow or fail inside torch. Verify CUDA from the checkout's interpreter
  (`<checkout>/env/bin/python -c "import torch; print(torch.cuda.is_available())"`).
- degradation: none. Without the checkout, the runner, or a usable checkpoint the
  step fails loudly; there is no CPU/surrogate fallback and no cached designs.

## 9. Recommended usage (verified recipes)

Canonical graph, mirroring the executed T01 chain (`T01-IL7Ra/route.json`):

```yaml
sources:
  complex_cif:
    path: input/3DI3.cif
    reader: MmcifReader
    dims: [atom, field]
    labels: {atom: auto, field: builtin}
steps:
  - name: target
    operator: structure_extract_chain
    inputs: [complex_cif]
    params: {chain: B}
  - name: designs
    operator: rfdiffusion_design
    inputs: [target]
    params:
      contigs: "B21-213/0 58"     # motif B21-213, chain break, 58 de novo residues
      num_designs: 4
      design_index: 0             # keep all four as [design, atom, field]
  - name: export_results
    inputs: [designs]
    params: {format: pdb, filename: designs}
```

Proving jobs: `exec-27980eb31c28448f809b024a9a86971b` (`T01-IL7Ra` step `s3`,
`B21-213/0 58`, `num_designs=4`, four `design_0..3.pdb` of 67 268 B each) and
`exec-c9724da4f1274ce9b78a0064c63be8e5` (`T02-GLP1R-ACTIVATE-VHH` step `s3`,
`F38-138/0 58`, four designs of 42 612 B each). In the 32-step T02 route the same
step appears as `exec-b5d69d6d76154deb9c2f20ffe5740ca2`, which **failed** with
`rfdiffusion_design: contigs is required, for example 'A1-100' or '50-80 A1-100,0'`
because that graph left `contigs` empty — an empty parameter is not a "default",
it is an error.

| do | don't |
|---|---|
| keep the target motif in the contig (`B21-213/0 58`) so the binder is built against real coordinates | pass an empty `contigs` and expect a default length; it fails before the designer starts |
| keep `design_index: 0` only if every design will be consumed as a stack | stack designs of a variable-length contig; atom counts differ and stacking fails |
| pass `design_index: k ≥ 1` when the next step is `proteinmpnn_design` on a plain 2-D structure port | feed the 4-design stack into a step that reads one structure — it fails with `… carries 4 designs … set design_index …` |
| set `checkpoint` explicitly for hotspot runs | rely on the base checkpoint (`Complex_base_ckpt.pt`) for hotspots; the operator refuses |
| treat `design_0` as one sample among four | treat it as the best or the hotspot-matched design; nothing ranks designs |
| record the job id next to each design file | merge `design_0.pdb` files from two jobs — same name, different coordinates |

Reader before: `MmcifReader`/`PdbReader` plus `structure_extract_chain` (a raw
complex is fine as well, but then the contig chain letters must match the file).
Exporter after: `export_results` with `format: pdb` (writes one file per design)
or a table exporter for the `[design, statistic]` scores of the next step.

## 10. Pitfalls

1. **Symptom:** `rfdiffusion_design: contigs is required …` on a graph that looks
   wired. **Root cause:** the parameter is empty or missing; the port gives the
   structure, not the contigs (`library/seed/src/task/step/steps/rfdiffusion_design.py:33-38`).
   **Fix:** set `contigs` explicitly, e.g. `B21-213/0 58`.
   `zh:` contigs 不是从结构推出来的，必须显式给。
2. **Symptom:** hotspot job dies before sampling with the checkpoint message.
   **Root cause:** `hotspots` non-empty and `checkpoint` empty
   (`library/seed/src/task/step/steps/rfdiffusion_design.py:94-99`).
   **Fix:** point `checkpoint` at the downloaded `Complex_beta_ckpt.pt`.
3. **Symptom:** `device: cpu` had no effect (job still used the GPU, or ran out of
   CUDA memory). **Root cause:** the module never reads `device`
   (`grep -n device` finds nothing). **Fix:** control the device through the
   checkout's hydra config or `CUDA_VISIBLE_DEVICES` on the host; do not expect
   the parameter to work.
4. **Symptom:** `the designs of one run must share an atom set` while stacking.
   **Root cause:** a variable-length contig produced different residue counts
   (`library/seed/src/task/step/steps/rfdiffusion_design.py:128-133`).
   **Fix:** use fixed lengths (`58`, not `50-80`) or select one design.
5. **Symptom:** `… carries 4 designs (dims ['design', 'atom', 'field']); set
   design_index …` when re-feeding designs. **Root cause:** the port conversion
   cannot select a design; `rfdiffusion_design` does not forward `design_index`
   to `_port_inputs.structure` (`library/seed/src/task/step/steps/rfdiffusion_design.py:202`).
   **Fix:** wire a single-design 2-D form, or use `proteinmpnn_design` (which does
   forward the index).
6. **Symptom:** the report says four designs but one file is exported.
   **Root cause:** `n_designs` counts produced designs, `design_index` only
   filters (`:313`). **Fix:** read `design_index` as well; `designs` lists what
   was kept.
7. **Symptom:** the PDB coordinates are there but residue numbering is gone.
   **Root cause:** atom labels are synthetic `atom1…atomN`; numbers live in the
   `field` table (`:124-127`). **Fix:** read `residue_number`/`chain` from the
   field columns, or use the exported PDB.
8. **Symptom:** two jobs claim different hotspot behaviour with identical contigs
   and sizes. **Root cause:** sampling is stochastic and unranked; the audit
   recorded the same `design_0.pdb` name with different MD5s across jobs
   (`T02-GLP1R-ACTIVATE-VHH/evidence/report.md` D16). **Fix:** keep job ids
   attached to designs; never mix files by name.
9. **Symptom:** `contigs … contains characters …` for a valid-looking string.
   **Root cause:** the whitelist has no `.`, `_`, `:` or `+`
   (`library/seed/src/task/step/steps/rfdiffusion_design.py:27`). **Fix:** use
   RFdiffusion's own grammar (`A1-100`, `58`, `/0`), not PDB-style residue specs.

## 11. Pre-submit checklist

- [ ] resource `rfdiffusion` reports `ok` (`scripts/check_resources.py`), and the
      checkout has `scripts/run_inference.py` and `models/Complex_beta_ckpt.pt`.
- [ ] the `rfdiffusion` environment has a CUDA-enabled torch in the interpreter
      that step 5 of §4 will pick.
- [ ] `contigs` is set, uses only the whitelisted characters, and its total length
      matches the binder length downstream steps expect.
- [ ] `num_designs × 4 × L × F` floats fit memory and `num_designs` PDBs fit disk.
- [ ] `design_index` matches the consumer: `0` for a stack, `k ≥ 1` for a port
      that reads one structure.
- [ ] hotspot runs set `checkpoint`; the report records that the designs are not
      ranked by hotspot contact.
- [ ] `timeout_seconds` covers model load plus `num_designs` designs on this host.
- [ ] the job id and the MD5s of the designs are recorded (§12), because file
      names are not unique across runs.

## 12. Evidence

Verified jobs (`docs/ops-sop/_generated/verified_usage.json`):

| job | task / step | result |
|-----|-------------|--------|
| `exec-27980eb31c28448f809b024a9a86971b` | `T01-IL7Ra` `s3` | `contigs B21-213/0 58`, `num_designs=4`, `design_0..3.pdb` 67 268 B each |
| `exec-c9724da4f1274ce9b78a0064c63be8e5` | `T02-GLP1R-ACTIVATE-VHH` `s3` | `contigs F38-138/0 58`, `num_designs=4`, `design_index=0` |
| `exec-b5d69d6d76154deb9c2f20ffe5740ca2` | `T02` 32-step route, 1/32 | **failed**: `rfdiffusion_design: contigs is required, for example 'A1-100' or '50-80 A1-100,0'` |

Artifacts (bytes and MD5 computed on disk):

- `T01-IL7Ra/results/native/rfdiffusion/e44362abd7da49a0a880f4d5dbec7a6c/design_0.pdb`
  — 67 268 B, MD5 `698990c2f3b0b7b4818fa82c358f0493`; `design_1.pdb` — 67 268 B,
  MD5 `25a3187353d1098c5895b7dbcc94bf9b`. `design_0.pdb` has 1004 `ATOM`
  records for 251 residues ($4 \times 251$) and starts with `ATOM 1 N GLY A 1`,
  consistent with `B21-213/0 58`.
- Step export `T01-IL7Ra/results/req-e964bd0a07bd3e0aabed0496/runs/20261127T111400-7d1c8315b32c/steps/02_rfdiffusion_design.json`:
  `n_designs: 4`, `design_index: 0`, four `result_files`
  (`design-1…design-4`, `design_0.pdb…design_3.pdb`, 67 268 B each,
  `n_atoms: 1004`).
- `T02-GLP1R-ACTIVATE-VHH/results/req-430f0dc2cd5c63f97cec1448/artifacts/rfdiffusion/b95ceff5ddae4e3981ad014f6b1a85b0/design_0.pdb`
  — 42 612 B, MD5 `493b52615285b8e43689d3f1a6686323`; the same contigs are
  repeated in four more request directories with the same 42 612 B size and
  different MD5s (`4113b90c…`, `c73d7091…`, `788e609e…`, `ded86098…`), which is
  the evidence for pitfall 8.
- Coverage: `<workspace>/T02-GLP1R-ACTIVATE-VHH/evidence/report.md`
  §"Review 2026-11-29 (deliverable audit)" — discrepancies D10 (artifact paths),
  D11 (missing job ids), D16 (same filename, different bytes). The T01 coverage
  index is `T01-IL7Ra/results/MANIFEST.md`.
