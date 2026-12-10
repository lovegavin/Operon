---
id: TxtReader
kind: reader
title: TxtReader
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.reader.readers.txt_reader:TxtReader
category: uncategorized
env: core
verified_jobs: [exec-1ddcddfec6744f6984034fb14ae8fce3]
verified_tasks: [T05-GEO-differential-expression]
verified_verdict: full
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`TxtReader` is a **delegating** reader for `.txt`/`.tab` files: it picks another
registered reader by name (default `CsvReader`), forwards `dims`, `labels` and every
remaining argument to it, and returns that reader's `Form` unchanged after
re-checking the delegate's contracts (`src/reader/readers/txt_reader.py:63-82`). It
exists because the extension `.txt` says nothing about content; the actual parsing
rules are the delegate's. Two consequences dominate its use: the source's `args`
must be written for the **delegate** (`{"sep": "\t"}` for a TSV matrix), and the
default delegate assumes the first column is a feature label, so a matrix whose
first column is a probe id needs `labels: {"<row_dim>": {"<col_dim>": 0}}`. The
reader also silently switches the separator to tab for `.tab`/`.txt` when the
delegate is `CsvReader` and no `sep` is given (`:73-77`).

## 1. Identity and provenance

- kind `reader`, id `TxtReader`, version `1.0.0`, `code_sha`
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`, entry point
  `src.reader.readers.txt_reader:TxtReader`.
- declaring module `library/seed/src/reader/readers/txt_reader.py` (116 lines); first
  line is the canonical path comment. Docstring (`:2-16`) documents the delegate
  mechanism and the tab default.
- category is **null** in the descriptor → `uncategorized` in front matter.
- documentation sidecar `txt_reader.TxtReader.md` (sha256
  `d47ad1dea901fead16132d3909256a1e19bd6724faf0020e6c09c35fb38fefc2`).
- no `dependencies` declared, yet the default delegate `CsvReader` declares
  `pandas>=2.0` (`library/seed/src/reader/readers/csv_reader.py:73-74`) — the
  effective dependency is inherited at run time.
- planner integration: `operon/planning/graph_contracts.py:42-49` substitutes the
  delegate when resolving contracts, and raises
  `GraphError("TxtReader 的 reader 参数无效。", node.id)` if the name matches no
  reader or several.
- related: `CsvReader` (default delegate), `RnkReader`, `BedReader`, `GtfReader`
  (other delegates reachable by name).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 (`.txt`/`.tab`, tab- or comma-separated table) | header row + data rows; first column usually an id | — | text | yes | `TxtReader: 'reader' must be a string, got int` (`src/reader/readers/txt_reader.py:65-69`) |
| in-0 (delegate contract) | declared by `TxtReader` as `["sample","feature"]` but **overridden by the delegate** | `{"sample":"auto","feature":"builtin"}` declared | — | — | the delegate's own dims check wins, e.g. `CSV reader requires exactly two dims, got {dims}` |
| out | whatever the delegate returns (for `CsvReader`: `[row_dim, col_dim]` as passed) | delegate's | delegate's | — | `TxtReader/<Delegate> output` contract errors |

The declared `file_input` dims (`["sample","feature"]`) are a *default template*, not
a constraint: the delegate receives the `dims` the source declares and builds axes in
that order. T05 uses `["feature","sample"]` with the first column as the feature
label, and that is the shape `limma_de` needs.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | delegate (`CsvReader`) | yes | `np.nan` |
| `encoders` | delegate, only if a column is non-numeric | declared optional | `{col_dim: {column_name: LabelEncoder}}`; keys are the **file's** column names |
| `info_columns` targets | delegate | optional | one key per `info_columns` entry, declared parallel to the row dim (`CsvReader` `axis_info[row_dim]`) |
| *(any)* | delegate | — | `TxtReader` adds nothing of its own; `info_open: true` lets the delegate's keys through |

`info_open: true` is the one place where `TxtReader` differs structurally from the
other table readers: it cannot know the delegate's metadata, so the contract stays
open.

## 3. Parameters

`parameters_schema.properties` is the **delegate-facing** subset; `additionalProperties:
true` means any other key is forwarded as well.

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `header` | boolean | `true` | `true`/`false` | optional | whether the first row is a header (forwarded to `CsvReader`) | `header: 'yes' is not of type 'boolean'` |
| `sep` | string | *(none; the delegate defaults to `","`)* | non-empty | optional | field separator; `"\t"` for TSV | `sep: '' should be non-empty` |
| `encoders` | object | *(none)* | mapping | optional | per-column encoder selection forwarded to the delegate | `CSV reader: 'encoders' must be a mapping` |
| `columns` | array of string | *(none)* | non-empty, unique header names | optional | restrict/order the data columns; label indices still refer to the original file | `CSV reader: 'columns' must be a non-empty list of header names` (schema has no `minItems`, so `[]` passes the schema) |
| `info_columns` | object (string → string) | *(none)* | header name → info field name | optional | read a column as strings into `info[field]` | `CSV reader: 'info_columns' must be a mapping of column name -> info field name` |
| `reader` | string | `"csv"` | any registered reader stem | optional | which delegate parses the file | `reader: 3 is not of type 'string'` / `TxtReader: no reader named 'x'. Available: [...]` |
| *(any other key)* | — | — | — | — | forwarded to the delegate (e.g. `comment` for `RnkReader`) | rejected by the delegate, e.g. `CSV reader: file has zero data rows: …` |

### reader

The name is lower-cased and matched against each reader class name with the
`Reader` suffix stripped (`src/reader/readers/txt_reader.py:88-96`): `"csv"` →
`CsvReader`, `"bed"` → `BedReader`, `"gtf"` → `GtfReader`, `"rnk"` → `RnkReader`.
`TxtReader` itself is excluded (`:90-92`), so `reader: "txt"` fails. Zero matches →
`TxtReader: no reader named '{name}'. Available: {available}`; more than one →
`TxtReader: ambiguous reader name '{name}': [...]` (`:107-115`). The same lookup runs
in the planner (`operon/planning/graph_contracts.py:42-49`), so a bad name usually
fails at compile time with `TxtReader 的 reader 参数无效。` rather than at read time.

### sep

`sep` is only defaulted — never forced — when the delegate is `CsvReader`, the key is
absent, and the path ends in `.tab` or `.txt` (`:73-77`). For any other delegate the
key is forwarded verbatim. Note this default exists because a plain `.txt` extension
carries no separator information; a comma-separated file at `.txt` therefore reads
correctly, and a tab-separated one also reads correctly, but a **semicolon** file at
`.txt` silently parses as one column unless `sep` is given.

### Compressed input

`handles_compression: false` (`:55`), so the engine decompresses `.gz`/`.bz2`/`.xz`
into a temporary file named `X.txt` before the reader sees it
(`src/reader/__init__.py:115-134`). A `.txt.gz` therefore works, but the reader is
handed the decompressed path — do not put a compressed-file-only argument in `args`.

## 4. Code path

1. Engine side: `pick_reader(path, spec.get("reader"))` selects `TxtReader`, then
   `validate_parameters(reader.parameters_schema, args)` fills `header`,
   `reader` and validates the rest (`src/task/context/base.py:63-74`).
2. `read()` starts at `src/reader/readers/txt_reader.py:63`; `reader_name =
   args.pop("reader", "csv")` (`:64`) — note the pop: the delegate never sees the
   `reader` key.
3. A non-string delegate name is rejected immediately (`:65-69`).
4. `_find_reader(reader_name, exclude=self)` (`:71`, defined `:85-116`) imports
   `src.reader.READERS` (`:86`), normalises the key (`:88`), skips `TxtReader`
   itself (`:90-92`), strips the `Reader` suffix (`:93-95`), and returns the single
   match or raises (`:107-115`).
5. The tab default (`:73-77`) is applied only for `CsvReader` and only when `sep` is
   absent.
6. `form = delegate.read(path, dims, labels, **args)` (`:79`) — dimensionality, label
   rules, encoding and every error message below this line belong to the delegate.
7. `validate_form(form, delegate.output_contract, f"TxtReader/{type(delegate).__name__}
   output")` (`:80`) and `validate_output(...)` (`:81`) re-check the delegate's
   declared contract; a delegate whose output does not satisfy its own contract fails
   here with a message prefixed `TxtReader/…`.

Contract disagreements: (a) the declared `file_input` dims `["sample","feature"]`
are not enforced (the delegate uses the caller's dims); (b) no dependency is
declared although the default delegate needs pandas; (c) `columns: []` passes the
schema and fails only in the delegate.

## 5. Mathematics

No mathematical transformation at this level — the reader returns exactly what the
delegate produced. The numeric semantics inherited from `CsvReader` are:

- **Numeric detection** (`library/seed/src/reader/readers/csv_reader.py:288-310`):
  a column is numeric iff `col.to_numpy(dtype=np.float64)` succeeds **and**
  `np.isfinite(values).any()`; i.e. at least one finite value is required. So a
  column that is entirely NaN/blank is **not** numeric and falls through to label
  encoding.
- **Label encoding** for the remaining columns: first-appearance order,
  `code(v) = |{u : first_index(u) < first_index(v)}|`
  (`src/reader/readers/_encoder.py:25-33`), dense `0..k-1`, `float32`. The mapping is
  stored as `info["encoders"][col_dim][column_name]` and is invertible
  (`inverse_transform`), which is how `limma_de` recovers `"ALL"`/`"AML"`.
- **Missing values**: empty cells and pandas' NA markers become `NaN`; there is no
  imputation. `missing_code = np.nan`.
- **Row labels from a column**: the rule `{"<col_dim>": k}` takes original column `k`
  as the row labels and **drops it from the data**, so the output has
  `n_cols - 1` columns (`csv_reader.py:205-218`). Label indices in `columns` still
  refer to the original file.
- Guards: no scaling, no transposition, no type coercion beyond the above; the dtype
  is `float32` after `compact_numeric`.

Interpretation: a `TxtReader` source is a *thin* wrapper; its numbers are the file's
numbers. Any apparent transformation (log, scale) comes from a downstream operator
such as `log_transform`.

## 6. Preconditions and failures

| precondition | violated behaviour |
| --- | --- |
| `reader` names exactly one registered reader | loud: `TxtReader: no reader named …` / `TxtReader: ambiguous reader name …` / compile-time `TxtReader 的 reader 参数无效。` |
| `dims` matches the delegate's expectations | loud: the delegate's dims error, e.g. `CSV reader requires exactly two dims, got [...]` |
| `args` written for the delegate | loud from the delegate, e.g. `CSV reader: 'sep' must be a non-empty string, got ''` |
| `labels` written for the delegate | **silent**: a wrong key leaves labels positional |
| first column is an id | **silent** unless `labels` takes it as a label column |
| file has ≥1 data row | loud: `CSV reader: file has zero data rows: {path}` |
| separator known (tab/comma) | **silent** for `;`/`|` files at `.txt` |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `TxtReader: 'reader' must be a string, got int` | `reader: 3` | use a string |
| `TxtReader: no reader named 'parquet'. Available: [...]` | unknown delegate | use a listed name |
| `TxtReader: ambiguous reader name 'xyz': ['XyzReader', 'AbcXyzReader']` | stem collision | use an unambiguous name |
| `TxtReader 的 reader 参数无效。` | planner-side equivalent of the two above | same fix, before submit |
| `CSV reader: 'sep' must be a non-empty string, got ''` | `sep: ""` | omit or use `"\t"` |
| `CSV reader: 'columns' must be a non-empty list of header names` | `columns: []` | list at least one name |
| `CSV reader: 'columns' contains duplicates` | repeated name | de-duplicate |
| `CSV reader: requested columns not in header: ['x']. Available: [...]` | typo in `columns` | use an existing header |
| `CSV reader: 'info_columns' must be a mapping of column name -> info field name` | wrong shape | pass an object of strings |
| `CSV reader: info_columns key 'x' not in header. Available: [...]` | typo | use an existing header |
| `CSV reader: header contains duplicate column names; rename them before reading` | repeated header cell | rename |
| `CSV reader: file has zero data rows: input/x.txt` | header-only file | check the file |
| `CSV reader: labels entry 'gene' is not one of ['feature', 'sample']` | dim name mismatch | use a declared dim |
| `CSV reader: 'builtin' is only valid for the column dim 'sample', not 'feature'` | `labels: {"feature": "builtin"}` | use only for the column dim |
| `CSV reader: labels.feature column index 0 out of range (file has 0 columns)` | empty table | check the file |
| `CSV reader: column 'probe' is already consumed as a label column; cannot also declare it as an info column` | same column used twice | pick one role |
| `CSV reader: info field 'group' is declared twice in info_columns` | duplicate target | rename |
| `CSV reader: no data columns remain after label and info column extraction` | everything consumed | add data columns |
| `TxtReader/CsvReader output contract violation: …` | delegate returned an off-contract form | report upstream |

SILENT cases:

1. **Wrong label rule** — e.g. `labels: {"feature": {"sample": 0}}` on a file whose
   first column is already the index: the reader happily drops column 0 twice and
   the matrix loses a real column.
2. **All-blank column** — passes the numeric test's `any()` guard? No: it fails it and
   is label-encoded to a single code, so a missing measurement column looks like a
   categorical zero.
3. **`sep` default for `.txt`** — a semicolon- or pipe-separated file parses as one
   column, then `labels.… column index 0 out of range` or a silent 1-column form.
4. **Delegate substitution** — `reader: "csv"` on a `.txt` that is actually a BED
   file returns the wrong parse without any warning.
5. **`info_open: true`** — extra `info` keys from the delegate are not validated, so
   typos in `info_columns` targets surface much later.

## 7. Complexity

Delegate-dependent; for the default `CsvReader` with `R` data rows, `C` columns and
`B` bytes:

- time: `O(B)` to parse (`pandas.read_csv`) plus `O(R·C)` for the numeric test and
  the stack — the dominant term is pandas' tokeniser;
- space: pandas materialises the whole frame, then `np.stack` makes a second copy, so
  peak ≈ `2–3×` the text size; `GSE10072_expr.tsv` (28.6 MB, 22 283 probes × 48
  samples) is comfortable, a multi-GB matrix is not;
- practical caps: no streaming; `memory_modes: ["full"]`, `handles_compression:
  false` (engine-side decompression adds the uncompressed size to peak memory);
- delegate lookup is `O(#readers)` dictionary construction per call (`:86`) —
  negligible.

## 8. Environment

- environment `core`; declared dependencies: none (inherited `pandas>=2.0` from
  `CsvReader`, `csv_reader.py:73-74`); no external binaries, no network.
- CPU only; Python + pandas + NumPy.
- prepare command: `operon env prepare core`. This host reports
  `isolated environment 'core' is not installed; configure OPERON_ENV_CORE with its
  Python executable or use Linux server environment repair
  (docs/agent_environment_repair.md)` for every node, including this reader.
- degradation: if the delegate's dependency is missing the failure is the delegate's
  (`ModuleNotFoundError` at read time), not a `TxtReader` message.

## 9. Canonical usage

```json
{"schema_version": 2, "name": "GSE10072 matrix into limma", "base_dir": "T05-GEO-differential-expression",
 "nodes": [
  {"id": "expr", "kind": "source", "title": "GSE10072 expression", "position": {"x": 0, "y": 0},
   "params": {}, "input_count": 0,
   "source": {"reader": "TxtReader", "path": "input/GSE10072_expr.tsv",
              "dims": ["feature", "sample"],
              "labels": {"feature": {"sample": 0}, "sample": "builtin"},
              "args": {"sep": "\t"}}},
  {"id": "labels", "kind": "source", "title": "Golub .cls", "position": {"x": 0, "y": 200},
   "params": {}, "input_count": 0,
   "source": {"reader": "ClsReader", "path": "input/Leukemia_numeric.cls",
              "dims": ["sample", "feature"], "labels": {}, "args": {}}},
  {"id": "de", "kind": "operator", "title": "limma_de", "position": {"x": 300, "y": 100},
   "params": {"feature_dim": "feature", "sample_dim": "sample", "group_label": "class",
              "group_a": "ALL", "group_b": "AML", "output": "de"},
   "input_count": 2, "operator": "limma_de"}],
 "edges": [{"id": "e1", "source": "expr", "sourceHandle": "out", "target": "de", "targetHandle": "in-0"},
           {"id": "e2", "source": "labels", "sourceHandle": "out", "target": "de", "targetHandle": "in-1"}],
 "memory": {"enabled": true}}
```

`operon_validate` returns `valid: true` (order `["de"]`) and injects
`args = {"header": true, "reader": "csv", "sep": "\t"}`. Real execution evidence:
job `exec-1ddcddfec6744f6984034fb14ae8fce3` (T05 step `s1`), where the note records
that the original `.txt.gz` series matrix was first normalised into
`input/GSE10072_expr.tsv` by `tmp/geo_prep.py` and then read.

| do | don't |
| --- | --- |
| pass `{"sep": "\t"}` for TSV | rely on the `.txt` tab default when the separator is not a tab |
| put the id column in `labels` (`{"feature": {"sample": 0}}`) | expect `builtin` on the row dim |
| write `args` for the delegate | assume `TxtReader` has its own parser |
| prefer `CsvReader`/`GctReader` when the format is known | use `TxtReader` as a generic loader |
| check `info["encoders"]` keys are file column names | assume they are the `dims` names |

## 10. Pitfalls

1. **Every column is a feature named "0", "1", …** Symptom: `limma_de` or `gsea`
   cannot find genes. Root cause: `labels` left at the declared `{"feature":
   "builtin"}`, which is fine only if the file has a header and the row dim is the
   column dim; with `dims: ["feature","sample"]` the id column must be taken
   explicitly (`labels: {"feature": {"sample": 0}}`). Fix: pass the label rule.
   `zh: TxtReader 的工程名要靠 labels 指定第一列，否则变成 0,1,2。`
2. **`sep` forgotten.** Symptom: `CSV reader: labels.feature column index 0 out of
   range` or a single-column form. Root cause: no separator default except the tab
   case (`src/reader/readers/txt_reader.py:73-77`). Fix: `args: {"sep": "\t"}`.
   `zh: 用 TxtReader 读 TSV 必须显式给 sep。`
3. **Delegate is wrong.** Symptom: numbers read as strings, or shape mismatch. Root
   cause: `reader` defaults to `csv` (`:64`). Fix: set `reader` to the right stem.
4. **Compressed file.** Symptom: confusing "cannot read" or a decode error. Root
   cause: `handles_compression: false` and engine-side decompression only understands
   `.gz/.bz2/.xz` (`src/reader/__init__.py:115-134`). Fix: decompress upstream (as T05
   did with `tmp/geo_prep.py`).
5. **Planner rejects the name.** Symptom: `TxtReader 的 reader 参数无效。` Root cause:
   the planner resolves the delegate before running
   (`operon/planning/graph_contracts.py:42-49`). Fix: use a name listed by the error.
6. **`columns` reordering.** Symptom: column indices shift. Root cause: `columns`
   reorders the data but label indices still refer to the original file
   (`csv_reader.py:259-274`). Fix: do not mix `columns` with column-index labels.
7. `UPSTREAM:` `TxtReader` declares no dependency although its default delegate needs
   pandas.

## 11. Pre-submit checklist

- [ ] `source.reader == "TxtReader"`, `args` contains the delegate's keys
      (`sep`, `header`, …), `reader` names the intended delegate.
- [ ] `dims` in the order the data will be interpreted (`["feature","sample"]` for a
      probes × samples matrix).
- [ ] `labels` takes the id column: `{"<row_dim>": {"<col_dim>": 0}}`.
- [ ] expected: `form.data.shape == (n_features, n_samples)`,
      `form.labels["feature"]["1007_s_at"] == 0` for the first probe,
      `info["encoders"]` is absent when every column is numeric.
- [ ] sanity: `np.nanmin(data)` ≈ 2–4 and `np.nanmax` ≈ 12–16 for a
      `log2`-transformed microarray matrix; `data.shape[1] == 48` for GSE10072.

## 12. Evidence

- job `exec-1ddcddfec6744f6984034fb14ae8fce3` — T05 step `s1` ok; note: the original
  `.txt.gz` series matrix was parsed by `tmp/geo_prep.py` into a derived TSV first
  (`docs/ops-sop/_generated/verified_usage.json` → `TxtReader`).
- input `input/GSE10072_expr.tsv` (28 613 366 B, header `probe<TAB>GSM254625<TAB>…`)
  under `workspace/T05-GEO-differential-expression/`.
- validated fragment above: `operon_validate` → `valid: true`, order `["de"]`.
- `UNVERIFIED: no artifact md5 for a TxtReader-only output was captured; §11 is the
  coverage contract.`
- coverage link: `docs/ops-sop/INDEX.md`.
