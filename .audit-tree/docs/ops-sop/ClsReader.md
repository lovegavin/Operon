---
id: ClsReader
kind: reader
title: Reader for GSEA .cls categorical phenotype files
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.reader.readers.cls_reader:ClsReader
category: Data
env: core
verified_jobs: [exec-e898e361621340bea9d25788bce2e57e, exec-1ddcddfec6744f6984034fb14ae8fce3]
verified_tasks: [T05-GEO-differential-expression]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`ClsReader` parses a GSEA `.cls` categorical phenotype file (48 samples, two
classes, integer class indices) into one dense 2-D form `[sample, feature]` with
exactly one numeric column whose name is `feature_label` (default `class`); the
sample axis is labelled positionally `S1`…`Sn`, never from the file, and the class
names are stored inside a label encoder in `info.encoders` so that
`limma_de`/`t_test` can recover `ALL`/`AML` through `group_values`
(`src/reader/readers/cls_reader.py:13-18`, `src/reader/readers/_gsea_common.py:136-165`).
The caller must guarantee that the class column of the file contains **0-based
integers** and that the sample order in the `.cls` matches the sample order of the
expression matrix; a `.cls` that lists class *names* (the most common GEO/GSEA
export) is rejected loudly. Do **not** use it to recover sample names or to pair
with a `.gct` by name — use `GctReader`'s header labels plus an explicit groups
table for that.

## 1. Identity and provenance

- kind `reader`, id `ClsReader`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.reader.readers.cls_reader:ClsReader`.
- declaring module `library/seed/src/reader/readers/cls_reader.py` (66 lines); the
  parsing and form assembly live in the shared helper
  `library/seed/src/reader/readers/_gsea_common.py` (165 lines), which is also used
  by `GctReader`-adjacent GSEA readers (`RNK`).
- documentation sidecar `cls_reader.ClsReader.md` (descriptor
  `documentation.status = generated`, sha256
  `cd3ceb916a327b4ec8c47767887388f6f34b6a7130ff2420877ec60c992d95d0`), summarized
  in `docs/ops-sop/_generated/descriptors/ClsReader.json`.
- shipped by the `seed` library bundle (`library/seed/reader_index.json`).
- related readers a user confuses it with:
  - `GctReader` — reads the expression matrix; its sample axis carries real GEO
    sample ids from the GCT header, whereas `ClsReader` produces `S1`…`Sn`.
  - `TxtReader` / `CsvReader` — the supported way to read a derived
    `sample<TAB>group` table (what `T05` actually did for the grouping).
  - `RNK` reader (`rnk_reader`) — same helper module, but a ranked list, not a
    phenotype vector.

## 2. Ports, forms and metadata (machine truth)

Readers are source nodes: they have no input ports, one implicit output. The
`in-0` row below describes the file the reader consumes.

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | declared input is `[sample, feature]`; the row is the `.cls` file itself (`.cls.gz` accepted through the generic decompressor) | `sample: builtin`, `feature: builtin` (`src/reader/readers/cls_reader.py:52-53`); `builtin` for the feature axis is inert because the column name comes from `feature_label`, not from a header | dense text file, 3 logical lines minimum | yes — a source node must name one file; there is no port count to get wrong | `CLS reader requires exactly two dims, got {dims}` when the node declares ≠2 dims (`src/reader/readers/_gsea_common.py:143-144`) |
| out (implicit form, name = source node id) | `[sample, feature]` with `feature` length 1 | `sample`: `S1`…`Sn`; `feature`: `{<feature_label>: 0}` | dense `float32` (`CompactNumeric`), no NaN | — | — |

Output `info` written (all keys are declared except `classes`, `n_samples`,
`n_classes`, which are the `info_extra` payload):

| info key | written by | required | semantics |
|----------|-----------|----------|-----------|
| `missing_code` | `table_form` (`src/reader/readers/_table_common.py:81`) | yes | `np.nan`; the single data column never contains it |
| `encoders` | `encode_frame` (`src/reader/readers/_table_common.py:53-58`, attached at `:82`) | optional | `{feature_dim: {<feature_label>: LabelEncoder}}`; `encoder.mapping` maps `"ALL"→0`, `"AML"→1` in **first-appearance order**, `encoder.inverse` maps back |
| `classes` | `phenotype_form` (`src/reader/readers/_gsea_common.py:161-165`) | yes | class names in the order written on the `#` line, i.e. `classes[k]` is the k-th class the header declares |
| `n_samples` | same | yes | number of samples (`len(samples)`) |
| `n_classes` | same | yes | number of class names (`len(classes)`) |

