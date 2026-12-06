---
id: PdbReader
kind: reader
title: ATOM/HETATM coordinate reader using fixed PDB columns
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.reader.readers.pdb_reader:PdbReader
category: Data
env: core
verified_jobs: [exec-806ada371f8343a1aeaa807ba1120a3e, exec-62f1c9e5f00746bcb0060b838eb978cc, exec-82b1dc28eca24e93853dbc3e2948fe6a]
verified_tasks: [T01-IL7Ra, T03-AlphaFold2-pLDDT-confidence, T04-protein-family-conservation]
verified_verdict: full
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`PdbReader` parses `ATOM`/`HETATM` records from a PDB file by **fixed column
offsets** — not whitespace splitting — into a numeric form `[atom, field]` with a
predictable twelve-column schema (`x, y, z, occupancy, bfactor, residue_number,
chain, resname, element, atom_name, altloc, insertion_code`). Coordinates and the
two B-value columns stay numeric; the string columns are label-encoded into
`info["encoders"]["field"]` under their **friendly names**, which is why downstream
structure operators can ask for `atom_name == "CA"` and get a real `"CA"`
(`src/reader/readers/pdb_reader.py:52-123`). Filters: record type
(`all`/`atom`/`hetatm`), NMR model (`model`, `0` = all), and optional water
exclusion. This is the supported source for `structure_tm_score` and friends.

## 1. Identity and provenance

