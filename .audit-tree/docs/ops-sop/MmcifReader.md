---
id: MmcifReader
kind: reader
title: Reader for mmCIF atom_site loops; output is atom x field
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.reader.readers.mmcif_reader:MmcifReader
category: Data
env: core
verified_jobs: [exec-27980eb31c28448f809b024a9a86971b, exec-c9724da4f1274ce9b78a0064c63be8e5]
verified_tasks: [T01-IL7Ra, T02-GLP1R-ACTIVATE-VHH, T03-AlphaFold2-pLDDT-confidence]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`MmcifReader` reads the `atom_site` loop of an mmCIF file into a numeric form
`[atom, field]`: one row per atom, one column per mmCIF tag, **keeping the native
tag names** (`Cartn_x`, `label_atom_id`, `label_asym_id`, …). Coordinates,
occupancy and B-factor are coerced to numbers; the remaining columns are
label-encoded into `info["encoders"]["field"]`. Two filters are applied silently:
a model filter when `args.model` is set, and a polymer filter that drops
waters/ligands when any `label_seq_id`/`auth_seq_id` row parses as an integer
(`src/reader/readers/mmcif_reader.py:49-141`). The native column names are the
catch: operators that ask for a friendly alias (`atom_name`, `chain`, `resname`)
resolve the *column* but look up the *encoder* under the alias, miss, and see the
integer code instead of `"CA"` (§6, pitfall 1).

## 1. Identity and provenance

- kind `reader`, id `MmcifReader`, version `1.0.0`, `code_sha`
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`, entry point
  `src.reader.readers.mmcif_reader:MmcifReader`.
- declaring module `library/seed/src/reader/readers/mmcif_reader.py` (141 lines);
  the generated dump is byte-identical, so `path:line` citations refer to the same
  line in both.
- shared helpers: `table_form` / `encode_frame` /
  `unique_labels` from `src/reader/readers/_table_common.py:62-85`; the reader
  supplies `row_labels` and lets the shared code encode the field axis.
- documentation sidecar `mmcif_reader.MmcifReader.md` (sha256
  `ae660411daaabae1fe99ed2b2db7c09a2de08323523760b944f1a52f1497d9e9`), summary
  "Minimal mmCIF atom_site loop reader."
- no dependencies, no external binaries, `memory_modes: ["full"]`.
- related operators: `structure_tm_score` (needs `atom_name`/`resname`/`chain` and
  currently fails on this reader's output), `structure_extract_chain`
  (compile-time compatible), `PdbReader` (the workaround source for PDB-format
  structures), `pdb_*`/`structure_*` family.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 (mmCIF file, `.cif`/`.mmcif`) | file | — | text | yes | `mmCIF reader requires exactly two dims, got {dims}` (`src/reader/readers/mmcif_reader.py:138-141` via `table_form`) |
| out | `["atom","field"]` | `atom`: generated `chain:seq:atom` ids (default `auto`); `field`: native mmCIF tag names (`builtin`) | none | — | `mmCIF reader: row label count does not match data` / `... column label count ...` |
| out (shape) | `n_atoms × n_fields`, numeric (compacted) | — | — | — | `mmCIF reader: table has zero rows or columns` |

`dims` is positional and must be `["atom","field"]` in that order: the atom axis is
the row axis (`table_form(df, dims, labels, "mmCIF", args.get("encoders", {}),
row_labels=row_labels)`, `:138-141`). Reversing it yields a `field × atom` matrix
that structure operators reject at compile time.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | always | yes | `np.nan` (`:81` in `_table_common.py`) |
| `encoders` | when ≥1 non-numeric column exists | optional | `{field_dim: {native_column_name: LabelEncoder}}`; keys are the **file's own** tag names, e.g. `"label_atom_id"`, not `"atom_name"` |

`info_open: false` — the reader writes only those two keys. It does **not** write
`representation`, `alphabet` or `sequences`.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `max_atoms` | integer | `100000` | ≥ 1 | optional | stop parsing after this many atom rows | `max_atoms: 0 is less than the minimum of 1` |
| `model` | integer | *(none)* | ≥ 1 | optional | keep only `pdbx_PDB_model_num == model`; absent ⇒ all models | `model: 0 is less than the minimum of 1` |
| `encoders` | object | *(none)* | any mapping | optional | choose an encoder per field column (`encoders[col]` or `encoders["all"]`) | `mmCIF reader: 'encoders' must be a mapping` |
| *(any other key)* | — | — | — | — | rejected by `additionalProperties: false` | `params: Additional properties are not allowed ('chains' was unexpected)` |

### model

mmCIF model numbering is 1-based (`_atom_site.pdbx_PDB_model_num`); the schema
minimum is 1, so `0` is a schema error rather than "all". Leaving the key out is
the way to read every model. Selecting a model requires the column to be present,
otherwise `mmCIF reader: model requested but pdbx_PDB_model_num is absent`
(`src/reader/readers/mmcif_reader.py:97-103`).

### max_atoms

A **silent truncation** cap: the row loop stops once `len(rows)` reaches
`max_atoms` (`:90-91`) and the form is returned without any warning. A 200 000-atom
complex read with the default silently loses the tail. Raise it explicitly when the
atom count is close, and check `form.data.shape[0]` against the file's
`_atom_site` row count.

### encoders

Rarely needed. The default `labelencoder` maps values in first-appearance order
(`src/reader/readers/_encoder.py:19-36`), which is deterministic for a given file but
not alphabetical; a downstream operator that wants stable integer codes must not
rely on them.

## 4. Code path

1. `read()` starts at `src/reader/readers/mmcif_reader.py:49`; `max_atoms` and
   `model` are read from the already schema-validated args (`:50-51`).
2. The whole file is read as text with `errors="replace"` (`:53`); unreadable paths
   give `mmCIF reader: cannot read {path}: {exc}` (`:54-55`). Because decoding is
   lossy-tolerant, a binary or UTF-16 file does **not** fail here — it fails later
   with `no atom_site loop`.
3. The first `loop_` is located (`:59-63`) and the following `_`-prefixed lines are
   collected as field declarations (`:65-68`).
4. `names = [f.split(".", 1)[-1] for f in raw_fields]` (`:71`) — **this is the
   column-naming decision**: `_atom_site.Cartn_x` becomes `Cartn_x`, and
   `_atom_site.label_atom_id` becomes `label_atom_id`. Native names are kept.
5. If the loop is not an `atom_site` loop, the scanner moves on (`:72-75`); a file
   with no atom_site rows at all ends at
   `mmCIF reader: no atom_site loop in {path}` (`:94-95`).
6. Rows are parsed until `#`, the next `loop_`, a `_` line, or the `max_atoms` cap
   (`:77-93`). Each row is `shlex.split` (so quoted values with spaces work,
   `:82`); a `ValueError` gives `mmCIF reader: malformed atom_site row: {exc}`
   (`:84`), and a token-count mismatch gives
   `mmCIF reader: expected {n} atom_site values, got {m}` (`:85-88`).
