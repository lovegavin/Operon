---
id: proteinmpnn_design
kind: operator
title: ProteinMPNN design
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.proteinmpnn_design:ProteinMpnnDesignStep
category: Machine Learning
env: proteinmpnn
verified_jobs: [exec-27980eb31c28448f809b024a9a86971b, exec-806ada371f8343a1aeaa807ba1120a3e, exec-c9724da4f1274ce9b78a0064c63be8e5]
verified_tasks: [T01-IL7Ra, T02-GLP1R-ACTIVATE-VHH]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`proteinmpnn_design` takes one structure form (`[atom, field]`, converted to a
temporary PDB, with `design_index` selecting one design out of a stacked
`[design, atom, field]` table) or a `.pdb`/`.ent` path, runs the official
`protein_mpnn_run.py` on it, and returns a `[design, statistic]` form holding
three numbers per sampled sequence — `score`, `global_score`, `seq_recovery` —
plus the sequences themselves in `info.sequences`
(`library/seed/src/task/step/steps/proteinmpnn_design.py:402-435`). One call
yields `num_seq_per_target` sequences for the chain(s) named by `chains`
(`--pdb_path_chains`), optionally restricted to `design_ranges` (everything else
is held fixed) or pinned with `fixed_positions`. The FASTA and a `scores.csv`
are saved as native results. The operator does **not** compute the scores: it
parses them from the FASTA headers, so their definition is the runner's, and it
never ranks candidates beyond the runner's own sample order.

## 1. Identity and provenance

