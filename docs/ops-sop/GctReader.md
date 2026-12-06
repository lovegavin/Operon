---
id: GctReader
kind: reader
title: "Reader for .gct expression matrices; output is sample x gene"
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.reader.readers.gct_reader:GctReader
category: Data
env: core
verified_jobs: [exec-e898e361621340bea9d25788bce2e57e, exec-1ddcddfec6744f6984034fb14ae8fce3]
verified_tasks: [T05-GEO-differential-expression]
verified_verdict: full
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`GctReader` parses a GCT 1.2/1.3 gene-expression matrix (2 description columns +
one column per sample) and returns a dense `float32` form **transposed to
`[sample, gene]`**, with sample names taken from the GCT header
(`ALL_1`, `ALL_2`, …) and gene ids from the first column. It is the reader that
gives the Golub-style `.gct` file its real sample labels, so `limma_de`,
`t_test` and heatmaps label their columns correctly. Missing expression tokens are
`NaN`; there is no other numeric transform and no `encoders` ever attached — every
data column must be numeric or the file is rejected (`src/reader/readers/gct_reader.py:49-109`).

## 1. Identity and provenance

- kind `reader`, id `GctReader`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.reader.readers.gct_reader:GctReader`.
- declaring module `library/seed/src/reader/readers/gct_reader.py` (109 lines);
  no shared helper except the label helper `unique_labels`
  (`src/reader/readers/_labels.py:13-30`). The parser is self-contained, so line
  numbers here are the whole story.
- documentation sidecar `gct_reader.GctReader.md` (`documentation.status =
  generated`, sha256
  `7d8de90311f0ec606a7444a3cc50a85bda1d75ff2888a16489a766405feacd51`), summarized
  in `docs/ops-sop/_generated/descriptors/GctReader.json`.
- shipped by the `seed` library bundle.
- related readers a user confuses it with:
  - `ClsReader` — reads the *phenotype* file; its sample axis is `S1`…`Sn` and it
    cannot be joined to a GCT by name.
  - `TxtReader`/`CsvReader` — generic tabular readers for derived matrices.
  - `MtxReader` (10x) — sparse counts, different layout.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 (file `.gct`) | file is `n_rows` genes × (`n_cols` samples + 2 description columns); line 1 is `#1.2`/`#1.3`, line 2 the shape, line 3 the header | — | text | yes | `GCT reader requires exactly two dims, got {dims}` (`src/reader/readers/gct_reader.py:50-51`) |
| out | `["sample","gene"]` — **sample first**, the transpose of the file (`src/reader/readers/gct_reader.py:99-105`) | `sample`: header names, `builtin`; `gene`: first-column ids, `builtin` | none (no `representation` key) | — | `GCT reader: header has {n} columns, expected {k}` / `GCT reader: expected {n_rows} data rows, got {k}` |

The dims are positional: `sample_dim, gene_dim = dims` (`:52`). Declaring
`["gene","sample"]` silently transposes the result instead of failing, because the
reader never checks that the first dim is the sample axis.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | always | yes | `np.nan` (`src/reader/readers/gct_reader.py:104-108`) |
| `gene_description` | always | no | `{gene_id: description}` from column 2; a dict keyed by the *raw* gene id, so duplicates overwrite |
| `gct_version` | always | no | `"#1.2"` or `"#1.3"` exactly as in line 1 |
| `encoders` | **never** | declared optional | the contract advertises it, the implementation builds the `Form` directly and never encodes a column (`src/reader/readers/gct_reader.py:104-109`) |

`info_open` is `false`, so this closed set is final.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `encoders` | object | none | any mapping | optional | **accepted and ignored** — the reader never looks at it; all expression columns are required to be numeric anyway (`src/reader/readers/gct_reader.py:49`) | `params: Additional properties are not allowed ('bogus' was unexpected)` for unknown keys; `encoders` itself never fails |

Because `additionalProperties: false`, a misspelt parameter is a loud schema error
rather than a silent no-op — the opposite of `FastaReader`. The only accepted key
does nothing, so in practice the parameter table for this reader is empty.

### encoders

Declared for symmetry with the other table readers. `GctReader` never calls
`_table_common.encode_frame`/`table_form`; it builds the matrix with
`np.asarray(rows, dtype=np.float32).T` (`src/reader/readers/gct_reader.py:99`).
A non-numeric expression value therefore cannot be label-encoded — it is a hard
error (`GCT reader: non-numeric expression value in '<gene>'`, `:90-95`).