7. `pandas.DataFrame(rows, columns=names)` (`:96`), then the optional model filter
   (`:97-103`).
8. Type coercion (`:104-106`): `Cartn_x`, `Cartn_y`, `Cartn_z`, `occupancy`,
   `B_iso_or_equiv` are converted with `pd.to_numeric(errors="coerce")`, so `?`
   and `.` become `NaN`.
9. Polymer filter (`:107-119`): rows whose `label_seq_id` (or `auth_seq_id`) parses
   as an integer are kept; if **no** row survives, the filter is skipped and all
   rows are kept. This is why a protein file loses its HETATM waters and ions, but a
   ligand-only file keeps everything.
10. A `bfactor` alias column is appended from `B_iso_or_equiv` when absent
    (`:120-133`), so structure operators find the conventional name.
11. `row_labels = f"{label_asym_id}:{label_seq_id}:{label_atom_id}"` (`:134-137`)
    becomes the atom-axis label values; `table_form` turns them into the
    `{label: position}` mapping (`_table_common.py:70-74`).
12. `table_form(df, dims, labels, "mmCIF", args.get("encoders", {}),
    row_labels=row_labels)` (`:138-141`) encodes the non-numeric field columns and
    returns the `Form`. `format_name` is `"mmCIF"`, hence the `mmCIF reader: …`
    prefix on every shared error.