- kind `operator`, id `proteinmpnn_design`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.task.step.steps.proteinmpnn_design:ProteinMpnnDesignStep`.
- declaring module `library/seed/src/task/step/steps/proteinmpnn_design.py`
  (507 lines); `provider = 'operon-core'` (`:148`),
  `protocol_revision = '3.7'` (`:153`), icon `Brain` (`:168`).
- parameter sidecar `proteinmpnn_design.ProteinMpnnDesignStep.parameters.json`
  (159 lines, declared at `:149-151`); documentation sidecar
  `proteinmpnn_design.ProteinMpnnDesignStep.md` (`documentation.status = authored`).
- helper modules: `_device_common` (device resolution and CUDA probe),
  `_envpython.environment_python`, `_protein_common.proteinmpnn_layout` /
  `resolve_proteinmpnn_path` / `structure_file`, `_port_inputs`, `_native_results`.
- shipped by the `seed` library bundle; **no** shipped template route uses it
  (`grep -rln "proteinmpnn_design" library/seed/routes` returns nothing). The
  executed chains live in `T01-IL7Ra/route.json` and
  `T02-GLP1R-ACTIVATE-VHH/route.json`.
- related operators: `rfdiffusion_design` (the usual producer of the input
  backbone), `proteinmpnn_score` / `proteinmpnn_perplexity` (scoring without
  design), `proteinmpnn_tied_design` and the other `proteinmpnn_*` family members,
  `colabfold_predict` (consumer of the designed sequences).
- stale page warning: `docs/operators/proteinmpnn_design.md:5` says "(455 lines)"
  while the source now has 507; the same page records a real server execution
  (trust B, 70.372 s, `run_id 20261110T194425-2b21759a87d2`) which the current
  source is a superset of.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | `[atom, field]` (declared `numeric: True`, dims from `atom_dim`/`field_dim`, `labels: []`, no `ndim`, `library/seed/src/task/step/steps/proteinmpnn_design.py:172`); a stacked `[design, atom, field]` form is also accepted, and `design_index` picks one (`:198-202`) | none declared; the form is re-emitted to PDB and must carry `x`, `y`, `z`, `residue_number` plus the text columns `atom_name`, `resname`, `chain` (`library/seed/src/task/step/steps/_protein_common.py:194-208`) | engine form, or `FileArtifact` in `pdb`/`ent`/`cif`/`mmcif` (`library/seed/src/task/step/steps/_port_inputs.py:20`); only a `.pdb`/`.ent` path is accepted for `structure_path` (`:224-229`) | yes, exactly 1 (`inputs_arity = 1`, `:191`) | `proteinmpnn_design需要 1 个输入，请连接全部端口。` (`operon/planning/graph_compiler.py:228`) |
| out-0 | `[design, statistic]` (`:407-420`) | `design` = `design_{sample}` from the FASTA header (`:411-414`); `statistic` = `{score: 0, global_score: 1, seq_recovery: 2}` (`:415-419`) | dense `float32` (`:402-406`) | — | — |

Output `info` keys written (`library/seed/src/task/step/steps/proteinmpnn_design.py:421-434`):

| info key | type | semantics |
|----------|------|-----------|
| `missing_code` | `NaN` | marker; the table has no holes |
| `sequences` | list of strings | the designed sequences in sample order (`:423`); the only place the sequences live in the form |
| `headers` | list of strings | verbatim FASTA headers (`:424`) |
| `structure_path` | string | PDB actually used (`:425`) |
| `proteinmpnn_path` | string | resolved checkout root (`:426`) |
| `model_name`, `sampling_temp`, `seed`, `device` | scalar | provenance of the run (`:427-430`); `sampling_temp` is the string, `device` the resolved `cpu`/`cuda` |
| `design_positions` | dict | `{chain: [positions]}` that were redesigned (`:431`); empty when `chains`/`design_ranges` were not used |
| `command` | list of strings | the exact argv, including the temp paths (`:432`) |

`axis_info["design"] = ["sequences", "headers"]` (`:434`) ties the design labels to
the raw strings for downstream tools that need the sequence, not the score.

`info` keys **read** from the input form: only the ones the form→PDB conversion
needs — label-encoded `atom_name`, `resname`, `chain`, `element`, `altloc`,
`insertion_code` and numeric `x`, `y`, `z`, `occupancy`, `bfactor`,
`residue_number` (`library/seed/src/task/step/steps/_protein_common.py:194-208`).
A path input bypasses all of that.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `atom_dim` | string | `atom` | input atom axis name | no | contract dimension name (`library/seed/src/task/step/steps/proteinmpnn_design.py:172`) | contract: `需要维度 atom` |
| `field_dim` | string | `field` | input field axis name | no | contract dimension name | contract: `需要维度 field` |
| `structure_path` | string | `""` | `.pdb` or `.ent` path on the run host | no | used when the port is not wired; a wired port overwrites it (`:199-202`); the suffix check rejects everything else (`:224-229`) | `proteinmpnn_design: structure_path '{p}' is not a file` (`:219-223`); `… must be a .pdb file (ProteinMPNN needs atom names, which the PdbReader form does not carry)` (`:224-229`) |
| `proteinmpnn_path` | string | `""` | checkout root containing `protein_mpnn_run.py` | no | overrides `OPERON_PROTEINMPNN_PATH` and the resource root (`:204`, `:236-242`) | `proteinmpnn_design: proteinmpnn_path '{p}' is not a directory (set OPERON_PROTEINMPNN_PATH or the proteinmpnn_path parameter)` (`:230-235`); `… '{runner}' does not exist; point proteinmpnn_path at the official ProteinMPNN checkout` (`:238-242`) |
| `weights_path` | string | `""` | directory holding `<model_name>.pt` | no | empty → `<checkout>/vanilla_model_weights` (`:243-245`) | `proteinmpnn_design: weights '{f}' not found; set weights_path to the directory holding v_48_*.pt` (`:251-255`) |
| `model_name` | string | `v_48_020` | `v_48_002`, `v_48_010`, `v_48_020`, `v_48_030` (`:37`) | no | `--model_name` (`:320`) | `proteinmpnn_design: model_name must be one of ['v_48_002', 'v_48_010', 'v_48_020', 'v_48_030']` (`:247-250`) |
| `ca_only` | boolean | `false` | true/false | no | adds `--ca_only` (`:323-324`); requires a CA-only checkpoint under `weights_path` | none here; the runner fails (exit code branch) |
| `num_seq_per_target` | integer | `8` | 1–1000 | no | `--num_seq_per_target` (`:316`); sequences generated per call, not per input design | `proteinmpnn_design: num_seq_per_target must be at least 1` (`:256-259`) |
| `sampling_temp` | string | `"0.1"` | any string the runner parses; a space-separated list is accepted by the runner (`:73-80` of the sidecar) | no | `--sampling_temp` (`:317`); temperature of the categorical draw, see §5 | no local validation — a bad value fails inside the runner (`:358-363`) |
| `seed` | integer | `0` | ≥ 0 | no | `--seed` (`:318`); fixes the RNG so a repeat of the same inputs reproduces the same sequences | schema-level |
| `chains` | string | `""` | chain letters, e.g. `A` or `AB` (`:89-96` of the sidecar) | no | `--pdb_path_chains` (`:325-326`); **empty means the first chain by letter, not all chains** (`:270-274`) | none local; an unknown letter fails inside the runner |
| `fixed_positions` | string | `""` | `A:1-20,B:5` / `A1-20` tokens (`:40-85`) | no | everything else is designed; mutually exclusive with `design_ranges` (`:277-281`); written to a JSONL keyed by the PDB stem (`:327-340`) | `proteinmpnn_design: '{t}' is not of the form A:97-110` (`:58-60`); `… positions must start with a chain, got '{t}' …` (`:68-71`); `… '{t}' is not a position or range` (`:74-76`); `… range '{t}' ends before it starts` (`:80-82`); `… set either design_ranges or fixed_positions, not both` (`:278-281`) |
| `design_ranges` | string | `""` | same grammar as `fixed_positions` (`:105-112` of the sidecar) | no | redesigns exactly these positions and holds every other residue of every chain fixed (`:282-305`) | chain/position guards: `… design_ranges uses chain '{c}' but the structure has {chains} (residue counts: {…}); use the chain that carries the binder` (`:286-292`); `… design_ranges positions {missing} are absent from chain '{c}'` (`:295-298`) |
| `design_index` | integer | `0` | 0–100 | no | selects one design from a stacked input form before the PDB is written (`:198-202`, `library/seed/src/task/step/steps/_protein_common.py:148-174`) | `proteinmpnn_design: the structure form carries {n} designs (dims ['design', 'atom', 'field']); set design_index to choose one design before this operator reads the structure` |
| `device` | string | `auto` | `auto`, `cpu`, `cuda` | no | `auto` → `cuda` when torch or JAX sees a device (`library/seed/src/task/step/steps/_device_common.py:124-138`); `cpu` forces `CUDA_VISIBLE_DEVICES=-1` (`:343-346`); `cuda` without a GPU fails (`:262-266`) | `proteinmpnn_design: device 'cuda' requested but CUDA is not available` (`:262-266`); `proteinmpnn_design: device must be 'auto', 'cpu' or 'cuda', got {v!r}` (`library/seed/src/task/step/steps/_device_common.py:136-138`) |
| `python_executable` | string | `""` | interpreter path | no | empty → `OPERON_ENV_PROTEINMPNN` → the `proteinmpnn` environment's python → `sys.executable` (`:267`) | `_cuda_available` probes it and returns false on any failure |
| `timeout_seconds` | number | `1800` | ≥ 1 | no | wall-clock cap on the runner (`:217`, `:350-357`) | `proteinmpnn_design: protein_mpnn_run.py timed out after {t:.0f}s` (`:457-461`) |
| `output` | string | *(unset → step name)* | any new form name | no | `params.get("output", self.name)` (`:216`) | — |

## 4. Code logic step by step

1. **Port conversion** (`library/seed/src/task/step/steps/proteinmpnn_design.py:198-202`):
   `_port_inputs.structure(inputs[0], structure_path, self.name,
   design_index=int(params.get("design_index") or 0))`. Unlike
   `rfdiffusion_design`, the design index **is** forwarded, so a 4-design stack
   plus `design_index: 1` silently becomes one PDB; `design_index: 0` on a stack
   raises the `carries N designs` error.
2. **Read parameters** (`:203-217`), including the string-typed `sampling_temp`
   (never converted to float here) and `num_seq_per_target` (cast to `int`).
3. **Cheap file checks before any expensive work** (`:219-255`): the structure
   must exist and end in `.pdb`/`.ent`; the checkout must be a directory holding
   `protein_mpnn_run.py`; `weights_path` defaults to
   `<checkout>/vanilla_model_weights`; the chosen weight file must exist;
   `model_name` must be in `MODELS`.
4. **Value checks** (`:256-266`): `num_seq_per_target ≥ 1`; `device` resolved
   first by `resolve_device` and then re-checked against `("cpu","cuda")`
   (`:260-261`, always true after resolution — a dead guard); a `cuda` request is
   verified by `_cuda_available(python_executable)` (`:478-507`), which probes the
   **target interpreter** in a subprocess
   (`import torch; print('1' if torch.cuda.is_available() else '0')`, 180 s) and
   only then falls back to importing torch locally.
5. **Interpreter** (`:267`): `python_executable or environment_python("proteinmpnn")
   or sys.executable`; the helper honours `OPERON_ENV_PROTEINMPNN`, then the
   isolated environment registry, then sibling layouts, and deliberately does not
   fall back to the engine interpreter on Windows
   (`library/seed/src/task/step/steps/_envpython.py:11-45`).
6. **Chain discovery** (`:269-274`): `pdb_chains` scans `ATOM` records, takes
   column 22 as the chain id (`"_"` when blank) and columns 23-26 as the residue
   number, ignoring lines whose number is not an integer (insertion codes and
   hybrid-36 numbering are therefore invisible). With `chains` empty the operator
   picks `sorted(chain_residues)[0]` — the first chain by letter — with the code
   comment explaining that routes mean "the designed binder" and that the
   runner's default would design every chain and join the FASTA with `/`.
7. **Position grammar** (`:40-85`, `:275-276`): `design_ranges`/`fixed_positions`
   are tokenised on commas and whitespace; `A:97-110` starts a chain, `A97-110`
   is shorthand, bare `97-110` reuses the previous chain, ranges are inclusive,
   and the result is deduplicated and sorted per chain.
8. **Design-range semantics** (`:277-305`): the two knobs are mutually exclusive;
   then every named chain must exist and every named position must be present;
   finally `fixed_positions` becomes the complement — all residues of all chains
   minus the redesign set — and empty chains are dropped. That complement is what
   makes "design the CDRs only" work: the framework is pinned, not the binder.
9. **Run** (`:307-357`): a temp directory, then
   `python protein_mpnn_run.py --pdb_path … --out_folder … --num_seq_per_target N
   --sampling_temp T --seed S --path_to_model_weights … --model_name …
   --suppress_print 1`, plus `--ca_only`, `--pdb_path_chains`, and
   `--fixed_positions_jsonl` when fixed positions exist. The JSONL is keyed by
   `structure_path.stem` because the runner indexes fixed positions by
   `b['name']`, not by path (`:330-336`). `cwd` is the checkout; on `cpu`
   `CUDA_VISIBLE_DEVICES` is set to `-1` because an empty value makes some torch
   builds think every device is visible (`:342-348`).
10. **Failure classification** (`:358-381`): non-zero exit → error with the last
    800 characters; missing `seqs/<stem>.fa` → error with the last 400 characters
    of stdout; any non-finite `score`/`global_score` → error that names the real
    cause (missing N/CA/C/O backbone atoms for a designed residue).
11. **Parse and order** (`:108-142`, `:371-382`): the FASTA header is matched with
    `sample=N, score=…, global_score=…, seq_recovery=…` (`:31-35`); records whose
    header does not match are dropped silently (`:133-134`); the list is sorted by
    `sample` (`:382`), which defines the design label order.
12. **Persist** (`:384-400`): the whole runner output is copied into the step's
    `proteinmpnn` artifact directory (so `seqs/*.fa` is preserved); a
    `scores.csv` is written with header
    `design,sequence,score,global_score,seq_recovery` and one row per design;
    both files are registered as native results (`sequences` fasta, `scores` csv).
13. **Output** (`:402-435`): the three statistics become a `float32`
    `[design, statistic]` table; sequences and headers stay in `info`/`axis_info`.
14. **Export** (`:436-468`): the dict carries the argv, model, temperature, seed,
    device, counts, sequences, scores and `elapsed_seconds`; the temp directory is
    removed in `finally` (`:462-465`), so the only durable copies are the artifact
    files.

Contract disagreements worth knowing: the parameter description of `chains` says
"Empty designs on all chains" while the code uses the first chain only
(`:270-274`); `atom_dim`/`field_dim` are contract-only (the conversion hard-codes
`atom`/`field`); the declared input contract has no `ndim`, so 2-D and 3-D forms
are both accepted and the difference is only which `design_index` works.

## 5. Mathematics

ProteinMPNN itself is a graph neural network over the backbone; the operator
computes no science. The three numbers it reports come from the runner's FASTA
header and are **not** recomputed, but they have precise meanings that decide
how the table may be interpreted:

- **Per-residue log-probability.** For a designed position $i$ with native
  residue $s_i$, the model gives $p_\theta(s_i \mid \text{structure},
  s_{<i/ >i})$ after an autoregressive decode order; the runner reports
  $$\text{score} = -\frac{1}{L}\sum_{i \in \text{designed}} \log p_\theta(s_i \mid \cdot)$$
  with $L$ the number of designed residues of the selected chain. Units: nats per
  residue; lower is more probable under the model. It is **not** a probability of
  folding and not comparable across different models or lengths.
- **Global score.** The same mean taken over the whole modelled complex rather
  than the selected chain, which is why it is systematically larger in the
  verified runs (score 1.11–1.33 vs global 1.66–1.76 for T02; 1.31/1.74 for
  T01). Use it to compare runs that design different chain sets, not as a second
  independent quality signal.
- **Sequence recovery.** $\text{seq\_recovery} = \frac{1}{L}\sum_i
  \mathbb{1}[s_i = s_i^{\text{native}}]$, i.e. the fraction of designed positions
  that reproduce the input sequence. The verified binders score 0.00–0.05
  because the input backbone came from RFdiffusion, whose PDB carries a
  placeholder poly-glycine sequence — recovery against a placeholder measures
  nothing about design quality and must not be reported as "identity to a
  natural antibody".
- **Sampling.** Each position is drawn from a categorical distribution over the
  20 residues with probabilities $p_j \propto \exp(z_j / T)$, where $T$ is
  `sampling_temp` and $z_j$ the model logits for residue $j$. Consequences:
  $T \to 0$ collapses towards the arg-max (low diversity, effectively greedy),
  larger $T$ flattens the distribution and raises diversity at the cost of score.
  Near-ties in $z$ are resolved by the RNG draw, so two runs with the same
  structure and $T$ but different `seed` give different sequences — the verified
  T01 eight-sequence set came from four calls with seeds 7/14/21/28, two
  sequences each, not from one call with `num_seq_per_target=8`. The operator
  passes $T$ through as a string and validates nothing, so an unparsable $T$
  fails inside the runner.
- **One design, several sequences.** `num_seq_per_target = N` samples $N$
  independent sequences for **one** input structure; the number of input designs
  is decided by `design_index` on the port, so a 4-design stack with
  `design_index: 1` and $N=2$ yields 2 sequences, not 8. Design labels are
  `design_{sample}` with `sample` restarting at 1 in each call (`:411-414`), so
  labels from two calls collide and must be joined by sequence or by job id.
- **Guards.** $N \ge 1$ (`:256-259`); $L$ comes from the PDB; a non-finite score
  is an error, not a NaN row (`:372-381`); records with an unrecognised header
  are dropped without a count (`:133-134`), which is the one silent filter in the
  parser.

## 6. Boundaries and failure modes

Preconditions:

| precondition | why | consequence if violated |
|--------------|-----|-------------------------|
| a ProteinMPNN checkout with `protein_mpnn_run.py` and the `v_48_*.pt` weights | the operator only shells out | resource/path error before any compute |
| a `.pdb`/`.ent` structure with N, CA, C, O for every designed residue | the model needs backbone atoms | non-finite scores → loud error (`:372-381`) |
| the designed chain letters exist in the PDB | `--pdb_path_chains` is passed verbatim | runner fails, exit-code error |
| `design_ranges`/`fixed_positions` chains and positions exist | validated locally | local error listing the real chains and residue counts |
| `design_ranges` xor `fixed_positions` | the two define opposite halves of the same set | local error |
| a torch build on the chosen interpreter (CPU is enough) | inference | runner failure; `device: cuda` without CUDA is refused up front |

Verbatim errors (all prefixed with the operator id):

| error (verbatim) | trigger | line |
|------------------|---------|------|
| `proteinmpnn_design: structure_path '{p}' is not a file` | path given and absent | `library/seed/src/task/step/steps/proteinmpnn_design.py:219-223` |
| `proteinmpnn_design: structure_path must be a .pdb file (ProteinMPNN needs atom names, which the PdbReader form does not carry)` | suffix not `.pdb`/`.ent` | `:224-229` |
| `proteinmpnn_design: proteinmpnn_path '{p}' is not a directory (set OPERON_PROTEINMPNN_PATH or the proteinmpnn_path parameter)` | checkout missing | `:230-235` |
| `proteinmpnn_design: '{runner}' does not exist; point proteinmpnn_path at the official ProteinMPNN checkout` | no `protein_mpnn_run.py` | `:238-242` |
| `proteinmpnn_design: model_name must be one of ['v_48_002', 'v_48_010', 'v_48_020', 'v_48_030']` | unknown model | `:247-250` |
| `proteinmpnn_design: weights '{f}' not found; set weights_path to the directory holding v_48_*.pt` | weight file absent | `:251-255` |
| `proteinmpnn_design: num_seq_per_target must be at least 1` | `N < 1` | `:256-259` |
| `proteinmpnn_design: device 'cuda' requested but CUDA is not available` | no GPU visible to the chosen interpreter | `:262-266` |
| `proteinmpnn_design: set either design_ranges or fixed_positions, not both` | both set | `:278-281` |
| `proteinmpnn_design: design_ranges uses chain '{c}' but the structure has {chains} (residue counts: {…}); use the chain that carries the binder` | unknown chain | `:286-292` |
| `proteinmpnn_design: design_ranges positions {missing} are absent from chain '{c}'` | unknown residue number | `:295-298` |
| `proteinmpnn_design: no ATOM records in '{path}'` | structure has no `ATOM` lines | `:104` |
| `proteinmpnn_design: '{t}' is not of the form A:97-110` | malformed `A:` token | `:58-60` |
| `proteinmpnn_design: positions must start with a chain, got '{t}' (expected 'A:97-110' or 'A97-110')` | bare position without a chain | `:68-71` |
| `proteinmpnn_design: '{t}' is not a position or range` | non-numeric token | `:74-76` |
| `proteinmpnn_design: range '{t}' ends before it starts` | `end < start` | `:80-82` |
| `proteinmpnn_design: protein_mpnn_run.py failed with exit code {rc}: {tail}` | runner failure, last 800 chars | `:358-363` |
| `proteinmpnn_design: the runner produced no '{path}' (stdout tail: {tail})` | FASTA missing | `:365-370` |
| `proteinmpnn_design: the official runner returned non-finite scores; check that the PDB carries N, CA, C and O backbone atoms for every designed residue` | NaN/Inf score or global score | `:372-381` |
| `proteinmpnn_design: no generated designs found in '{path}'` | FASTA has no parsable record | `:124-127` |
| `proteinmpnn_design: protein_mpnn_run.py timed out after {t:.0f}s` | `timeout_seconds` exceeded | `:457-461` |
| `proteinmpnn_design: the structure form carries {n} designs (dims ['design', 'atom', 'field']); set design_index to choose one design before this operator reads the structure` | stack fed with `design_index: 0` | `library/seed/src/task/step/steps/_protein_common.py:156-160` |

Silent-wrong cases (**SILENT**):

| symptom | mechanism | line |
|---------|-----------|------|
| `chains: ""` designs only the first chain although the sidecar says "all chains" | code uses `sorted(chain_residues)[0]` | `:270-274` |
| sequences arrive without their scores | FASTA records whose header does not match `_HEADER` are dropped silently | `:133-134` |
| the same `design_1` label appears in two calls | `sample` restarts per call | `:411-414` |
| recovery looks like "0 % identity to the natural sequence" | the input PDB's sequence is an RFdiffusion poly-glycine placeholder | §12 |
| a 4-design stack silently becomes design 1 | `design_index` default is `0`, but a port with `design_index: 1` is silently selected | `:198-202` |
| `device: cpu` slows down but does not change results | `CUDA_VISIBLE_DEVICES=-1`, same model, different numerics possible | `:343-346` |

## 7. Complexity and resources

- Let $D$ = number of sampled sequences (here `num_seq_per_target = N`),
  $L$ = designed residues, $C$ = chains in the PDB, $A$ = atoms.
- Output: one PDB copy ($A$ lines), one FASTA with $N$ records, one
  `scores.csv` with $N$ rows, and a `[N, 3]` float table. The form itself is tiny;
  the artifacts dominate.
- Runtime: one model load plus $N$ autoregressive decodes of length $L$; roughly
  linear in $N$ and $L$, dominated by the GPU forward pass. The verified T01 call
  ($N = 2$, $L = 58$) produced 2 sequences in one step; the catalog page records
  70.372 s for a server execution of a comparable call
  (`docs/operators/proteinmpnn_design.md:54`). `elapsed_seconds` is exported
  (`:450`), so the runtime is in the step report, unlike the designer.
- Memory: the model is a few MB of weights; the expensive part is the $A$-atom
  graph, which for 1 000 atoms is trivial on CPU. The operator itself allocates
  only the `[N, 3]` table.
- Port cap: 20 inputs max (`operon/planning/graph_models.py:67`), this step
  declares 1.
- Host cost: one temp directory per call (removed in `finally`), plus the copied
  runner output in the task directory.

## 8. Environment, dependencies, external resources

- environment: `proteinmpnn` (descriptor `resources.environment`), mapped in
  `library/seed/operon/environment_assignments.json` (e.g. line 809). The
  subprocess interpreter is resolved independently of the step process
  (`:267`): `python_executable` → `OPERON_ENV_PROTEINMPNN` → the isolated
  `proteinmpnn` environment → `sys.executable`.
- declared dependencies: `numpy>=1.24`; `dependency_imports: []`. torch belongs
  to the ProteinMPNN environment, not to the operator.
- external resource `proteinmpnn` (`library/seed/src/task/step/steps/resources.json`,
  entry starting at line 12): kind `code+weights`, required files
  `protein_mpnn_run.py` and `vanilla_model_weights/v_48_020.pt`, env var
  `OPERON_PROTEINMPNN_PATH`, default root
  `~/.local/share/operon/resources/proteinmpnn`, `link_unit: tree`, shared with
  the `esm3` environment. The manifest pins `protein_mpnn_run.py`
  (29 312 B, sha256 `61f2c519a7f73fa12da9eb90da97b97ec2f8d5f31d42605639c7600cbd321cbe`)
  and downloads the weights from the project's mirrors.
- prepare commands: `operon_resource_download('proteinmpnn')` (MCP) or the
  Resource panel, or `operon_resource_link(name='proteinmpnn', source=…)` to reuse
  an existing checkout; verify with `python scripts/check_resources.py`
  (`docs/large_resources.md:93-105`); then
  `operon_environments_prepare(names=["proteinmpnn"])` so the isolated interpreter
  has torch.
- GPU: optional. `device: auto` uses CUDA when the chosen interpreter sees it;
  `cpu` is fully supported and is what the operator forces for `device: cpu`
  (`:343-346`). On a GPU-less host leave `device: auto` or `cpu`; requesting
  `cuda` fails loudly rather than silently falling back.
- degradation: CPU is the only degradation; missing checkout, weights or a
  non-finite score are hard errors. There is no cached or heuristic fallback.

## 9. Recommended usage (verified recipes)

Canonical graph, mirroring the executed T01/T02 chains:

```yaml
sources:
  backbones:
    path: input/designs          # 4-design stack from rfdiffusion_design
    reader: PdbReader
steps:
  - name: sequences
    operator: proteinmpnn_design
    inputs: [backbones]
    params:
      design_index: 1            # pick design 1 out of the stacked input
      num_seq_per_target: 2
      sampling_temp: "0.1"
      chains: A                  # design the binder chain only
  - name: export_results
    inputs: [sequences]
    params: {format: csv, filename: proteinmpnn_scores}
```

Proving jobs: `exec-27980eb31c28448f809b024a9a86971b` (`T01-IL7Ra` step `s4`,
2 sequences for design 1, `T=0.1`), `exec-806ada371f8343a1aeaa807ba1120a3e`
(4 designs × 2 sequences with seeds 7/14/21/28, 8 rows, `scores.csv` written) and
`exec-c9724da4f1274ce9b78a0064c63be8e5` (`T02-GLP1R-ACTIVATE-VHH` step `s4`, 4
designs × 2 sequences at `T=0.1`). The only 32/32-complete route-faithful run is
`exec-dd4cf9f7d1b14c8795b187da588db2fb` (T02-21), which includes this step; its
numbers were never folded into the report (audit D11).

| do | don't |
|---|---|
| pass `design_index` when the input is a design stack (`design_index: 1`) | leave it at `0` on a 4-design stack — it fails with `carries 4 designs` |
| set `chains: A` (or the binder letter) explicitly | rely on the empty default when the PDB has several chains; it takes the first chain by letter, not all |
| use `design_ranges: A:97-110` to redesign CDRs and keep the framework | set both `design_ranges` and `fixed_positions` |
| copy the exported `scores.csv` numbers into reports | recompute "log probability" from the sequence; the operator never recomputes it |
| quote recovery only against a real native sequence | quote 0.03 recovery as bad design; the backbone sequence is a poly-glycine placeholder |
| keep `seed` in the record | compare sequences across seeds as if the run were deterministic |
| treat each call's `design_N` labels as unique | join two calls by label; `sample` restarts at 1 |

Reader before: `PdbReader` (or the design stack produced by
`rfdiffusion_design`); the port needs atom names, so do not build a CA-only form
by hand. Exporter after: `export_results` with `format: fasta` for the sequences,
or `format: csv` for the `[design, statistic]` table; downstream sequence steps
want the FASTA re-read through `FastaReader` to obtain `[sequence, position]`.

## 10. Pitfalls

1. **Symptom:** `the structure form carries 4 designs … set design_index`.
   **Root cause:** the stacked output of `rfdiffusion_design` was wired without a
   selection (`library/seed/src/task/step/steps/_protein_common.py:156-160`).
   **Fix:** set `design_index: k ≥ 1`; step 1 of §4 forwards it to the port.
   `zh:` 上游是叠加的设计表，必须给 design_index。
2. **Symptom:** only the binder chain is designed although the sidecar promised
   "all chains". **Root cause:** empty `chains` means `sorted(chain_residues)[0]`
   (`library/seed/src/task/step/steps/proteinmpnn_design.py:270-274`).
   **Fix:** pass the letters explicitly, e.g. `chains: AB`.
3. **Symptom:** `design_ranges positions [12] are absent from chain 'A'`.
   **Root cause:** the JSONL/PDB numbering uses PDB residue numbers, not
   0-based indices (`:293-298`). **Fix:** use `residue_number` from the PDB, and
   note that insertion-coded positions are invisible to `pdb_chains` (`:96-99`).
4. **Symptom:** `non-finite scores ... N, CA, C and O`. **Root cause:** the PDB
   lacks backbone atoms for a designed residue — e.g. a CA-only trace or a
   structure cropped mid-residue (`:372-381`). **Fix:** supply a full-backbone
   PDB, or design only the complete residues.
5. **Symptom:** two calls produce `design_1` twice and a downstream join mixes
   them. **Root cause:** the label is `design_{sample}` and `sample` restarts at
   1 per call (`:411-414`). **Fix:** prefix with the job id or join by sequence.
6. **Symptom:** recovery ≈ 0 and the report claims "no natural-sequence
   similarity". **Root cause:** the input is an RFdiffusion backbone whose
   sequence is a poly-glycine placeholder. **Fix:** compare against a real
   reference only after `colabfold_predict`, or drop the metric.
7. **Symptom:** `proteinmpnn_design: device 'cuda' requested but CUDA is not
   available`. **Root cause:** the probe checks the interpreter chosen in step 5,
   not the step process (`:478-507`). **Fix:** point `python_executable` at the
   environment's python, or use `device: cpu`.
8. **Symptom:** the FASTA has fewer records than `num_seq_per_target` without an
   error. **Root cause:** records whose header does not match `_HEADER` are
   dropped (`:133-134`). **Fix:** inspect `seqs/*.fa` in the artifact directory;
   a truncated or interleaved header signals a runner-side failure.
9. **Symptom:** `proteinmpnn_path … is not a directory` although the resource is
   installed. **Root cause:** `proteinmpnn_layout` looks for
   `<root>/protein_mpnn_run.py` and then `<root>/ProteinMPNN/protein_mpnn_run.py`
   (`library/seed/src/task/step/steps/_protein_common.py:377-391`).
   **Fix:** point `proteinmpnn_path` at the directory that actually contains
   `protein_mpnn_run.py`.
10. **Symptom:** `--ca_only` runs but the scores are nonsense. **Root cause:** the
    CA-only check needs `ca_model_weights/`; the operator's weight check still
    expects `<weights_path>/<model_name>.pt` (`:243-255`). **Fix:** set
    `weights_path: <checkout>/ca_model_weights`.

## 11. Pre-submit checklist

- [ ] resource `proteinmpnn` reports `ok`, and the weight file
      `<weights_path>/<model_name>.pt` exists.
- [ ] the structure port carries a full-backbone PDB (or a design stack plus
      `design_index`).
- [ ] `chains` is explicit; `design_ranges` xor `fixed_positions`; positions are
      PDB residue numbers of chains that exist.
- [ ] `num_seq_per_target`, `sampling_temp` and `seed` are recorded in the route
      parameters (they define the sequences).
- [ ] `device` is `auto`/`cpu` on a GPU-less host; `cuda` only where the chosen
      interpreter sees a GPU.
- [ ] `timeout_seconds` covers model load plus `num_seq_per_target` decodes.
- [ ] the report quotes `score`/`global_score`/`seq_recovery` from the exported
      `scores.csv`, together with the model, temperature and seed.
- [ ] the job id is recorded next to the FASTA, because `design_N` labels repeat
      across calls.

## 12. Evidence

Verified jobs (`docs/ops-sop/_generated/verified_usage.json`):

| job | task / step | result |
|-----|-------------|--------|
| `exec-27980eb31c28448f809b024a9a86971b` | `T01-IL7Ra` `s4` | 2 sequences for design 1, `num_seq_per_target=2`, `T=0.1` |
| `exec-806ada371f8343a1aeaa807ba1120a3e` | `T01-IL7Ra` `s4` | 4 designs × 2 sequences (seeds 7/14/21/28), 8 rows, `scores.csv` written |
| `exec-c9724da4f1274ce9b78a0064c63be8e5` | `T02-GLP1R-ACTIVATE-VHH` `s4` | 4 designs × 2 sequences, `T=0.1` |
| `exec-dd4cf9f7d1b14c8795b187da588db2fb` | `T02-21` 32-step route | 32/32 complete; the only route-faithful run (audit D11) |

Artifacts on disk:

- `T01-IL7Ra/results/native/proteinmpnn/6cbee49af75344e2a80a704b619adfd8/` contains
  `scores.csv` (229 B, MD5 `616d318719958fd5186508800b013db4`) and
  `seqs/structure.fa` (461 B) — the FASTA is named after the **PDB stem**
  (`structure.fa`), not after the design. `scores.csv` header is exactly
  `design,sequence,score,global_score,seq_recovery`, two rows:
  `design_1,KVFKDSLKDGPDRSLDEVVIRLPGVEITISTDTYKGETWKSIQVQPIVTLEDIEEALK,1.3135,1.7372,0.0517`
  and
  `design_2,KVFFDELKTSEDRSLKEVTIELPGIKITITIDSYKGEKVYSLQVEPILTLEDVEKLKR,1.3009,1.7387,0.0345` —
  i.e. `num_seq_per_target=2` gives two rows labelled 1 and 2, four decimals.
- `T02-GLP1R-ACTIVATE-VHH/results/req-430f0dc2cd5c63f97cec1448/artifacts/proteinmpnn/6afa3becc8194c349aad30b12aa002b2/scores.csv`
  (229 B, MD5 `f7efbade0f4cfcec13e57a8d1f6e0c41`); all T02 `scores.csv` files are
  223–433 B, and the T02 report records 8 rows with `score` 1.1141–1.3338,
  `global_score` 1.6580–1.7588, `seq_recovery` 0.0000–0.0172.
- Sequence FASTA naming and count: `T02-GLP1R-ACTIVATE-VHH` `t02_seqs_d0..d3.fa`
  each hold 3 records (a poly-G placeholder plus 2 designs) — the placeholder is
  the RFdiffusion sequence, which explains the near-zero recovery (audit D13).
- Coverage: `<workspace>/T02-GLP1R-ACTIVATE-VHH/evidence/report.md`
  §"Review 2026-11-29 (deliverable audit)" — D11 (missing job ids, including
  `exec-dd4cf9f7d1b14c8795b187da588db2fb`), D13 (FASTA record counts), D5/D14
  (parameter renamed `binder_chain` → `binder_chains` between route and
  execution, unrelated to this operator but part of the same graph).