## 4. Code path

1. `read()` starts at `src/reader/readers/gct_reader.py:49` and checks the dim
   count first (`:50-51`), then binds `sample_dim, gene_dim` positionally (`:52`).
2. The whole file is read as UTF-8 text and split into lines (`:53-56`); an
   `OSError` is wrapped as `GCT reader: cannot read {path}: {exc}` (`:56`).
3. Structural checks: at least three lines (`:57-58`), version marker must be
   exactly `#1.2` or `#1.3` (`:59-61`), the shape line is whitespace-split and must
   yield two integers (`:62-66`).
4. The header line is **tab**-split and must have exactly `n_cols + 2` fields
   (`:67-71`); the two leading fields are discarded as `Name`/`Description` and
   `sample_ids = header[2:]` (`:72`) — this is where `ALL_1`…`ALL_25` come from.The
   name↔column binding is positional: sample *k* is whatever the header says at
   that position, and the data row's *k*-th value is that sample's expression.
5. Each data line is tab-split and must again have `n_cols + 2` fields (`:77-81`);
   field 0 is the gene id, field 1 the description (`:82-83`).
6. Values: an empty token or one of `na`, `nan`, `null`, `--` (case-insensitive for
   the words) becomes `NaN` (`:86-89`); anything else goes through `float()` and a
   failure raises `GCT reader: non-numeric expression value in {fields[0]!r}`
   (`:90-95`). Note the message quotes the **gene id**, not the offending token.
7. The row count must equal the declared `n_rows` (`:96-98`); the matrix is built
   gene-major and transposed: `data = np.asarray(rows, dtype=np.float32).T`
   (`:99`), i.e. `shape == (n_samples, n_genes)`.
8. Labels come from `unique_labels(sample_ids, …, "gct")` and
   `unique_labels(genes, …, "gct")` (`:100-103`), so duplicate sample names get a
   `#k` suffix. The `Form` is returned with `compact_numeric(data)` and the three
   `info` keys (`:104-109`).

Contract disagreement: the declared output advertises `encoders` (optional) but no
code path can produce it; and `labels` in the descriptor are builtin for both dims,
yet the reader accepts any rule string without validating it (unlike
`FastaReader`), so `labels={"sample": "row"}` is **silently** treated as
`builtin` — `read()` simply ignores the `labels` argument entirely
(`src/reader/readers/gct_reader.py:49`).

## 5. Mathematics

No statistical transformation. The reader performs parsing, type coercion and one
matrix transpose:

$$
X^{\text{out}}_{s,g} = \bigl(X^{\text{file}}\bigr)^{\mathsf T}_{g,s},
\qquad
X^{\text{file}}_{g,s} =
\begin{cases}
\mathrm{NaN} & \text{token} \in \{\varepsilon,\texttt{na},\texttt{nan},\texttt{null},\texttt{--}\}\\
\mathrm{float}(\text{token}) & \text{otherwise}
\end{cases}
$$

with $X^{\text{out}} \in \mathbb{R}^{n_{\text{samples}} \times n_{\text{genes}}}$,
`dtype float32`.

- Coercion: Python `float()` on the stripped token, so scientific notation and
  signed values are accepted; `inf` is accepted by `float()` and survives into the
  matrix (it is not treated as missing).
- Missing values are `NaN` and the exported `info.missing_code = NaN` tells
  downstream code to mask them; nothing imputes.
- No normalisation, no log transform, no gene/sample filtering. `log_transform`
  is a separate downstream step (this is how `T05` used it: GCT → `log_transform`).
- Row order is preserved from the file for genes and from the header for samples;
  a downstream operator that assumes "samples in the order of the `.cls`" must be
  given the GCT header order — the two files are *not* checked against each other.
- Degrees of freedom: none. Dimension bookkeeping is the only invariant:
  `len(labels["sample"]) == n_cols` and `len(labels["gene"]) == n_rows`.

## 6. Preconditions and failures

