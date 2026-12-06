---
id: structure_extract_chain
kind: operator
title: Extract chains into a standalone PDB file
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.structure_extract_chain:StructureExtractChainStep
category: Structure
env: core
verified_verdict: full
sop_version: 1
verified_jobs: [exec-27980eb31c28448f809b024a9a86971b, exec-c9724da4f1274ce9b78a0064c63be8e5]
verified_tasks: [T01-IL7Ra, T02-GLP1R-ACTIVATE-VHH]
updated: 2026-11-29
---

# structure_extract_chain — extract chains into a standalone PDB file

## 0. Contract in one paragraph

`structure_extract_chain` consumes exactly one 2-D structure form (one row per atom,
fields in columns), keeps the rows whose chain identifier is in the requested chain
set, writes those atoms to a fresh TER-separated PDB file named by `filename` inside
the step output directory, re-reads that file with the PDB reader, and publishes the
re-read form as its single output while registering the PDB as a downloadable result
file. It never changes coordinates: the file is the contract, and everything
downstream sees what the file says, including single-character chain identifiers and
coordinates rounded to 1e-3 Å. Selection is all-or-nothing: if no atom belongs to the
requested chains the step raises, naming the chains the input actually carries.

## 1. Identity and provenance

| field | value |
| --- | --- |
| operator id | `structure_extract_chain` |
| kind | operator (Step, SDK protocol v3) |
| entry point | `src.task.step.steps.structure_extract_chain:StructureExtractChainStep` |
| version | `1.0.0` |
| code_sha | `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533` |
| category | `Structure` |
| environment | `core` |
| canonical source | `src/task/step/steps/structure_extract_chain.py` (164 lines) |
| descriptor | `docs/ops-sop/_generated/descriptors/structure_extract_chain.json` |
| inputs arity | `1` (`inputs_arity: 1`, source line 77) |

The registered copy under `docs/ops-sop/_generated/sources/structure_extract_chain.py`
is byte-identical to `src/task/step/steps/structure_extract_chain.py`; every citation
below uses the canonical repository path and its line numbers.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 | `["atom", "field"]` (parameterised by `atom_dim`, `field_dim`) | open: reader-supplied, commonly `atom: auto`, `field: builtin` | 2-D numeric form, one row per atom, columns resolved by name (`x`/`Cartn_x`, `chain`, `residue_number`, `atom_name`, `resname`, `element`, `altloc`, `insertion_code`) | yes (arity is 1) | a missing input fails preparation; the node exposes one input handle, so wiring a second edge is rejected by the canvas: `连线端口不存在。` (observed in the T03 session) |
| `out` | `["atom", "field"]` from the re-read PDB | builtin (the PDB reader emits `atom: auto`, `field: builtin`) | 2-D numeric form re-read from the written file | produced | — |

Output metadata (descriptor `contracts.outputs[0]`: `ndim 2`, `info_open true`,
`axis_info_open true`) is open, so the labels of the returned form are whatever the
reader produced for the written file, not labels copied from the input.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `chains` | `src/task/step/steps/structure_extract_chain.py:156` | no | the requested chain list `wanted` (list of strings, in request order) |
| `path` | `src/task/step/steps/structure_extract_chain.py:156` | no | absolute path of the PDB file written |
| `n_atoms` | `src/task/step/steps/structure_extract_chain.py:156` | no | number of atom records written |

The returned form starts as the PDB reader's form, so it also carries whatever info
that reader wrote; `info.update` only adds the three keys above
(`src/task/step/steps/structure_extract_chain.py:155-156`).

## 3. Parameters

