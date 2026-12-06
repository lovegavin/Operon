---
id: GmtReader
kind: reader
title: Reader for .gmt gene-set files
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.reader.readers.gmt_reader:GmtReader
category: Data
env: core
verified_jobs: [exec-3ebdbcd33f6f478ab996e46633e8b96d, exec-1ddcddfec6744f6984034fb14ae8fce3]
verified_tasks: [T05-GEO-differential-expression]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`GmtReader` turns a `.gmt` gene-set file (one set per line: name, description, then
member genes) into a dense binary form `[gene, gene_set]` where entry $(g,s)=1$
iff gene $g$ belongs to set $s$. Gene ids come from the file, ordered by **first
appearance** across all lines; set names come from the first field of each line.
It has **no parameters at all** (`parameters_schema` is empty and
`additionalProperties: false`) and the label rules must be left at their declared
`builtin` values — the reader's dimensions are only meaningful when the gene axis
carries real symbols, so an `auto` re-label silently destroys the join that
downstream `gsea` performs (`src/reader/readers/gmt_reader.py:111-145`).

## 1. Identity and provenance

- kind `reader`, id `GmtReader`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.reader.readers.gmt_reader:GmtReader`.
- declaring module `library/seed/src/reader/readers/gmt_reader.py` (145 lines);
  first line of the shipped source is the canonical path comment
  (`# src/reader/readers/gmt_reader.py`), so line numbers cited here are exact for
  both the generated dump and the repo copy. No shared helper is used — the label
  resolution is inlined in `read()` (`:125-133`).
- documentation sidecar `gmt_reader.GmtReader.md` (`documentation.status =
  generated`, sha256
  `3b23a0e7fcc055218b9fb52d76b30ab0390fc8fe7aa582c0cdc0dde2f721f09c`), summarized
  in `docs/ops-sop/_generated/descriptors/GmtReader.json`.
- shipped by the `seed` library bundle; declares a custom `probe`
  (`:102-109`), which is why the engine can size the result before reading.
- related readers a user confuses it with:
  - `RNK` reader — the ranked list that `gsea` needs on its **other** input.
  - `TxtReader`/`CsvReader` — cannot represent a variable-length set file.
  - `GctReader` — expression values, not memberships.

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 (file `.gmt`) | one line per set, tab-separated, variable arity: `name<TAB>description<TAB>gene…` | — | text | yes | `GMT reader requires exactly two dims, got {dims}` (`src/reader/readers/gmt_reader.py:112-113`) |
| out | `["gene","gene_set"]` | `gene`: file gene ids (`builtin`); `gene_set`: set names (`builtin`) | none (no `representation` key) | — | member lists are variable-length by design; the matrix is dense `0/1` |
| out (shape) | `n_genes × n_sets`, `float32`, values `{0.0, 1.0}` | — | — | — | — |

`dims` is positional: `gene_dim, gene_set_dim = dims` (`:114-115`). Swapping them
returns a `n_sets × n_genes` matrix that `gsea` will reject at compile time
(`dims` mismatch), so unlike `GctReader` this mistake is loud.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | always | yes | `np.nan` (`src/reader/readers/gmt_reader.py:142`) — present for contract uniformity; a membership matrix has no missing values |
| `encoders` | **never** | declared optional | the output contract advertises an optional `encoders` object, but `read()` builds the `Form` directly and writes only `missing_code` (`:135-143`) |

`info_open` is `false`; the reader writes exactly one key.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| *(none)* | — | — | — | — | `parameters_schema.properties` is `{}`; any key is rejected | `params: Additional properties are not allowed ('encoders' was unexpected)` |

This is the only reader in the batch (with `StockholmReader`) that accepts **no**
parameters. In particular there is no `min_size`/`max_size` filter — the size
filter belongs to `gsea` (`min_set_size` 5, `max_set_size` 500 by default).

### labels (reader argument, not a parameter)