- kind `reader`, id `PdbReader`, version `1.0.0`, `code_sha`
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`, entry point
  `src.reader.readers.pdb_reader:PdbReader`.
- declaring module `library/seed/src/reader/readers/pdb_reader.py` (123 lines);
  the generated dump is byte-identical.
- shared helpers: `table_form` (`src/reader/readers/_table_common.py:62-85`);
  the reader supplies `row_labels` (`atom:<serial>`) and `info_extra`.
- documentation sidecar `pdb_reader.PdbReader.md` (sha256
  `37c0f909b5853905b885dd7bc7a8921aeb11b8382a71e4d03104af6eea0fa6f7`), summary
  "Protein Data Bank (PDB) coordinate reader."
- no dependencies, no binaries, `memory_modes: ["full"]`.
- related: `MmcifReader` (same output shape, native `label_*` names),
  `structure_extract_chain`, `structure_tm_score`, `structure_*` family.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 (PDB file, `.pdb`/`.ent`) | file | — | text | yes | `PDB reader requires exactly two dims, got {dims}` (`src/reader/readers/pdb_reader.py:53-54`) |
| out | `["atom","field"]` | `atom`: `atom:<serial>` ids (default `auto`); `field`: the twelve fixed names (`builtin`) | none | — | `PDB reader: row label count does not match data` / `column label count ...` |
| out (shape) | `n_atoms × 12`, numeric | — | — | — | `PDB reader: table has zero rows or columns` |

The twelve field columns are fixed in `_FIELDS`
(`src/reader/readers/pdb_reader.py:12-15`), in this order:
`x, y, z, occupancy, bfactor, residue_number, chain, resname, element, atom_name,
altloc, insertion_code`. `info["fields"]` repeats the list, so a consumer can index
by name via `form.labels["field"]` instead of hard-coding positions.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | always | yes | `np.nan` (via `table_form`, `_table_common.py:81`) |
| `encoders` | when ≥1 string column exists | declared optional | `{field_dim: {"chain": enc, "resname": enc, "element": enc, "atom_name": enc, "altloc": enc, "insertion_code": enc}}` — keys are the friendly names, so `decode_column(form, "field", "atom_name")` works |
| `format` | always | **not declared** | `"PDB"` |
| `n_atoms` | always | **not declared** | number of parsed atom rows |
| `records` | always | **not declared** | the effective `records` value (`all`/`atom`/`hetatm`) |
| `exclude_solvent` | always | **not declared** | boolean |
| `n_excluded_solvent` | always | **not declared** | water rows dropped |
| `model` | always | **not declared** | `wanted_model` value, or `"all"` when `0` |
| `fields` | always | **not declared** | `list(_FIELDS)` |

Contract disagreement: the descriptor declares `info` = `{missing_code, encoders?}`
with `info_open: false`, but `read()` merges seven additional keys through
`info_extra` (`:110-122`). They are useful and stable, but they are not in the
declared schema, so a strict consumer that validates the info dict would flag them.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `model` | integer | `0` | ≥ 0; `0` = all models | optional | keeps only atoms of `MODEL <n>` when > 0 | `model: -1 is less than the minimum of 0` |
| `encoders` | object | *(none)* | any mapping | optional | encoder lookup: `encoders[col]` or `encoders["all"]` | `PDB reader: 'encoders' must be a mapping` |
| `records` | string | `"all"` | `all`, `atom`, `hetatm` | optional | which record types to keep | `records: 'foo' is not one of ['all', 'atom', 'hetatm']` |
| `exclude_solvent` | boolean | `false` | `true`/`false` | optional | drop `HOH`, `WAT`, `DOD`, `H2O` | `params: Additional properties are not allowed (...)` for non-boolean shapes rejected by JSON Schema |
| *(any other key)* | — | — | — | — | rejected by `additionalProperties: false` | `params: Additional properties are not allowed ('chains' was unexpected)` |

The descriptor ships Chinese UI titles for `records` (“记录类型”) and
`exclude_solvent` (“排除水分子”); the parameter *names* are ASCII and are what the
graph fragment must use.

### model

`0` means "no model filter" — every `MODEL`/`ENDMDL` block is concatenated, so an
NMR ensemble yields `n_models × n_atoms` rows. `model: 2` keeps only the second
block (`src/reader/readers/pdb_reader.py:55`, `:84-85`). This is the opposite
convention from `MmcifReader` (1-based, no `0`).

### records / exclude_solvent

`records` is compared after `strip().lower()` (`:56-58`), so `ATOM` is accepted.
`exclude_solvent` removes rows whose residue name is in
`{"HOH", "WAT", "DOD", "H2O"}` (`:59-60`) and counts them in
`info["n_excluded_solvent"]`. Note that `records: "atom"` already drops most waters
(they are `HETATM`), but some files write them as `ATOM`.

## 4. Code path

1. `read()` starts at `src/reader/readers/pdb_reader.py:52`; the dim count is
   checked first (`:53-54`), then `wanted_model = int(args.get("model", 0))`
   (`:55`), `records` (`:56-58`), `exclude_solvent` (`:59`) and the solvent set
   (`:60`).
2. The file is opened as text and iterated line by line (`:62-66`), tracking
   `MODEL`/`ENDMDL` state (`:66-74`).
3. Record classification is `line.startswith("ATOM  ")` with **two trailing
   spaces** (`:75-76`), so `ATOM` in a non-standard column layout is treated as
   `HETATM`. The `records` filter (`:79-80`) is applied next.
4. Solvent rows are skipped and counted (`:81-83`); the model filter only engages
   when `wanted_model` is non-zero (`:84-85`).
5. The numeric fields are sliced from fixed offsets — serial `6:11`, x `30:38`,
   y `38:46`, z `46:54`, occupancy `54:60`, bfactor `60:66`, residue number
   `22:26` (`:87-93`); any `ValueError`/`IndexError` gives
   `PDB reader: malformed coordinate line {line!r}` (`:94-95`).
6. Each row becomes a dict with fallbacks: unknown chain → `"_"`, unknown resname →
   `"UNK"`, element → `"X"`, atom name → `"X"`, altloc → `"_"`, insertion code →
   `"_"` (`:96-105`). These fallbacks mean a malformed-but-parseable file produces
   placeholder labels instead of an error.
7. `ids.append(f"atom:{serial}")` (`:106`) — the atom axis labels; `serial` is the
   PDB serial number, so labels are stable and sortable but **not** contiguous after
   filtering.
8. With no rows at all: `PDB reader: no ATOM/HETATM records` (`:107-108`).
9. `table_form(frame, dims, labels, "PDB", encoders_cfg=args.get("encoders") or {},
   row_labels=ids, info_extra={...})` (`:110-122`) encodes `chain`, `resname`,
   `element`, `atom_name`, `altloc`, `insertion_code` and merges the seven extra
   info keys. `format_name = "PDB"`, hence the error prefix.

Contract disagreements: the extra `info` keys (§2) and the placeholder fallbacks
(§6 SILENT 2) are both real divergences from the declared, strict contract.

## 5. Mathematics

No statistical transformation; the pipeline is fixed-column parsing plus encoding:

- Coordinate coercion is exact: `x = float(line[30:38])`, etc. (`:87-93`), so
  values are Å in the deposited frame and `bfactor` is Å².
- String columns are label-encoded by first appearance
  (`src/reader/readers/_encoder.py:25-33`):
  `code(v) = |{u : first_index(u) < first_index(v)}|`, dense in `0..k_c-1` with
  `k_c` the number of distinct values of column `c`. So `atom_name` codes depend on
  the order atoms appear: code 0 is the first atom name in the file (usually `N`),
  **not** `"CA"`.
- The resulting matrix therefore mixes units: three Å coordinates, occupancy
  `[0,1]`, B-factor Å², and six integer code columns. Any statistic that averages a
  whole row is meaningless; always select columns by name.
- Guards: no normalisation, no NaN filling (a blank occupancy parses as `0.0` via
  `float("")`? no — it raises and aborts the line, see §6), no deduplication of
  atoms with the same name across altlocs (the label de-dup in
  `src/reader/readers/_labels.py:13-30` applies to `atom:<serial>` ids, which are
  unique by construction unless the file reuses serials).
- Structural interpretation: `residue_number` is the author numbering with
  insertion codes kept as a separate column, so residue identity is
  `(chain, residue_number, insertion_code, resname)`; `element` is taken from its
  own column when present, else `"X"`.

## 6. Preconditions and failures

| precondition | violated behaviour |
| --- | --- |
| fixed-column PDB layout (columns per the PDB spec) | loud on a bad numeric slice: `PDB reader: malformed coordinate line ...` |
| at least one kept ATOM/HETATM row | loud: `PDB reader: no ATOM/HETATM records` |
| `dims == ["atom","field"]` | loud: `PDB reader requires exactly two dims, got [...]` |
| `records ∈ {all, atom, hetatm}` | schema error before `read()` |
| `model` within the file's models | **silent**: no rows for that model → effectively an empty structure, then `PDB reader: no ATOM/HETATM records` |
| element column 77–78 present | **silent**: `"X"` fallback |
| chain/resname present | **silent**: `"_"`/`"UNK"` fallback |
| waters written as `ATOM` | `records: "atom"` keeps them; use `exclude_solvent` |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `PDB reader requires exactly two dims, got ['atom']` | 1-D source | declare both dims |
| `PDB reader: records must be atom, hetatm or all` | `records: "protein"` reachable only if a caller bypasses the schema | use a valid enum |
| `PDB reader: malformed coordinate line 'ATOM      1  N   ALA A   1      11.1'` | truncated line / non-PDB format | repair the file |
| `PDB reader: no ATOM/HETATM records` | empty selection, wrong model, or a `CRYST1`-only file | check `model`/`records` |
| `PDB reader: 'encoders' must be a mapping` | `encoders: "labelencoder"` | pass an object |
| `PDB reader: table has zero rows or columns` | every row filtered out | relax filters |
| `PDB reader: labels.field position 20 is invalid` | positional label rule on 12 columns | use `builtin` |
| `model: -1 is less than the minimum of 0` | schema violation | use ≥ 0 |
| `records: 'foo' is not one of ['all', 'atom', 'hetatm']` | schema violation | use a valid enum |

SILENT cases:

1. **Wrong `model` on a multi-model file** — no error, just fewer (or zero) rows.
2. **Placeholder fallbacks** — `"X"`, `"UNK"`, `"_"` appear as legitimate labels;
   a downstream `atom_name == "CA"` filter can match a synthetic `"X"`-named atom
   set without complaining.
3. **`atom:<serial>` labels are not positions** — after filtering, label `atom:57`
   may be row 12; code that indexes by label must use `form.labels`.
4. **Altloc duplicates** — two atoms with the same name and residue (altloc A/B)
   remain two rows; residue-based operators that key on
   `chain:resname:number` will collapse them and double-count.
5. **Element absent** — `"X"` then makes `heavy_atom_mask` fall back to atom-name
   heuristics (`library/seed/src/task/step/steps/_protein_common.py:334-348`).

## 7. Complexity

With `n` atom rows and 12 fixed columns:

- time: `O(n)` — one pass, one sliced parse per row (`src/reader/readers/pdb_reader.py:62-95`);
- space: `O(12n)` values plus the Python row dicts that are built before the frame
  (`:96-106`), so peak memory is several times the final matrix for large files;
- practical caps: none in code — a 1 M-atom PDB is slow but not rejected; there is
  no `max_atoms` analogue. Filter with `records`/`exclude_solvent` to bound `n`;
- `memory_modes: ["full"]` only.

## 8. Environment

- environment `core`; no declared dependencies, no external binaries, no network.
- CPU only (`supports_cuda: false`); Python + NumPy + pandas.
- prepare command: `operon env prepare core`. On this host every reader reports
  `isolated environment 'core' is not installed; configure OPERON_ENV_CORE with its
  Python executable or use Linux server environment repair
  (docs/agent_environment_repair.md)`.

## 9. Canonical usage

```json
{"schema_version": 2, "name": "1UBQ chain A", "base_dir": "T04-protein-family-conservation",
 "nodes": [
  {"id": "pdb", "kind": "source", "title": "1UBQ", "position": {"x": 0, "y": 0},
   "params": {}, "input_count": 0,
   "source": {"reader": "PdbReader", "path": "input/1UBQ.pdb",
              "dims": ["atom", "field"], "labels": {}, "args": {"records": "atom"}}},
  {"id": "chain", "kind": "operator", "title": "extract chain A", "position": {"x": 300, "y": 0},
   "params": {"chain": "A", "output": "chain_a"}, "input_count": 1,
   "operator": "structure_extract_chain"}],
 "edges": [{"id": "e1", "source": "pdb", "sourceHandle": "out", "target": "chain", "targetHandle": "in-0"}],
 "memory": {"enabled": true}}