| precondition | violated behaviour |
| --- | --- |
| exactly two `dims` | loud: `GCT reader requires exactly two dims, got [...]` |
| first dim is the sample axis | **silent**: swapped dims produce a transposed form |
| file readable UTF-8 | loud: `GCT reader: cannot read …` / `UnicodeDecodeError` |
| ≥3 lines | loud: `GCT reader: file has fewer than 3 lines` |
| line 1 is `#1.2`/`#1.3` | loud: `GCT reader: unsupported version line '#1.3.1'` |
| line 2 parses as two ints | loud: `GCT reader: invalid shape line '…'` |
| header has `n_cols+2` tab fields | loud: `GCT reader: header has {n} columns, expected {k}` |
| every data row has `n_cols+2` tab fields | loud: `GCT reader: data row has {n} columns, expected {k}` |
| every value numeric or a missing token | loud: `GCT reader: non-numeric expression value in '<gene>'` |
| row count equals the declared `n_rows` | loud: `GCT reader: expected {n} data rows, got {k}` |
| unique sample/gene ids | **silent**: renamed with `#k` by `unique_labels` |
| `labels` argument | **silent**: ignored entirely |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `GCT reader requires exactly two dims, got ['sample']` | 1-D source | declare both dims |
| `GCT reader: cannot read in/x.gct: [Errno 2] No such file or directory: '…'` | wrong path | fix `source.path` |
| `GCT reader: file has fewer than 3 lines` | truncated file | re-export |
| `GCT reader: unsupported version line '#1.2 '` | stray characters after the marker (the strip only removes whitespace at both ends — a BOM survives) | rewrite line 1 as `#1.2` |
| `GCT reader: invalid shape line '28613 48'` | non-integer shape | fix line 2 |
| `GCT reader: header has 50 columns, expected 48` | sample count in line 2 disagrees with the header | fix the shape line |
| `GCT reader: data row has 49 columns, expected 50` | ragged row (often a tab inside a description) | quote/repair the row |
| `GCT reader: non-numeric expression value in '1007_s_at'` | a token like `1.2e` or a comment | clean the matrix |
| `GCT reader: expected 28613 data rows, got 28612` | missing final row | re-export |

SILENT cases:

1. **Duplicate gene ids** become `GENE#1` in `labels["gene"]` while
   `info.gene_description` still maps the naked id; a join on `gene_description`
   by label then misses (`src/reader/readers/_labels.py:13-30`).
2. **`labels` is ignored** (`src/reader/readers/gct_reader.py:49`), so a workflow
   that tries to re-label the gene axis gets the file's ids anyway.
3. **`inf`/`-inf`** pass `float()` and are not masked as missing.
4. **A GCT whose header order differs from the `.cls` order** reads fine and only
   corrupts the statistics downstream — nothing in the reader compares the two.

## 7. Complexity

Let $n_s$ = samples, $n_g$ = genes, $F = n_s n_g$ cells.

- Time: $O(F + n_g)$ — one `float()` per cell plus the transpose copy
  (`src/reader/readers/gct_reader.py:85-99`); the dominant term is the Python loop
  over $F$ cells.
- Space: the file text ($\approx 8$–$12$ bytes per cell), the gene-major Python
  list `rows` ($8F$ bytes for boxed floats plus list overhead), and the final
  `float32` matrix ($4F$ bytes). Peak is roughly $3\times$ the matrix.
- Practical caps: the reference file `Leukemia_hgu95av2.trim.gct` is
  2.87 MB / 7 129 genes × 72 samples and reads instantly; `GSE10072_expr.tsv`-class
  matrices (28 MB) are still fine. A 20 000 × 1 000 GCT ($2\times10^7$ cells) needs
  seconds and $\sim$80 MB peak — beyond that, split or pre-filter.
- `memory_modes: ["full"]`: no streaming; no spill for the parse.

## 8. Environment

- environment `core`, no declared dependencies, no external binaries, no network.
- CPU only (`supports_cuda: false`); NumPy only.
- memory mode `full`.
- prepare command: `operon env prepare core`. This host currently reports
  `isolated environment 'core' is not installed; configure OPERON_ENV_CORE …` —
  host configuration, identical for all eight readers in this set.

## 9. Canonical usage