Contract disagreements: (a) the descriptor documents `labels: {"atom": "auto",
"field": "builtin"}` but the output actually carries generated `chain:seq:atom`
strings on the atom axis, so `labels.atom` is a label *value* set, not positions;
(b) `structure_tm_score`'s contract check passes (`info.encoders` is optional) while
its runtime decoder cannot read this reader's encoder keys — a compile-compatible,
runtime-broken edge (§6).

## 5. Mathematics

No statistical transformation; the reader is a parser plus a type-coercion and
label-encoding pipeline. Formally, for a table with `A` atom rows and `C` mmCIF tags,

- numeric coercion: `x_{a,c} = to_numeric(v_{a,c})` for `c ∈ {Cartn_x, Cartn_y,
  Cartn_z, occupancy, B_iso_or_equiv}` with `?`/`.`/non-numeric → `NaN`;
- polymer indicator: `π_a = 1[ is_int(label_seq_id_a) ∨ is_int(auth_seq_id_a) ]`,
  and the kept set is `{a : π_a = 1}` if that set is non-empty, else all rows;
- model indicator: with `m = args.model`, `κ_a = 1[pdbx_PDB_model_num_a = m]`,
  applied only when `m` is given;
- label encoding: for every field column that is not numeric (the numeric test is
  "can be cast to float64 **and** at least one value is finite",
  `_table_common.py:46-52`), values are mapped by first appearance:
  `code(v) = |{u : first_index(u) < first_index(v)}|` — i.e. dense integer codes in
  the order the values first occur in the file;
- the returned matrix mixes these: coordinate columns are physical numbers
  (Å, occupancy 0–1, B in Å²) while every other column is a code in
  `0..k_c-1`.

Assumptions and guards: the file must contain exactly one `atom_site` loop that is
the first `loop_`; multi-block mmCIF (`data_` sections) is not merged; quoted values
are handled by `shlex`, but a value containing an unescaped parenthesis or a lone
quote aborts the row (`shlex` `ValueError`). Values in `?`/`.` are missing, not
zero. Interpretation: column *semantics* are not normalised — the caller must know
that `label_*` ids are author-independent while `auth_*` ids follow the deposited
numbering; `Cartn_*` are Å in the file's frame.

## 6. Preconditions and failures

| precondition | violated behaviour |
| --- | --- |
| file contains a `loop_` with `_atom_site.*` tags | loud: `mmCIF reader: no atom_site loop in {path}` |
| the atom_site loop is the first `loop_` | **silent-ish**: earlier loops are skipped (`:72-75`), but a later atom_site loop is never reached |
| `dims == ["atom","field"]` | loud: `mmCIF reader requires exactly two dims, got [...]` |
| `model` (if given) needs `pdbx_PDB_model_num` | loud: `mmCIF reader: model requested but pdbx_PDB_model_num is absent` |
| model value exists in the file | loud: `mmCIF reader: model 2 has no atoms` |
| atom count within `max_atoms` | **silent truncation** (`:90-91`) |
| at least one polymer residue for the polymer filter to engage | silent: filter skipped when nothing survives (`:107-119`) |
| field columns numeric or encoder available | silent: non-numeric columns become codes (intended) |
| downstream operator understands `label_*` names | **silent failure** in `structure_tm_score` (see pitfall 1) |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `mmCIF reader: cannot read input/x.cif: [Errno 2] No such file or directory: ...` | bad path | fix `source.path` |
| `mmCIF reader: no atom_site loop in input/x.cif` | not an atom_site mmCIF (e.g. a `chem_comp` file, or a truncated download) | use a coordinate file / `PdbReader` |
| `mmCIF reader: malformed atom_site row: No closing quotation` | quoting error in a row | repair the file |
| `mmCIF reader: expected 21 atom_site values, got 20` | ragged row | repair the file |
| `mmCIF reader: model requested but pdbx_PDB_model_num is absent` | `model` set on a single-model file without the tag | drop `model` |
| `mmCIF reader: model 3 has no atoms` | wrong model number (1-based) | use 1 for the first model |
| `mmCIF reader: 'encoders' must be a mapping` | `encoders: "all"` | pass an object |
| `mmCIF reader: table has zero rows or columns` | empty loop | check the file |
| `mmCIF reader: labels.field position 9 is invalid` | positional rule on a 5-column form | use `builtin`/`auto` |
| `max_atoms: 0 is less than the minimum of 1` | schema violation | use ≥ 1 |