`info` keys **read** by downstream operators (this reader writes them, nothing
here reads them): `encoders` is consumed by `group_values`
(`library/seed/src/task/step/steps/_ext_common.py:81-86`), which calls
`inverse_transform` and turns the integer codes back into `ALL`/`AML` strings.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `encoders` | object | `{}` (schema has no default; implementation falls back to an empty mapping at `src/reader/readers/_gsea_common.py:155`) | mapping `column name → encoder name`; the only registered encoder is `labelencoder` (`src/reader/readers/_encoder.py:43-45`) | no | selects the encoder class used for the phenotype column; `{"class": "labelencoder"}` and `{"all": "labelencoder"}` are equivalent | `CLS reader: 'encoders' must be a mapping` for a non-mapping (`src/reader/readers/_table_common.py:67-68`); `Unknown encoder 'foo'. Available: ['labelencoder']` for an unknown name (`src/reader/readers/_encoder.py:47-51`) |
| `feature_label` | string | `class` | any non-empty string after stripping (`minLength: 1` in the schema) | no | name of the single output column on the `feature` axis; downstream steps address the group column by this exact label | `CLS reader: feature_label must not be empty` for `""`/whitespace (`src/reader/readers/_gsea_common.py:148-150`); a non-string is rejected earlier by the schema as `params.feature_label: 'x' is not of type 'string'` |

### feature_label

`feature_label = str(args.get("feature_label", "class")).strip()`
(`src/reader/readers/_gsea_common.py:148`) is used twice: as the DataFrame column
name (`:151`) and as the column label (`:159`). Because the label ends up in
`Form.labels[feature_dim]`, `limma_de` with `params.group_label: ALL` and
`feature_label: "condition"` will fail with `metadata: group column 'ALL' not
found` (`library/seed/src/task/step/steps/_ext_common.py:74-76`); keep the two in
sync.

### encoders

There is exactly one non-numeric column, so the generic per-column dispatch does
all the work: the values are `"ALL"`/`"AML"` strings, `to_numpy(dtype=np.float64)`
raises, and the configured encoder is fitted on the string list
(`src/reader/readers/_table_common.py:44-57`). `labelencoder` assigns codes in
first-appearance order (`src/reader/readers/_encoder.py:25-30`), **not**
alphabetically and **not** in `#`-line order — see §5.

## 4. Code logic (step by step)

1. The reader is selected by extension `.cls` (or `.cls.gz`, see step 2) and
   `read()` immediately hands everything to the shared helper:
   `return phenotype_form(path, dims, labels, args, "CLS")`
   (`src/reader/readers/cls_reader.py:65-66`). No state, no probe call here.
2. Compression is handled once, before `read()`: because `handles_compression`
   is `False` (`src/reader/readers/cls_reader.py:51`) `read_source()` wraps the
   path in `_decompressed()` (`src/reader/__init__.py:171-173`), which un-gzips
   `.gz`/`.bz2`/`.xz` into a temporary file that keeps the `.cls` suffix
   (`src/reader/__init__.py:115-134`). A corrupt archive fails with
   `Could not decompress {path}: {exc}`.
3. `phenotype_form()` checks the dimensionality first:
   `if len(dims) != 2: raise ReaderError(f"{source} reader requires exactly two dims, got {dims}")`
   (`src/reader/readers/_gsea_common.py:143-144`). Everything else is parsed
   afterwards, so a 3-axis declaration never reaches the parser.
4. `parse_phenotype()` reads the file as UTF-8 with BOM tolerance and drops blank
   lines (`src/reader/readers/_gsea_common.py:79`); fewer than three non-empty
   lines is an error (`:80-81`).
5. Header line: split on whitespace, accept 2 or 3 fields (GSEA writes
   `<n_samples> <n_classes> 1` at the end, `:83-88`), parse the first two as
   ints (`:89-92`, failure → `invalid header` at `:93`), require both positive
   (`:94-95`).
6. Class line: must start with `#` (`:97-101`); `classes = class_line[1:].split()`
   (`:102`); the count must equal `n_classes` (`:103-106`) and names must be
   unique (`:107-108`).