```

`operon_validate` returns `valid: true` with the edge `compatible` and injects
`args = {"model": 0, "records": "atom", "exclude_solvent": false}`. Real execution
evidence: job `exec-62f1c9e5f00746bcb0060b838eb978cc` (T03 step `s1` on
`3DI3.pdb`), `exec-806ada371f8343a1aeaa807ba1120a3e` (T01: four MPNN design PDBs
read back), `exec-82b1dc28eca24e93853dbc3e2948fe6a` (T04 step `s2`).

| do | don't |
| --- | --- |
| `dims: ["atom","field"]`, `labels: {}` | reverse the dims |
| `records: "atom"` for a protein-only workflow | forget that `all` includes ligands/waters |
| `model: 0` for "every model" | pass `model: 0` to `MmcifReader` (it requires ≥ 1) |
| select columns via `form.labels["field"]["atom_name"]` | hard-code column index 9 |
| use this reader for Tm-score / CA-based operators | feed it an mmCIF file (extensions are not enforced, but columns are) |

## 10. Pitfalls

1. **`records` mismatch on files that write waters as `ATOM`.** Symptom: water
   oxygens appear as residues. Root cause: the filter is purely on the record type
   (`src/reader/readers/pdb_reader.py:79-83`). Fix: `exclude_solvent: true`.
   `zh: 有些文件把水写成 ATOM，要开 exclude_solvent。`
2. **`model` uses `0` for "all".** Symptom: `model: 1` silently returns only the
   first model of an NMR ensemble. Root cause: `:84-85` filters whenever the value is
   non-zero. Fix: omit `model` (`zh: 0 表示全部模型。`).
3. **Placeholder atoms.** Symptom: residues named `UNK`, elements `X`. Root cause:
   fallbacks at `:96-105`. Fix: repair the file; the reader will not warn.
   `zh: 缺列时会静默补 X/UNK。`
4. **Labels are serials, not positions.** Symptom: `form.labels["atom"]["atom:57"]`
   is not 57. Root cause: `:106`. Fix: always go through the label dict.
5. **Altloc double counting.** Symptom: `structure_tm_score` reports more residues
   than expected. Root cause: A/B altlocs are separate rows and residue keys drop
   the altloc. Fix: pre-filter `altloc` or use the operator's own handling.
6. **Node-level `args`.** Symptom: pydantic
   `nodes.0.args / Extra inputs are not permitted`. Root cause: `args` belongs in
   `source`. Fix: move it.
7. **Validator rejects a source-only graph.** Symptom: `至少添加一个分析算子。`
   Fix: add an operator.

## 11. Pre-submit checklist

- [ ] `source.dims == ["atom","field"]`, `labels: {}`, args only from
      `{model, records, exclude_solvent, encoders}`.
- [ ] expected: `form.dims == ["atom","field"]`; `form.labels["field"]` contains all
      twelve names; `info["n_atoms"]` equals `form.data.shape[0]`.
- [ ] sanity: `info["encoders"]["field"]["atom_name"].inverse_transform([0])` returns
      the first atom name in the file (`N` for 1UBQ); the number of rows whose
      `atom_name` code equals the `"CA"` code equals the residue count.
- [ ] coordinates are 5–150 Å; `bfactor` 0–100 Å²; `occupancy` within 0–1.

## 12. Evidence

- jobs `exec-806ada371f8343a1aeaa807ba1120a3e` (T01, four design PDBs read back for
  per-design MPNN), `exec-62f1c9e5f00746bcb0060b838eb978cc` (T03 `s1` ok on
  `3DI3.pdb`), `exec-82b1dc28eca24e93853dbc3e2948fe6a` (T04 `s2` ok) —
  `docs/ops-sop/_generated/verified_usage.json`.
- input sizes: `input/1UBQ.pdb`, `input/1L2Y.pdb`, `input/3DI3.pdb` under
  `workspace/T03-AlphaFold2-pLDDT-confidence/` and
  `workspace/T04-protein-family-conservation/`.
- validated fragment above: `operon_validate` → `valid: true`, order `["chain"]`;
  the three-source variant returned `order: ["chain1","cons","chain2"]` with all
  edges `compatible`.
- `UNVERIFIED: no artifact md5 for a PdbReader-only product was captured; §11 is the
  coverage contract.`
- coverage link: `docs/ops-sop/INDEX.md`.