SILENT cases:

1. **`max_atoms` truncation** — no warning, no `info` flag.
2. **Polymer filter** — waters/ligands disappear whenever any polymer residue
   exists; `n_atoms` in the form is not the file's atom count.
3. **`?`/`.` → NaN** — a fully-missing numeric column then fails the "any finite"
   test and gets **label-encoded** instead (its `?` strings become code 0), which is
   a quiet type change.
4. **Duplicate atom labels** — two atoms with the same
   `chain:seq:atom_name` (altlocs!) get renamed `X#1` by `unique_labels`
   (`src/reader/readers/_labels.py:13-30`) and only print a console note.
5. **Alias/encoder mismatch** — the encoder dictionary is keyed by `label_atom_id`
   while consumers ask for `atom_name`; `_protein_common.decode_column` does
   `encoders.get(name)` with the requested name, misses, and formats the integer
   code as text (`library/seed/src/task/step/steps/_protein_common.py:260-275`).
   `structure_tm_score` then reports
   `structure_tm_score: no C-alpha atoms were found for the requested chains`
   (`library/seed/src/task/step/steps/structure_tm_score.py:54`).

## 7. Complexity

With `A` atom rows and `C` tags (typically 20–30 columns for a PDB-derived mmCIF):

- time: `O(A·C)` for the row split plus `O(A·C)` for coercion/encoding; the whole
  file is parsed as one string, so the constant factor is dominated by `shlex`;
- space: `O(A·C)` values — the DataFrame is materialised, then the `Form` copies the
  numeric matrix, so peak usage is roughly `2·A·C·8` bytes before compaction;
- practical caps: `max_atoms` default 100 000 rows; a 1 M-atom structure (large
  cryo-EM assembly) must raise it, and the parse is single-threaded;
- `memory_modes: ["full"]` only — no streaming, no disk mode.

## 8. Environment

- environment `core`; no declared dependencies, no external tools, no network.
- CPU only (`supports_cuda: false`); pure Python + NumPy + pandas.
- prepare command: `operon env prepare core`. On this host every node reports
  `isolated environment 'core' is not installed; configure OPERON_ENV_CORE with its
  Python executable or use Linux server environment repair
  (docs/agent_environment_repair.md)` — a host configuration issue shared by all
  eight readers, not a reader defect.

## 9. Canonical usage

```json
{"schema_version": 2, "name": "3DI3 chain extraction", "base_dir": "T03-AlphaFold2-pLDDT-confidence",
 "nodes": [
  {"id": "cif", "kind": "source", "title": "3DI3 mmCIF", "position": {"x": 0, "y": 0},
   "params": {}, "input_count": 0,
   "source": {"reader": "MmcifReader", "path": "input/3DI3.cif",
              "dims": ["atom", "field"], "labels": {}, "args": {"model": 1}}},
  {"id": "chain", "kind": "operator", "title": "extract chain A", "position": {"x": 300, "y": 0},
   "params": {"chain": "A", "output": "chain_cif"}, "input_count": 1,
   "operator": "structure_extract_chain"}],
 "edges": [{"id": "e1", "source": "cif", "sourceHandle": "out", "target": "chain", "targetHandle": "in-0"}],
 "memory": {"enabled": true}}
```

`operon_validate` returns `valid: true`, the edge is `compatible`, and the planner
fills `args = {"max_atoms": 100000, "model": 1}`. Note the graph-level requirement
that at least one analysis operator exists and that every operator has a unique
`params.output` — both are validator errors, not reader errors
(`至少添加一个分析算子。`, `输出名称 'output' 重复或为空，请为它设置独立名称。`).

Real execution evidence: job `exec-27980eb31c28448f809b024a9a86971b` (T01, `3DI3.cif`
atom×field artifact complete) and `exec-c9724da4f1274ce9b78a0064c63be8e5` (T02,
`6X18.cif`).