7. Sample codes: all remaining non-blank lines are whitespace-split into one flat
   token list (`:110-112`), the count must equal `n_samples` (`:113-116`); every
   token must parse as `int` (`:118-124`) and lie in `0..n_classes-1`
   (`:125-129`). `sample_classes` stores the class **name** per sample, i.e.
   `classes[code]` (`:130`).
8. Sample ids are synthesised positionally: `samples = [f"S{i + 1}" for i in
   range(n_samples)]` (`src/reader/readers/_gsea_common.py:132`). The file never
   contributes a sample name.
9. `feature_label` is resolved and validated (`:148-150`), then a one-column
   DataFrame of class-name **strings** is built (`:151`).
10. `table_form()` (`src/reader/readers/_table_common.py:62-85`) encodes the
    column: numeric columns pass through untouched, this string column is fitted
    with the encoder named by `encoders`, and the fitted object is stored at
    `info["encoders"][feature_dim][column]` (`:35-59`, `:81-82`).
11. Labels: the row labels are supplied as `row_labels=samples` and the column
    labels as `col_labels=[feature_label]` (`src/reader/readers/_gsea_common.py:156-160`),
    then mapped through `labels_for()` (`src/reader/readers/_table_common.py:15-32`).
    With the declared `builtin` rules this is the identity (`unique_labels`), so
    `labels["sample"] == {"S1": 0, ..., "S48": 47}`.
12. Assembly: `Form(data=compact_numeric(data), dims=list(dims), labels=..., info=...)`
    (`src/reader/readers/_table_common.py:85`); the engine then re-validates the
    form against the declared contract (`src/reader/__init__.py:186-188`).
13. `probe()` is defined for admission-time sizing and **parses the whole file**
    (`src/reader/readers/cls_reader.py:56-63`); it reports `shape=(n,1)`,
    `dtype="float32"`, `dense_bytes=4n`. A malformed `.cls` therefore fails at
    admission, with the same error text as `read()`.

**Contract disagreement (first-class finding):** the descriptor declares
`contracts.output.labels = []` and `dims = []` (`src/reader/readers/cls_reader.py:30-41`),
so the planner cannot know that the feature axis carries a column literally named
`class`. A downstream `limma_de` that requires `labels_any: class` therefore
compiles with edge status `unknown` / `需要字段 class`; the requirement is only
enforced at run time by `group_values` (`library/seed/src/task/step/steps/_ext_common.py:74-78`).
Do not read the absence of a compile error as proof that the group column exists.

## 5. Mathematics

No mathematical transformation: the reader performs parsing, categorical
encoding and label assignment only. The exact rules are:

**Type coercion of the data.** The phenotype column is parsed as class *names*
(`classes[code]`, `src/reader/readers/_gsea_common.py:130`) and those strings are
label-encoded into `float32` codes by `LabelEncoder.fit_transform`
(`src/reader/readers/_encoder.py:25-30`):

$$ c_i = \operatorname{index}\bigl(s_i,\ \operatorname{order}(s_1,\dots,s_n)\bigr),\qquad
   \operatorname{order}(\cdot) = \text{first-appearance order of distinct names} $$

so for the Golub file (`ALL` ×24 then `AML` ×24) the mapping is
`{"ALL": 0, "AML": 1}`. The order is **first appearance in sample order**, not the
`#`-line order: if the samples started with AML, the mapping would be
`{"AML": 0, "ALL": 1}` while `info.classes` would still read `["ALL", "AML"]`.
Consequently the numeric code `k` in the matrix must be interpreted through
`inverse_transform`, never as `classes[k]`. This is the single most important
semantic difference between this reader and a raw numeric `.cls`.

**Shape and dtype.** `data` is `(n_samples, 1)` `float32` after
`np.stack(..., axis=1)` and `compact_numeric()` (`src/reader/readers/_table_common.py:44-59`,
`:85`). There is no missing value: every sample must carry a class, and `NaN` is
never produced, so `missing_code = np.nan` is nominal.

**Label assignment.** Row labels are the synthesised ids `S1..Sn`
(`src/reader/readers/_gsea_common.py:132`), mapped to positions 0..n−1 by
`unique_labels` (`src/reader/readers/_labels.py:13-30`); the feature axis is the
single label `<feature_label> → 0`. Both are pure relabelling, so
`labels[dim][name]` is the integer row/column index used by every downstream
operator.