Because there is no schema key, the only knob a workflow author can turn is the
node's `labels` mapping. The declared defaults are `{"gene": "builtin",
"gene_set": "builtin"}`; an empty `labels: {}` is filled with those by the engine
(`src/reader/__init__.py:138-152`) and is the correct usage. Inside `read()`:

- `None` or `"builtin"` → `unique_labels(builtin, dim, source)` (`:127-128`);
- `"auto"` → `{str(i): i}` positional labels (`:129-130`);
- a dict → `{str(k): int(v)}` (`:131-132`);
- anything else → `GMT reader: unsupported label rule for {dim!r}: {rule!r}`
  (`:133`).

Passing `{"gene": "auto", "gene_set": "auto"}` parses the same file but renames
every gene to `"0"`, `"1"`, …; `gsea` then builds its membership join with gene
symbols and finds none (see §10, pitfall 1). That is a **silent** reader-level
degradation with a loud downstream symptom.

## 4. Code path

1. Optional probe: `probe()` (`src/reader/readers/gmt_reader.py:102-109`) calls
   `_parse` and reports `file_bytes`, `shape = (len(genes), len(sets))`,
   `dtype float32`, `dense_bytes = len(genes)*len(sets)*4`. This is the only place
   the engine learns the dense size before allocating.
2. `read()` (`:111`) checks the dim count (`:112-113`) and binds the dims
   (`:114-115`). The parameter dict is already schema-validated by the engine
   (`operon_sdk/protocol.py:173-202`), and since the schema has no properties an
   `args` dict with any key fails before this line.
3. `_parse()` (`:63-100`) opens the file with `encoding="utf-8-sig"` (`:69`, so a
   BOM is tolerated), skips blank lines (`:72-73`), and tab-splits each line
   (`:74`). A line with fewer than two fields is rejected (`:75-78`), an empty set
   name is rejected (`:79-81`), and a repeated set name is rejected
   (`:82-84`).
4. Members: fields from index 2 on, stripped, empty tokens dropped, and duplicates
   inside one set collapsed via `if gene not in members: members.append(gene)`
   (`:85-94`). Every gene is appended to the global `genes` list at first sight
   (`:92-94`), which fixes the row order of the matrix — **first appearance, not
   sorted**.
5. After the parse: no sets → `GMT file contains no gene sets` (`:96-97`); no genes
   → `GMT file contains no genes` (`:98-99`).
6. The matrix is allocated as zeros `(n_genes, n_sets)`, `float32` (`:118`), and
   filled with `data[gene_pos[gene], j] = 1.0` (`:123`) where `gene_pos` is
   `{gene: row}` built from the first-appearance order. This line is the one that
   ties set membership to the **label position**.
7. Labels are resolved by the inlined `resolve(dim, builtin, source)` closure
   (`:125-133`) — see §3.
8. `Form(data=data, dims=[gene_dim, gene_set_dim], labels=final,
   info={"missing_code": np.nan})` is returned and `form.validate()` runs
   (`:135-144`).

Contract disagreement: the descriptor declares an optional `encoders` in the
output `info` but no code path writes it, and the parameter schema rejects every
key while the same descriptor's `file_input.labels` still documents `builtin`
defaults that only exist as reader-argument defaults.

## 5. Mathematics

No statistical transformation. The reader builds a binary incidence matrix:

$$
A_{g,s} = \mathbb{1}\!\left[\, g \in S_s \,\right],
\qquad
A \in \{0,1\}^{n_{\text{genes}} \times n_{\text{sets}}},\ \text{dtype } \mathtt{float32}
$$

where $S_s$ is the member list of set $s$ after (i) stripping whitespace,
(ii) dropping empty tokens (a trailing tab), and (iii) collapsing duplicates with
first-occurrence semantics. Derivation of the row order: `genes` is appended at
first sight (`src/reader/readers/gmt_reader.py:92-94`), so

$$
\mathrm{row}(g) = \min\{\, \text{position of } g \text{ in the concatenation of all
member lists} \,\}.
$$

Properties worth knowing:

- No normalisation: the matrix is a pure indicator, not a weight matrix. `gsea`
  computes its own weighted running statistic from the ranked list.
- No set-size filter, no gene-universe intersection, no deduplication across sets —
  a gene may appear in many columns, and common genes inflate nothing here.
- Sparsity: typical `.gmt` files are 1–5 % dense, but the matrix is stored dense.
  For MSigDB hallmark (50 sets, ≈4 000 genes) the matrix is $50\times4000=2\times10^5$
  cells (0.8 MB), fine; a full C5 collection (≈16 000 sets) against 20 000 genes
  would be $3.2\times10^8$ cells (1.3 GB) and is not practical.
- Missing values: none by construction (`missing_code` is `NaN` only for contract
  uniformity).
- Degrees of freedom: none; the transform is information-preserving up to the
  first-appearance ordering and the collapse of within-set duplicates.

## 6. Preconditions and failures

| precondition | violated behaviour |
| --- | --- |
| exactly two `dims` | loud: `GMT reader requires exactly two dims, got [...]` |
| `dims[0]` is the gene axis | loud downstream (`gsea` dims mismatch), not at read time |
| tab-separated, ≥2 fields per non-blank line | loud: `GMT line {n} must contain a set name and a description` |
| non-empty set name | loud: `GMT line {n} has an empty set name` |
| unique set names | loud: `GMT contains duplicate gene set 'X'` |
| at least one set | loud: `GMT file contains no gene sets` |
| at least one gene | loud: `GMT file contains no genes` |
| `labels` left at `builtin` | **silent**: `auto` re-labels genes positionally and breaks the downstream join |
| gene symbols shared with the ranked list | **silent** at read time; `gsea` fails later with `gsea: no gene set passes the size filter` |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `GMT line 42 must contain a set name and a description` | a line with only a set name, or a tab-less line | fix that line |
| `GMT line 42 has an empty set name` | leading tab | remove it |
| `GMT contains duplicate gene set 'HALLMARK_TNFA_SIGNALING_VIA_NFKB'` | the same name twice (common when merging collections) | de-duplicate names |
| `GMT file contains no gene sets` | empty file / only comments | check the file |
| `GMT file contains no genes` | sets with names but no members | check the file |
| `GMT reader: unsupported label rule for 'gene': 'row'` | table-style label rule | use `builtin`/`auto`/dict |
| `GMT reader requires exactly two dims, got ['gene']` | 1-D source | declare both dims |
| `params: Additional properties are not allowed ('min_size' was unexpected)` | trying to pass a gsea-ish parameter to the reader | move it to the `gsea` step |

SILENT cases:

1. **`labels: {"gene": "auto"}`** → gene ids become `"0"`…, membership still
   correct *positionally*, but any downstream symbol lookup misses.
2. **Gene symbols that differ from the ranked list's symbols** (e.g. `A1BG` vs
   `A1BG.1`) parse fine and yield the size-filter failure later.
3. **Comments are not supported**: a `#` line without a tab is a hard error, not a
   comment — so a `.gmt` with a header line fails.