| do | don't |
| --- | --- |
| `dims: ["atom", "field"]`, `labels: {}` | reverse the dims |
| set `model` only for multi-model files, 1-based | use `0` for "all models" (that is `PdbReader`'s convention) |
| raise `max_atoms` for big assemblies | assume the default read everything |
| hand mmCIF output to operators that use `_protein_common` aliases **and** verify the atom names | assume `atom_name == "CA"` works |
| prefer `PdbReader` for PDB-format cooperative structures | convert PDB → mmCIF just to use this reader |

## 10. Pitfalls

1. **`structure_tm_score` finds no C-alpha atoms.** Symptom:
   `structure_tm_score: no C-alpha atoms were found for the requested chains`.
   Root cause: the reader keeps native `label_atom_id`/`label_asym_id`/
   `label_comp_id` column names (`src/reader/readers/mmcif_reader.py:71`), while
   `decode_column` looks up the encoder under the requested alias `atom_name`
   (`library/seed/src/task/step/steps/_protein_common.py:260-275`) and therefore
   returns `"0"`, `"1"`, … instead of `"CA"`. This is recorded in
   `verified_usage.json` as `not_used` for T03.
   Fix: use `PdbReader` on the experimental PDB (`3DI3.pdb`); this is exactly what
   T03 did. `zh: mmcif 的列名是 label_*，tm_score 找不到 CA。`
2. **Silent `max_atoms` truncation.** Symptom: a structure operator complains about
   missing residues at the C-terminus. Root cause: the parse stops at 100 000 rows
   (`:90-91`). Fix: raise `max_atoms`. `zh: 大结构会被 max_atoms 悄悄截断。`
3. **Waters/ligands vanish.** Symptom: HETATM rows are missing after a
   `records: all`-style expectation. Root cause: the polymer filter (`:107-119`).
   Fix: this reader cannot keep them for a protein file — use a different source.
4. **`model: 0` rejected.** Symptom: `model: 0 is less than the minimum of 1`.
   Root cause: mmCIF models are 1-based, unlike `PdbReader`. Fix: omit `model`.
5. **Altloc atoms renamed.** Symptom: labels contain `#1`/`#2`. Root cause:
   `unique_labels` de-duplication (`src/reader/readers/_labels.py:13-30`). Fix: none
   needed for coordinate work; be aware when joining by label.
6. **A graph with only sources fails validation.** Symptom: `至少添加一个分析算子。`
   Root cause: the graph validator requires an operator. Fix: add one, or use
   `operon_workflow_prepare` for a source-only smoke test.
7. **`args` at node level is rejected.** Symptom: `nodes.0.args / Extra inputs are
   not permitted`. Root cause: `args` belongs inside `source`. Fix: move it.
   `zh: args 必须写在 source 里面。`

## 11. Pre-submit checklist

- [ ] `source.dims == ["atom","field"]`, `labels: {}`, `args` only from
      `{max_atoms, model, encoders}`.
- [ ] expected: `form.dims == ["atom","field"]`; `"Cartn_x"`, `"Cartn_y"`,
      `"Cartn_z"` and `"bfactor"` are present in `form.labels["field"]`;
      `form.data.shape[0]` ≤ `max_atoms`.
- [ ] sanity: the number of rows with `form.data[:, label_index("Cartn_x")]` finite
      equals the atom count you expect from the file (e.g. 3DI3 ≈ 1 000 atoms);
      coordinate magnitudes are 5–150 Å, not 0–20 codes.
- [ ] if a downstream structure operator uses `atom_name`/`resname`, verify it
      resolves against `label_atom_id`/`label_comp_id` — otherwise switch to
      `PdbReader`.

## 12. Evidence

- jobs `exec-27980eb31c28448f809b024a9a86971b` (T01, `3DI3.cif`, step `s1` ok,
  artifact complete; the job failed later at `s7`), `exec-c9724da4f1274ce9b78a0064c63be8e5`
  (T02, `6X18.cif`, step `s1` ok) — `docs/ops-sop/_generated/verified_usage.json`.
- T03: status `not_used`, note "MmcifReader 输出 label_* 原生列名，
  structure_tm_score 找不到 CA" → the documented cross-operator pitfall.
- validated fragment above (`operon_validate`, `valid: true`, order `["chain"]` in
  the single-operator form; the three-source variant returned `["chain1","cons","chain2"]`).
- `UNVERIFIED: the exact runtime behaviour of structure_extract_chain on mmCIF
  output (whether it writes `label_atom_id` codes into the PDB atom-name field) was
  not executed on this host — environment `core` is not installed.`
- coverage link: `docs/ops-sop/INDEX.md`.