**Degrees of freedom / guards.** None: no statistics are computed. The only
numerical guard is the integer range check `0 <= code < n_classes`
(`src/reader/readers/_gsea_common.py:125-129`), which makes an out-of-range class
index loud instead of producing a negative/oversized code.

**Interpretation.** The form is a design matrix column: 48 rows, one 2-level
factor. With `limma_de`'s `group_values` the codes are inverted back to strings and
then mapped to `group_map` (dense codes in metadata sample order,
`library/seed/src/task/step/steps/_ext_common.py:95-110`), so `group_a: ALL`,
`group_b: AML` works regardless of which class happened to appear first.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
|---|---|
| exactly two dims in the source node (`[sample, feature]`) | `ReaderError` before any parsing, `CLS reader requires exactly two dims, got …` |
| ≥3 non-empty lines | `ReaderError` |
| header `<n_samples> <n_classes> [1]` with positive integers | `ReaderError` |
| second non-empty line starts with `#` and lists exactly `n_classes` unique names | `ReaderError` |
| exactly `n_samples` whitespace-separated integer codes, each `0 ≤ code < n_classes` | `ReaderError` |
| class codes are **integers**, not names | loud error naming sample 1 (the GEO `.cls` that stores `ALL AML` strings) |
| sample order in the `.cls` equals the matrix column order | **SILENT** wrong grouping (§6 SILENT 1) |
| the `.cls` class order equals the encoder order | **SILENT** mislabelled classes if read positionally (§6 SILENT 2) |
| file is UTF-8 | `UnicodeDecodeError` propagates from `read_lines` (uncaught by the reader) |

| error message (verbatim) | cause | fix |
|---|---|---|
| `CLS reader requires exactly two dims, got {dims}` | node declares 1 or 3 dims | declare `dims: [sample, feature]` |
| `CLS reader: file has fewer than 3 non-empty lines` | truncated/empty file (`src/reader/readers/_gsea_common.py:81`) | provide the full 3-line file |
| `CLS reader: header must be '<n_samples> <n_classes>' optionally followed by 1, got {lines[0]!r}` | extra header fields (`:86-88`) | keep at most a trailing `1` |
| `CLS reader: invalid header {lines[0]!r}` | non-integer counts (`:93`) | fix the first line |
| `CLS reader: sample and class counts must be positive` | `0`/negative count (`:95`) | fix the header |
| `CLS reader: second line must start with '#' and list class names` | missing `#` (`:100`) | prefix the class line with `# ` |
| `CLS reader: expected {n_classes} class names, got {len(classes)}` | class count mismatch (`:105`) | align header and `#` line |
| `CLS reader: duplicate class names in {classes!r}` | same name twice (`:108`) | rename one class |
| `CLS reader: expected {n_samples} sample class indices, got {len(tokens)}` | wrong number of codes (`:115`) | one code per sample |
| `CLS reader: sample {i + 1} class index {token!r} is not an integer` | names instead of indices (`:123`) — the canonical Golub `.cls` failure | derive a numeric `.cls` (see §9) |
| `CLS reader: sample {i + 1} class index {code} is outside 0..{n_classes - 1}` | code ≥ n_classes (`:127-128`) | renumber 0-based |
| `CLS reader: feature_label must not be empty` | `feature_label: "  "` (`:150`) | give a non-empty name |
| `CLS reader: 'encoders' must be a mapping` | `encoders: "all"` (`_table_common.py:68`) | pass a mapping |
| `Unknown encoder 'x'. Available: ['labelencoder']` | unsupported encoder name (`_encoder.py:47-51`) | use `labelencoder` |
| `Could not decompress {path}: {exc}` | corrupt `.gz` (`src/reader/__init__.py:133`) | re-download or gunzip manually |

Silent-wrong-answer boundaries (no exception raised):

1. **SILENT** — positional sample ids. `S1..Sn` are generated in file order
   (`src/reader/readers/_gsea_common.py:132`), and nothing checks them against the
   matrix. If the `.cls` lists samples in a different order than the expression
   matrix columns, the row labels still align (both are 1..n) but the class per
   sample is wrong, and every downstream test silently compares the wrong groups.
   Check by counting `n_samples` against the matrix width and confirming the file
   was exported with the same sample order.
2. **SILENT** — code order ≠ `info.classes` order. Codes follow first appearance
   (`src/reader/readers/_encoder.py:25-30`); reading `data[:, 0]` as
   `classes[code]` gives the wrong group whenever the first sample is not of the
   first class. Always go through `info.encoders[feature_dim][feature_label]`.