4. **UTF-8 BOM is tolerated** (`utf-8-sig`, `:69`) but a UTF-16 file is not.

## 7. Complexity

Let $n$ = genes, $m$ = sets, $E$ = total (set, gene) incidences, $F = nm$.

- Time: $O(E + F)$ — the parse is linear in incidences; the fill is one write per
  incidence (`src/reader/readers/gmt_reader.py:122-123`), but the zero-initialised
  allocation is $O(F)$ (`:118`).
- Space: $4F$ bytes for the matrix, plus $O(n)$ labels and $O(m)$ set names.
- Practical caps: `probe` reports `dense_bytes = n*m*4` so the engine can refuse a
  huge allocation before reading (`:102-109`). MSigDB hallmark
  (`h.all.v2024.1.Hs.symbols.gmt`, 48 690 B) is trivial. Full C2/C5 with tens of
  thousands of sets against a 20 k-gene universe is not practical as a dense form.
- `memory_modes: ["full"]`; no streaming path.

## 8. Environment

- environment `core`, no declared dependencies, no external binaries, no network.
- CPU only; pure Python + NumPy.
- memory mode `full`; custom `probe` exists, so the engine can pre-size the result.
- prepare command: `operon env prepare core`; this host currently reports
  `isolated environment 'core' is not installed; configure OPERON_ENV_CORE …`.

## 9. Canonical usage

```json
{"schema_version": 2, "name": "Hallmark GSEA", "base_dir": "T05-GEO-differential-expression",
 "nodes": [
  {"id": "rnk", "kind": "source", "title": "ranked list", "position": {"x": 0, "y": 0},
   "params": {}, "input_count": 0,
   "source": {"reader": "RnkReader", "path": "input/temp.rnk",
              "dims": ["gene", "feature"], "labels": {}, "args": {}}},
  {"id": "sets", "kind": "source", "title": "hallmark sets", "position": {"x": 0, "y": 200},
   "params": {}, "input_count": 0,
   "source": {"reader": "GmtReader", "path": "input/h.all.v2024.1.Hs.symbols.gmt",
              "dims": ["gene", "gene_set"], "labels": {}, "args": {}}},
  {"id": "ges", "kind": "operator", "title": "gsea", "position": {"x": 300, "y": 100},
   "params": {"gene_dim": "gene", "stat_dim": "feature", "gene_set_dim": "gene_set", "rank_label": "score"},
   "input_count": 2, "operator": "gsea"}],
 "edges": [{"id": "e1", "source": "rnk", "sourceHandle": "out", "target": "ges", "targetHandle": "in-0"},
           {"id": "e2", "source": "sets", "sourceHandle": "out", "target": "ges", "targetHandle": "in-1"}],
 "memory": {"enabled": true}}
```