Every parameter is optional at the schema level (`parameters_schema.required` is
empty); the "required" column below means "required for a meaningful result", and the
code path that enforces it is cited.

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `atom_dim` | string | `"atom"` | any axis name matching the input | no | name of axis 0 of the input and of the re-read output | `structure_extract_chain: a structure form with dims [{atom_dim}, {field_dim}] is required` (`:102`) |
| `field_dim` | string | `"field"` | any axis name matching the input | no | name of axis 1; all column lookups go through this axis | same as above (`:102`) |
| `output` | string | `"output"` | any context key | no | context key that receives the returned form (`ctx[output]`) | none — a colliding key silently overwrites |
| `filename` | string | `"chain.pdb"` | `^[A-Za-z0-9._-]+\.pdb$` (descriptor pattern); the code only checks the suffix | no | file name inside the step output directory | `structure_extract_chain: filename must be a plain .pdb name` (`:89`) |
| `chains` | string | `""` | comma/space separated chain ids | no (falls back to `chain`, then `"A"`) | the chains to keep | `structure_extract_chain: chains must name at least one chain` (`:99`) if the resolved list is empty |
| `chain` | string | `""` | one chain id | no | singular alias, used only when `chains` is empty | — |
| `include_hetatm` | boolean | `false` | `true` / `false` | no | keep hetero atoms instead of dropping them (`:132-135`) | `structure_extract_chain: the selected chains contain no polymer atoms` (`:137`) when filtering removes everything |

### chains / chain

Chain resolution is a three-level fallback executed in order
(`src/task/step/steps/structure_extract_chain.py:92-99`): `chains` if it splits into
at least one token, else `chain`, else the literal `"A"`. The fallback means a graph
that sets neither parameter silently extracts chain A; it also means that setting
`chain: "B"` while leaving `chains: ""` works, but setting `chains: " "` also works
because the split yields no token and the next fallback runs. Only a resolved empty
list raises.

### include_hetatm

`false` drops every row the input marks as hetero — either a `group_pdb`/`record`
column starting with `HET`, or (when that column is absent) a residue name in the
solvent set used by `hetero_rows`
(`src/task/step/steps/structure_convert_format.py:61-71`). `true` keeps them and the
writer emits `HETATM` records for rows that are hetero or whose residue name is in
`HOH, WAT, DOD, SO4, GOL, EDO, LIG, ACT, MSE`
(`src/task/step/steps/structure_extract_chain.py:146-147`).

## 4. Code logic (step by step)

1. **Selection helper.** `selected_indices` (`src/task/step/steps/structure_extract_chain.py:30-44`)
   maps chain values to indices with a set-membership test and raises with the sorted
   set of chain labels actually present when nothing matches.
2. **File name guard** (`:88-89`): the requested name must end in `.pdb`; the error is
   raised before any form work, so a bad name fails even with a valid input.
3. **Chain precedence** (`:92-96`) then the empty guard (`:98-99`).
4. **Form shape guard** (`:100-102`): the input must exist and its dims must be exactly
   `[atom_dim, field_dim]`.
5. **Column resolution.** `_labels` builds a lower-cased label→column map (`:103`), and
   coordinates are looked up as `x` or `Cartn_x` (`:104-106` iterates `('x','y','z')`
   and accepts `cartn_{axis}` as the alternative spelling). The chain column may be
   `chain`, `label_asym_id` or `auth_asym_id`; without any of them the step refuses to
   guess (`:107-113`).
6. **Coordinates and finite check** (`:115-121`): the three columns are stacked into a
   float64 `(N, 3)` array and any NaN/inf aborts the run.
7. **Optional annotation columns** (`:122-131`): `resname` defaults to `UNK`,
   `residue_number` to `1..N`, `atom_name` to `C`, `element`/`altloc`/`insertion_code`
   to the empty string.
8. **Hetero policy** (`:132-137`): as described in §3; the second emptiness check is
   what protects `include_hetatm: false` runs on all-water selections.
9. **Record assembly** (`:138-151`): rows are emitted in input order, a `TER` record is
   inserted whenever the chain changes, serial numbers are renumbered from 1, occupancy
   is fixed at 1.00 and B-factor at 0.00, and the last record is `END`.
10. **Publication** (`:152-160`): the text is written ASCII with `errors="replace"` into
    `output_directory(ctx, 'structure_extract_chain')`, re-read with
    `read_source(path, ['atom','field'], {'atom':'auto','field':'builtin'})`, decorated
    with `chains`/`path`/`n_atoms`, registered via `result_file('structure', path, 'pdb', ...)`
    and `remember_native`, then stored under `output`.

**Missing-value policy.** Absent annotation columns are synthesised rather than
propagated: every atom becomes residue `UNK` at a distinct number when `resname` or
`residue_number` is missing, which yields a chemically meaningless but readable PDB.
Absent coordinates or an absent chain column are hard failures.