3. **SILENT** — the file's sample ids are discarded. Anything that would let you
   join the phenotype to a `.gct` by name is gone; a `.gct`/`.cls` pair whose
   sample orders differ cannot be detected from the forms.

## 7. Complexity and resources

- Time: `O(L)` for reading `L` lines plus `O(n_samples)` for token parsing and
  `O(n_classes)` for the class list — one pass, no sorting. `probe()` pays the
  same `O(L + n)` cost once at admission (`src/reader/readers/cls_reader.py:56-63`),
  so a malformed file is rejected before the job starts.
- Space: the token list is `O(n_samples)` Python strings, then one `float32`
  column; the dense form is `4·n_samples` bytes (48 samples → 192 B). `probe()`
  reports exactly `len(samples) * 4` (`:62`), which is what the memory manager
  admits.
- Practical caps: a `.cls` is tiny (GSEA’s largest phenotype files are `O(10^4)`
  samples, i.e. tens of kB); the 20-port graph limit is irrelevant here because a
  reader is a source node with no input ports (`operon/planning/graph_models.py:67`).
- No GPU, no threads, no chunking: `memory_modes = ["full"]`.

## 8. Environment, dependencies, resources

- environment `core` (descriptor `resources.environment = "core"`); the reader is
  loaded by the built-in interpreter, no isolated env and no package pins
  (`dependencies` is absent from the descriptor).
- runtime imports: `pandas` (through `_gsea_common.phenotype_form`,
  `src/reader/readers/_gsea_common.py:151`) and `numpy`, both shipped with the
  application; the reader itself imports only `pathlib` and the helpers
  (`src/reader/readers/cls_reader.py:2-8`).
- external binaries/resources: none. No network endpoint, no catalog id.
- CPU only (`supports_cuda = false`). No GPU code path exists.
- prepare command: nothing to install. Validate with
  `operon_workflow_check_environment`; if it reports
  `isolated environment 'core' is not installed; configure OPERON_ENV_CORE with its Python executable`
  that is a host configuration problem, not a missing dependency of this reader.
- degradation: none — there is nothing optional to degrade to.

## 9. Recommended usage (verified recipes)

The canonical shape is the one that ran in `T05-GEO-differential-expression`: a
`.cls` source node feeding the second port of `limma_de`, with the expression
matrix on the first port. Paths are relative to `base_dir`; `dims`/`labels` must
sit **inside** `source` (`docs/frontend/05-data-models.md:55-70`).

```json
{
  "schema_version": 2,
  "name": "Golub phenotype into limma",
  "base_dir": "T05-GEO-differential-expression",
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
     "params": {"feature_dim": "feature", "sample_dim": "sample",
                "group_label": "class", "group_a": "ALL", "group_b": "AML"},
     "input_count": 2, "operator": "limma_de"}
  ],
  "edges": [
    {"id": "e1", "source": "expr", "sourceHandle": "out", "target": "de", "targetHandle": "in-0"},
    {"id": "e2", "source": "labels", "sourceHandle": "out", "target": "de", "targetHandle": "in-1"}
  ],
  "memory": {"enabled": true}
}
```

The `.cls` that works is the derived numeric one (`workspace` copy:
`input/Leukemia_numeric.cls`, 48 samples, classes `ALL`/`AML`):

```
48 2 1
# ALL AML
0 0 ... 0 1 1 ... 1
```

The original GEO file (`input/Leukemia.cls`) stores the names `ALL`/`AML` and is
rejected with `CLS reader: sample 1 class index 'ALL' is not an integer`; `T05`
derived the numeric file with a small pre-processing script and read it here. Keep
`feature_label` at its default `class` unless you also change `group_label` in the
consumer.

Proving jobs: `exec-e898e361621340bea9d25788bce2e57e` (`T05` step `s3`, read of
`Leukemia.cls`/derived numeric file) and `exec-1ddcddfec6744f6984034fb14ae8fce3`
(the route that consumed the phenotype through `limma_de`). The recorded note for
`s3` is explicit: the class names had to be turned into indices, and the grouping
was carried by a separate `Leukemia_groups.tsv` because sample ids are positional.