```json
{"schema_version": 2, "name": "Golub GCT into log space", "base_dir": "T05-GEO-differential-expression",
 "nodes": [
  {"id": "gct", "kind": "source", "title": "Golub GCT", "position": {"x": 0, "y": 0},
   "params": {}, "input_count": 0,
   "source": {"reader": "GctReader", "path": "input/Leukemia_hgu95av2.trim.gct",
              "dims": ["sample", "gene"], "labels": {}, "args": {}}},
  {"id": "logt", "kind": "operator", "title": "log_transform", "position": {"x": 300, "y": 0},
   "params": {}, "input_count": 1, "operator": "log_transform"}],
 "edges": [{"id": "e1", "source": "gct", "sourceHandle": "out", "target": "logt", "targetHandle": "in-0"}],
 "memory": {"enabled": true}}
```

`operon_validate` returns `valid: true` with edge `compatible`; the planner fills
`args = {}` (no defaults to inject) and `log_transform` defaults
`{"base": 2, "pseudocount": 1}`. Real execution evidence: job
`exec-e898e361621340bea9d25788bce2e57e` (step `s2`, GCT read) and
`exec-1ddcddfec6744f6984034fb14ae8fce3`.

| do | don't |
| --- | --- |
| `dims: ["sample","gene"]` | `["gene","sample"]` (silently transposes) |
| pair the GCT with an explicit `sample<TAB>group` table | assume `ClsReader`'s `S1`…`Sn` match the GCT header |
| check `data.shape == (n_samples, n_genes)` before statistics | trust the declared shape line alone |
| let `log_transform` do the log step | pre-log the values and log again |
| keep `Gene Description` for reports via `info.gene_description` | expect it to survive duplicate gene ids |

## 10. Pitfalls

1. **`limma_de` complains about unknown sample labels.** Symptom:
   `metadata: group column 'class' not found`. Root cause: `ClsReader` was used as
   the group table; its sample labels are `S1`…`Sn`, the GCT's are `ALL_1`…, and
   nothing reconciles them (`src/reader/readers/gct_reader.py:72`). Fix: read
   `Leukemia_groups.tsv` with `TxtReader`/`CsvReader` and map explicitly.
   `zh: GCT 的样本名来自表头，ClsReader 是 S1..Sn，二者对不上。`
2. **Transposed results.** Symptom: heatmaps look 72 × 7 129 instead of the
   reverse. Root cause: `dims` declared as `["gene","sample"]`
   (`src/reader/readers/gct_reader.py:52`). Fix: sample first.
3. **`non-numeric expression value in 'GENE'` where the value looks numeric.**
   Symptom: error names a gene, not the bad token. Root cause: the message quotes
   `fields[0]` (`:90-95`). Fix: inspect that gene's row; a common cause is a
   trailing `#` comment or an `NA,` cell.
4. **`unsupported version line '#1.3'`-adjacent failures with a BOM.** A UTF-8 BOM
   before `#1.3` makes `version` equal `'\ufeff#1.3'`; `read_text(encoding="utf-8")`
   does not strip it (`src/reader/readers/gct_reader.py:54-61`). Fix: save as
   UTF-8 without BOM. `zh: BOM 会让版本行校验失败。`
5. **`gct_version` unused.** Nothing validates that the file really is 1.2 vs 1.3
   beyond the marker line; the two are parsed identically.

## 11. Pre-submit checklist

- [ ] `source.reader` is `GctReader`, `dims == ["sample","gene"]`, `labels: {}`.
- [ ] expected shape `(n_samples, n_genes)` with `n_samples == header fields - 2`.
- [ ] `info.gct_version` is `#1.2`/`#1.3`; `set(info.gene_description) == set(labels["gene"])`
      except for duplicate ids.
- [ ] sanity: the number of `NaN` cells matches the number of missing tokens; a
      second read of the same file gives identical labels.
- [ ] the group table for downstream tests comes from a separate reader.

## 12. Evidence

- jobs `exec-e898e361621340bea9d25788bce2e57e`,
  `exec-1ddcddfec6744f6984034fb14ae8fce3`
  (`docs/ops-sop/_generated/verified_usage.json` → `GctReader`, note `s2 ok`).
- input `input/Leukemia_hgu95av2.trim.gct` (2 869 334 B) under
  `workspace/T05-GEO-differential-expression/`; step `s2` of the T05 route.
- `UNVERIFIED: no md5 of a GctReader-only artifact was captured here; the §11
  shape/label checks are the coverage contract.`
- coverage link: `docs/ops-sop/INDEX.md`.