## 5. Mathematics

There is no numerical transform of the coordinates: the operator is a pure
selection-and-serialisation step. The quantitative facts worth writing down are the
selection predicate, the record encoding, and what that encoding loses.

**Selection predicate.** With `W` the requested chain set, `H_i` the hetero flag of
row *i* and `h` = `include_hetatm`:

```
keep(i) = (chain_i ∈ W) ∧ (h ∨ ¬H_i)
```

Coordinates are copied unchanged, so for every kept row the triple `(x_i, y_i, z_i)`
in the output equals the input triple.

**Record encoding.** Each kept atom becomes one fixed-column PDB `ATOM`/`HETATM`
record (`src/task/step/steps/structure_convert_format.py:134-146`):

| quantity | format | loss |
| --- | --- | --- |
| coordinates | `%8.3f` | rounded to 0.001 Å |
| occupancy / B-factor | `%6.2f`, constants 1.00 / 0.00 | original values discarded |
| chain id | first character only, `A` when blank | multi-character ids collapse (`AA` → `A`) |
| residue number | `int(number) % 10000` | numbers ≥ 10000 wrap |
| atom name | 4 characters, one leading space for short names | names > 4 characters truncate |
| element | 2 characters, derived from the atom name when the element column is blank (`structure_convert_format.py:126-131`) | wrong for e.g. `CA` (calcium vs C-alpha) |
| serial | renumbered 1..N | original numbering discarded |

**Assumptions.** The input carries Cartesian coordinates in Ångström (the reader's
convention) and one row per atom; alternate locations are copied as separate rows with
their `altloc` character and are *not* filtered, so a structure with `A`/`B` altlocs
yields duplicated atoms. Insertion codes are copied only as one character.

**Guards.** Non-finite coordinates abort (`:120-121`); an empty selection after the
hetero filter aborts (`:136-137`); a non-`.pdb` file name aborts (`:88-89`).

**Interpretation.** Downstream operators see a structure whose atom count equals
`n_atoms`, whose chain labels are the requested ones truncated to one character, and
whose coordinates differ from the input by at most 0.0005 Å per axis. Any derived
metric (RMSD, distances) inherits that rounding, which is far below the 0.01 Å
resolution at which these metrics are interpreted.

## 6. Boundaries and failure modes

| precondition | why it is required | enforced at |
| --- | --- | --- |
| exactly one input form | arity is 1; a second edge has no handle | canvas / engine (`inputs_arity: 1`) |
| input is 2-D with dims `[atom_dim, field_dim]` | every lookup is by axis name | `src/task/step/steps/structure_extract_chain.py:100-102` |
| `x`/`y`/`z` (or `Cartn_*`) columns exist | coordinates are mandatory | `:104-106` |
| a chain column exists (`chain`, `label_asym_id`, `auth_asym_id`) | selection is by chain | `:107-113` |
| at least one atom carries a requested chain | an empty file would be meaningless | `:40-43` |
| at least one atom survives the hetero filter | same | `:136-137` |
| coordinates are finite | the writer would emit `nan` | `:120-121` |
| `filename` ends in `.pdb` | the re-reader dispatches on the suffix | `:88-89` |

| verbatim error | condition |
| --- | --- |
| `structure_extract_chain: no atoms belong to chains {wanted}; the input carries {available}` | no row matches the requested chains (`:40-43`) |
| `structure_extract_chain: filename must be a plain .pdb name` | `filename` does not end in `.pdb` (`:89`) |
| `structure_extract_chain: chains must name at least one chain` | both `chains` and `chain` resolve to an empty token list (`:99`) |
| `structure_extract_chain: a structure form with dims [{atom_dim}, {field_dim}] is required` | missing input or wrong dims (`:102`) |
| `structure_extract_chain: the input has no '{axis}' or 'Cartn_{axis}' column` | missing coordinate column (`:106`) |
| `structure_extract_chain: the structure input has no chain column (chain, label_asym_id or auth_asym_id); load the file with the PDB reader or run structure_convert_format first` | no chain column at all (`:109-113`) |
| `structure_extract_chain: coordinates contain NaN/inf` | non-finite coordinate (`:121`) |
| `structure_extract_chain: the selected chains contain no polymer atoms` | hetero filter emptied the selection (`:137`) |