| do | don't |
|---|---|
| convert class names to 0-based integer codes before reading | point `ClsReader` at a `.cls` whose third line is `ALL AML …` |
| keep the `.cls` sample order identical to the matrix column order | reorder the matrix columns without rewriting the `.cls` |
| read the group column by `feature_label` (`class`) | hard-code `group_label: ALL` with a renamed `feature_label` |
| derive a separate groups table when names are needed | expect `S1..Sn` to match GEO accessions |
| use it for two-group designs consumed by `limma_de`/`t_test` | use it for >2-group ANOVA unless the consumer supports it |

## 10. Pitfalls

1. **Symptom:** `CLS reader: sample 1 class index 'ALL' is not an integer`.
   **Root cause:** GSEA `.cls` files come in two flavours; this reader only accepts
   the numeric flavour (`src/reader/readers/_gsea_common.py:118-124`).
   **Fix:** map the names to `0..k-1` in a pre-processing step and keep the
   `# ALL AML` line as the legend (verified in `T05`).
   `zh:` 带类名的 .cls 读不了，先转成 0/1 数字版。
2. **Symptom:** the DE table is nonsense/empty although the graph runs.
   **Root cause:** `S1..Sn` are positional (`src/reader/readers/_gsea_common.py:132`);
   a matrix whose columns are in a different order silently pairs classes with the
   wrong samples.
   **Fix:** regenerate the `.cls` from the matrix header order; cross-check
   `n_samples` against the matrix width.
   `zh:` 样本名是位置绑定的 S1..Sn，顺序错就全错，且不报错。
3. **Symptom:** `metadata: group column 'ALL' not found`.
   **Root cause:** the consumer addresses the column by `group_label`, which must
   equal `feature_label` (`src/reader/readers/_gsea_common.py:148-159`).
   **Fix:** set both to `class` (default) or both to your custom name.
4. **Symptom:** pairing `ClsReader` with `GctReader` fails on names.
   **Root cause:** `GctReader` labels the sample axis from the GCT header
   (`ALL_1`…), `ClsReader` from positions (`S1`…); there is no name overlap.
   **Fix:** read a `sample<TAB>group` table with `TxtReader` for grouping, or add a
   groups table keyed by the GCT header names (this is what the verified route
   did).
   `zh:` GCT 用表头样本名，CLS 用 S1..Sn，名字对不上，分组另读表。
5. **Symptom:** compile shows edge status `unknown` with `需要字段 class`.
   **Root cause:** the reader declares `labels: []`/`info: {}`, so the planner
   cannot resolve `labels_any` (`src/reader/readers/cls_reader.py:30-41`).
   **Fix:** ignore the `unknown` status but run once to confirm; a missing column
   surfaces at run time as `metadata: group column 'class' not found`.
6. **Symptom:** `CLS reader: expected 48 sample class indices, got 47`.
   **Root cause:** codes wrapped onto extra lines are fine, but a missing/extra
   token is not (`src/reader/readers/_gsea_common.py:110-116`).
   **Fix:** count tokens, not lines; the parser flattens all remaining lines.

## 11. Pre-submit checklist

- [ ] `operon_validate` reports the source node ready; `dims` is exactly
      `[sample, feature]` and lives inside `source`.
- [ ] `operon_workflow_check_environment` reports `ClsReader` ready (env `core` on
      a configured host).
- [ ] the `.cls` third line is integers only; header `<n> <k> [1]`; `#` line has
      exactly `k` names.
- [ ] expected output: shape `(n_samples, 1)` `float32`, sample labels
      `S1…S48`, feature label `class`, `info.classes == ["ALL","AML"]`.
- [ ] sanity: `n_samples` equals the expression matrix width; each class has a
      plausible count (Golub: 24/24).
- [ ] if a groups table is used downstream, its row order equals `S1..Sn`.

## 12. Evidence

- `exec-e898e361621340bea9d25788bce2e57e` — `T05-GEO-differential-expression`
  step `s3`: read of the Golub phenotype; the derived numeric `.cls` is what made
  the read succeed.
- `exec-1ddcddfec6744f6984034fb14ae8fce3` — the `T05` differential-expression route
  that consumed this form through `limma_de`.
- Input file actually used: `T05-GEO-differential-expression/input/Leukemia_numeric.cls`
  (212 B), derived from `input/Leukemia.cls` (same content with `ALL`/`AML`
  names).
- md5 of the derived file: UNVERIFIED — the file lives in the runtime workspace,
  not in the repository, and `docs/ops-sop/_generated/verified_usage.json` records
  no digest.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `ClsReader`.