`operon_validate` returns `valid: true`; both edges are `compatible`; the planner
fills `args = {}` for both readers and `gsea` defaults
`{"weight":1.0,"n_permutations":1000,"seed":0,"min_set_size":5,"max_set_size":500,"correction":"fdr"}`.
Real execution evidence: job `exec-3ebdbcd33f6f478ab996e46633e8b96d` (T05 step
`s4`) and `exec-1ddcddfec6744f6984034fb14ae8fce3`.

| do | don't |
| --- | --- |
| leave `labels: {}` | pass `{"gene":"auto","gene_set":"auto"}` |
| declare `dims: ["gene","gene_set"]` | swap them |
| make gene symbols match the ranked list exactly | mix Ensembl ids with symbols |
| let `gsea` apply the size filter | look for a size parameter on the reader |
| de-duplicate set names across merged files | concatenate two collections with the same names |

## 10. Pitfalls

1. **`gsea` says no set passes the size filter.** Symptom:
   `gsea: no gene set passes the size filter` although the `.gmt` is valid; the
   reader step itself is "ok". Root cause: either the node carried
   `labels: {"gene": "auto"}` (gene axis becomes `"0"`…) or the ranked list uses
   different symbols. The membership write is
   `data[gene_pos[gene], j] = 1.0` (`src/reader/readers/gmt_reader.py:123`) keyed
   by real symbols, and `gsea` joins with `pos.get(gene)`
   (`library/seed/src/task/step/steps/gsea.py:126-151`), so every lookup misses and
   `sizes` is all zero. Fix: `labels: {}` and matching symbol namespaces.
   `zh: 基因名对不上时 gsea 会说没有基因集通过大小过滤。`
2. **Duplicate set names.** Symptom: `GMT contains duplicate gene set 'X'`. Root
   cause: MSigDB collections share names across releases. Fix: rename or subset
   one file. `zh: 合并多个 gmt 时集合名会重复。`
3. **No comment support.** Symptom: `GMT line 1 must contain a set name and a
   description` for a `#`-header file. Root cause: there is no comment branch
   (`src/reader/readers/gmt_reader.py:72-78`). Fix: strip the header.
4. **First-appearance gene order is not sorted.** A workflow that assumes
   alphabetical gene order will mis-index. Root cause: `genes.append` on first
   sight (`:92-94`). Fix: reorder downstream by label (`reorder`).
5. **Dense allocation for sparse data.** A large collection overflows memory even
   though the file is a few MB. Root cause: `np.zeros((len(genes), len(sets)))`
   (`:118`). Fix: subset the collection. `zh: gmt 是稀疏的，但读进来是稠密矩阵。`

## 11. Pre-submit checklist

- [ ] `source.reader` is `GmtReader`, `dims == ["gene","gene_set"]`,
      `labels: {}`, `args: {}`.
- [ ] expected: `data.dtype == float32`, values ⊆ `{0.0, 1.0}`,
      `data.shape == (n_genes, n_sets)` with `n_genes` from `probe.shape`.
- [ ] sanity: `data[:, s].sum()` equals the member count of set `s` (before the
      within-set dedupe) — pick one known set and check.
- [ ] `labels["gene"]` values look like gene symbols, not `"0"`/`"1"`.
- [ ] the ranked list uses the same symbol namespace before running `gsea`.

## 12. Evidence

- jobs `exec-3ebdbcd33f6f478ab996e46633e8b96d`,
  `exec-1ddcddfec6744f6984034fb14ae8fce3`
  (`docs/ops-sop/_generated/verified_usage.json` → `GmtReader`, note `s4 ok`).
- input `input/h.all.v2024.1.Hs.symbols.gmt` (48 690 B) under
  `workspace/T05-GEO-differential-expression/`; T05 step `s4`.
- `UNVERIFIED: no md5 of a GmtReader-only artifact was captured; the §11 checks
  are the coverage contract.`
- coverage link: `docs/ops-sop/INDEX.md`.