**SILENT** — the following produce a wrong-looking but non-failing result:

* **SILENT** chain ids longer than one character are truncated on write
  (`src/task/step/steps/structure_convert_format.py:143`), so an extraction of chain
  `AA` returns chain `A`.
* **SILENT** residue numbers ≥ 10000 wrap to `number % 10000`
  (`src/task/step/steps/structure_convert_format.py:143`).
* **SILENT** duplicate altlocs are kept as separate atoms, inflating `n_atoms` relative
  to the residue count.
* **SILENT** occupancy/B-factor are reset to 1.00/0.00, so a later B-factor comparison
  against the original file is meaningless.

## 7. Complexity and resources

Time is linear in the number of atoms *N* and the number of columns *F*: one pass to
build the mask (`src/task/step/steps/structure_extract_chain.py:115-135`), one pass to
format the records (`:140-151`), plus one reader pass over the new file (`:155`).
That is `O(N·F)` for the numeric work and `O(N)` for string formatting.

Space is `O(N)` for the stacked coordinate array, the annotation lists, and the joined
file text — the whole PDB is materialised as one Python string before writing
(`:154`), so peak memory is roughly the file size plus the form size.

Practical limits: a 20 000-atom complex formats in well under a second on the shared
runtime; the step never parallelises and never spills. Port count is 1 (limit 20), so
the operator cannot merge several structures — use a multi-input operator such as
`structure_align` or an explicit design-stack builder for that.

## 8. Environment, dependencies, resources

* **Environment**: `core` — the shared application runtime (`library/seed/operon/environments.json`,
  key `core`, `shared: true`). No preparation is needed; it is the interpreter that
  already runs the engine.
* **Python packages**: only `numpy` (`numpy>=1.26` in the `core` environment) plus the
  application's own `src.core` / `src.reader` modules
  (`src/task/step/steps/structure_extract_chain.py:3-19`). No third-party structural
  library is imported.
* **External binaries / resources**: none. Nothing is downloaded, and no GPU is used
  (`resources.supports_cuda` is not claimed).
* **Writes**: one PDB file under the step output directory
  (`output_directory(ctx, 'structure_extract_chain')`, `:152`), registered as result
  file role `structure`.
* **Degradation**: if the environment were misconfigured the step would fail at import
  time with an engine-level error, not with an operator message; there is no partial
  mode.

## 9. Recommended usage (verified recipes)

Canonical fragment (schema version 2, as accepted by `operon_submit` /
`operon_graph_import`):

```json
{
  "schema_version": 2,
  "name": "extract target chain from a complex",
  "base_dir": "examples/quickstart",
  "nodes": [
    {
      "id": "complex",
      "kind": "source",
      "title": "complex structure",
      "source": {"reader": "PdbReader", "path": "data/complex.pdb",
                 "dims": ["atom", "field"], "labels": {"atom": "auto", "field": "builtin"}}
    },
    {
      "id": "target",
      "kind": "operator",
      "operator": "structure_extract_chain",
      "title": "target chain",
      "params": {"atom_dim": "atom", "field_dim": "field",
                 "chains": "B", "include_hetatm": false,
                 "filename": "target_B.pdb", "output": "target"}
    }
  ],
  "edges": [
    {"id": "complex-target", "source": "complex", "target": "target",
     "targetHandle": "in-0", "sourceHandle": "out"}
  ]
}
```

| do | don't |
| --- | --- |
| pass a `filename` that ends in `.pdb` | reuse one name for two nodes in the same step — each node writes into its own directory, so the name only matters when you download the file |
| set `chains` explicitly and read it back from `info.chains` | rely on the `"A"` fallback in a graph that also feeds a whole complex |
| keep `include_hetatm: false` for metrics that assume polymer atoms | set it to `true` before an RMSD/TM step — waters and ligands then count as atoms |
| feed the *output form* downstream | re-read the PDB path from `info.path` in a later node — on a remote host that path is not local |

**Proving job**: `exec-c9724da4f1274ce9b78a0064c63be8e5` (T02, GLP-1R epitope, chain F
residues 38-138). Second instance: `exec-27980eb31c28448f809b024a9a86971b` (T01, IL-7Rα
chain B, 193 residues / 772 atoms → `target_B.pdb`, 121 348 bytes).
Preceding reader: `PdbReader` (labels `atom: auto`, `field: builtin`). Following
consumers: any structure operator, in particular `structure_rmsd`,
`structure_tm_score`, `structure_interface_core`.

## 10. Pitfalls

1. **The output is what the file says, not what the input said.** Symptom: chain `AA`
   comes back as `A`, residue 10005 comes back as 5. Root cause:
   `src/task/step/steps/structure_convert_format.py:143` writes one character for the
   chain and `number % 10000`. Fix: keep identifiers inside the PDB field limits.
2. **Silent all-water selection.** Symptom: the step raises
   `the selected chains contain no polymer atoms` on a structure that clearly has the
   chain. Root cause: the input marks those residues as `HETATM` (for example a peptide
   built as a ligand) and `include_hetatm` is `false`
   (`src/task/step/steps/structure_extract_chain.py:132-137`). Fix: set
   `include_hetatm: true`, then re-check the metrics in §9.
3. **Wrong chain silently extracted.** Symptom: the step succeeds but the file is chain
   A. Root cause: neither `chains` nor `chain` was set and the `"A"` fallback ran
   (`src/task/step/steps/structure_extract_chain.py:92-96`). Fix: always set `chains`.
4. **Second input refused at the canvas.** Symptom: `连线端口不存在。` when wiring a
   second structure into the node. Root cause: `inputs_arity: 1`
   (`src/task/step/steps/structure_extract_chain.py:77`); the node has a single handle.
   Fix: use one node per chain, or an operator that declares two inputs.
5. **Non-ASCII residue names become `?`.** Root cause: the file is written with
   `errors="replace"` as ASCII (`:154`). Fix: sanitise the input before extraction.
6. **B-factors look wrong downstream.** Root cause: occupancy/B are hard-coded at write
   time (`src/task/step/steps/structure_convert_format.py:144`). Fix: read B-factors
   from the original form, not from this step's output.

## 11. Pre-submit checklist

- [ ] `operon_status` shows a canvas session; `operon_context` shows the reader node
      wired to `in-0` of this node.
- [ ] `operon_validate` (or `operon_workflow_prepare`) returns ready, with one ready
      input on this node.
- [ ] `chains` names exactly the chains you want; `info.chains` after the run must echo
      that list.
- [ ] `filename` ends in `.pdb`; expect one result file with role `structure`.
- [ ] Sanity number: `n_atoms` equals the number of atoms whose chain is in `chains`
      (minus hetero rows when `include_hetatm` is `false`). For T01 chain B of IL-7Rα
      that is 772 atoms / 193 residues.
- [ ] Expected output shape: a `[atom, field]` form (2-D, one row per written atom) plus
      one PDB file of roughly `78 · n_atoms` bytes (121 348 bytes for 772 atoms).

## 12. Evidence

| item | value |
| --- | --- |
| task | `T02-GLP1R-ACTIVATE-VHH` (step s2, epitope chain F 38-138), `T01-IL7Ra` (step s2, chain B) |
| job (epitope) | `exec-c9724da4f1274ce9b78a0064c63be8e5` |
| job (complex) | `exec-27980eb31c28448f809b024a9a86971b` |
| artifact | `target_B.pdb`, 121 348 bytes, 772 atoms / 193 residues |
| exported evidence | `export()` returns `{result_files: [...]}` (`src/task/step/steps/structure_extract_chain.py:163-164`), so the report carries the file handle rather than a metric |
| coverage | `docs/ops-sop/_generated/verified_usage.json`, key `structure_extract_chain` |

Both jobs completed with status `ok`; the runner note for T01 records the atom and
residue counts quoted above, which is the sanity number in §11.

### Artifact checksums

| artifact | bytes | md5 | what it proves |
| --- | --- | --- | --- |
| `T01-IL7Ra/results/req-07911b571d91c7ab6c65ceb7/artifacts/structure_extract_chain/6de83a4046024483a408371d2b18f10e/target_B.pdb` | 121348 | `58fda5ba16be09fbf30b7f5f7b203190` | extracted chain B PDB written by the step |
