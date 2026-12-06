---
id: StockholmReader
kind: reader
title: Reader for Stockholm alignments
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.reader.readers.stockholm_reader:StockholmReader
category: Data
env: core
verified_jobs: [exec-82b1dc28eca24e93853dbc3e2948fe6a]
verified_tasks: [T04-protein-family-conservation]
verified_verdict: careful
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`StockholmReader` parses a Stockholm alignment (`# STOCKHOLM` header, optional
interleaved blocks, `//` terminator) into a `float32` matrix `[sequence, position]`
using a hard-coded nucleotide code table. It reads correctly and returns the right
shape, but it declares **no `info.representation` and no `info.sequences`**, so any
MSA operator rejects its output at graph-compile time with
`输入输出契约不兼容：缺少 info.representation`
(`src/reader/readers/stockholm_reader.py:84-92`; contract requirement in
`library/seed/src/task/step/steps/msa_consensus.py:51`). The reader is therefore
usable only as a data-inspection step or after conversion to aligned FASTA; the
production path into `msa_*` is `FastaReader`.

## 1. Identity and provenance

- kind `reader`, id `StockholmReader`, version `1.0.0`, `code_sha`
  `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`, entry point
  `src.reader.readers.stockholm_reader:StockholmReader`.
- declaring module `library/seed/src/reader/readers/stockholm_reader.py` (92 lines);
  no shared encoding helper — the code table is local (`:13`) and the `Form` is
  built by hand (`:84-92`), so `info.encoders` is never written.
- documentation sidecar `stockholm_reader.StockholmReader.md` (sha256
  `5fec8fb8bf5713a0937ded4bce84deafd49287a2620fcfe60877d3ee3c47e027`), summary
  "Stockholm alignment reader." The sidecar does not warn about the missing
  `representation` key.
- bundle `seed`; no dependencies, no probe, `memory_modes: ["full"]`.
- related: `FastaReader` (the supported MSA input), `msa_consensus`,
  `msa_trim`, `msa_column_stats`, `msa_identity_matrix` (all four reject this
  reader's output).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 (Stockholm file, `.sto`/`.stockholm`/`.stk`) | file | — | text | yes | `Stockholm reader requires exactly two dims, got {dims}` (`src/reader/readers/stockholm_reader.py:53-54`) |
| out | `["sequence","position"]` | `sequence`: alignment names (`builtin`); `position`: `0..width-1` (`auto`) | **none declared** — this is the defect | — | `Stockholm reader: alignment rows have different lengths` (`:78-79`) |
| out (shape) | `n_sequences × width`, `float32` | — | — | — | — |

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | always | yes | `np.nan`, but **no cell is ever NaN** — gaps are encoded as `5.0` (`src/reader/readers/stockholm_reader.py:83`) |
| `alphabet` | always | **not declared** | hard-coded `"dna"` (`:91`), regardless of the file's real alphabet |
| `representation` | **never** | required by MSA operators | this is why the output cannot enter `msa_*` |
| `sequences` | **never** | required by `fasta_sequences` helpers | `library/seed/src/task/step/steps/_annotation_utils.py:211-223` raises `{step}: FASTA input lacks info.sequences` |
| `encoders` | **never** | declared optional | no label encoding happens; the matrix is numeric codes |

`info_open` is `false` and the descriptor declares no extra keys, yet the code
writes `alphabet` — a second, smaller contract disagreement.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| *(none)* | — | — | — | — | `parameters_schema.properties` is `{}` | `params: Additional properties are not allowed ('alphabet' was unexpected)` |

There is no way to select the alphabet, the gap code, or the label rules through
parameters — `labels` is the only reader argument, and the descriptor's declared
values (`builtin`/`auto`) are what the code always uses in practice (`:88-89`).

## 3b. `labels` argument (reader argument, not a parameter)

`sequence_dim, position_dim = dims` (`:55-56`); sequence labels are
`unique_labels(order, seq_dim, "stockholm")` (`:88`), position labels are
`{str(i): i for i in range(width)}` (`:89`). Unlike `GmtReader`/`FastaReader` there
is no rule switch here — a custom `labels` mapping for the sequence dim is ignored
by the label-building lines, so duplicate names are the only thing that changes
(`_labels.py:13-30` renames them `name#1`, `name#2`).

## 4. Code path

1. `read()` at `src/reader/readers/stockholm_reader.py:52`; the dim count is checked
   first (`:53-54`), then the dims are bound (`:55-56`).
2. The whole file is read as text (`:57`) and must contain a line starting with
   `# STOCKHOLM`; otherwise `Stockholm reader: missing '# STOCKHOLM' header`
   (`:58-59`).
3. Line loop (`:61-72`): blank lines, `#`-prefixed lines (all Stockholm markup,
   including `#=GC` consensus rows) and the `//` terminator are skipped
   (`:63-64`). Every other line is whitespace-split and the first two tokens are
   `name, seq` (`:65-68`); if the line splits into fewer than two tokens it is
   skipped silently.
4. Interleaved blocks accumulate: the sequence text for a repeated name is appended
   to the existing entry (`:69-72`), so block order does not matter.
5. Names whose concatenated sequence is all gaps are dropped (`:73`); an empty
   result raises `Stockholm reader: no sequences` (`:74-75`).
6. Ragged alignments are rejected (`:78-79`); `width` is the common length.
7. The matrix is allocated as `np.full((n, width), np.nan, dtype=np.float32)`
   (`:80`) and each character is mapped through the table (`:81-83`): known
   nucleotides by `_CODES` (`:13`), **everything else to `5`** — including `-`,
   `.`, `*`, `?` and any protein letter.
8. The `Form` is built directly (`:84-92`) with the two labels dicts and
   `info={"missing_code": np.nan, "alphabet": "dna"}` (`:91`). No `validate_form`
   call and no `representation` key — hence §0.

## 5. Mathematics

No statistical transformation; the transform is a fixed symbol→code map:

$$
c(x) = \begin{cases}
0 & x \in \{A\}\\
1 & x \in \{C\}\\
2 & x \in \{G\}\\
3 & x \in \{T, U\}\\
4 & x \in \{N\}\\
5 & \text{otherwise (gap } -,\ \text{dot } .,\ *,\ \text{any protein letter)}
\end{cases}
\qquad x\ \text{uppercased}
$$

Derived from `_CODES = {"A":0,"C":1,"G":2,"T":3,"U":3,"N":4}` and the fallback
`codes.get(ch, 5)` at `src/reader/readers/stockholm_reader.py:13`, `:81-83`.

Consequences a reader must know:

- **The gap is not missing.** `-`, `.` and `*` all become `5`, the same code as an
  unknown character, so gap fraction is `mean(code == 5)` only if the alignment uses
  no ambiguous characters. `info["missing_code"]` is therefore never present in the
  data, and `np.isnan(data).any()` is always `False`.
- **Deletion vs insertion is lost**: Stockholm `.` (insert relative to the reference)
  and `-` (delete) collapse to the same code.
- **Protein alignments are silently mangled**: every residue other than A/C/G/T/U/N
  becomes `5`, so a protein Stockholm file parses "successfully" into a matrix that
  is mostly `5`. The `alphabet: "dna"` claim at `:91` is hard-coded, not detected.
- **No normalisation, no weights, no case handling beyond `upper()`** — lowercase
  soft-masked residues are treated as uppercase.
- **Row order** is first appearance of each name (`dict` insertion order, `:69-72`),
  which is the file order, not sorted.
- Degrees of freedom: none; the map is deterministic and information-destroying at
  exactly the points listed above.

## 6. Preconditions and failures

| precondition | violated behaviour |
| --- | --- |
| `dims` has exactly two entries | loud: `Stockholm reader requires exactly two dims, got [...]` |
| first line starts with `# STOCKHOLM` | loud: `Stockholm reader: missing '# STOCKHOLM' header` |
| ≥ 2 tokens per alignment line | **silent**: shorter lines are skipped |
| at least one non-all-gap sequence | loud: `Stockholm reader: no sequences` |
| all rows the same length | loud: `Stockholm reader: alignment rows have different lengths` |
| nucleotide alphabet | **silent**: protein letters become code 5 |
| downstream operator needs `info.representation` | loud at compile time: `输入输出契约不兼容：缺少 info.representation` |
| downstream operator needs `info.sequences` | loud at run time: `{step}: FASTA input lacks info.sequences` |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `Stockholm reader requires exactly two dims, got ['sequence']` | 1-D source | declare both dims |
| `Stockholm reader: missing '# STOCKHOLM' header` | plain FASTA or Clustal file renamed `.sto` | use `FastaReader` / convert |
| `Stockholm reader: no sequences` | only markup, or every row all-gap | check the file |
| `Stockholm reader: alignment rows have different lengths` | unaligned Stockholm | realign |
| `params: Additional properties are not allowed ('alphabet' was unexpected)` | reader has no parameters | drop the arg |
| `输入输出契约不兼容：缺少 info.representation` | `msa_*` operator on this output | convert to aligned FASTA first |
| `msa: unsupported alignment characters ['B', 'Z']` | a protein alignment that did reach MSA through another path | use `FastaReader` and sanitise |

SILENT cases:

1. **Gap → `5`.** Any gap-fraction calculation is wrong unless the alignment has no
   ambiguous characters; `missing_code` never fires.
2. **Protein → DNA codes.** A protein `.sto` reads "successfully" as a matrix of
   `5`s. `alphabet` says `"dna"` (`:91`) although nothing was detected.
3. **Short lines skipped.** A truncated row disappears from the alignment without a
   warning (`:65-68`), changing `n` but not the shape check.
4. **All-gap rows dropped.** `:73` removes them, so `data.shape[0]` can be smaller
   than the file's sequence count.
5. **`labels` mapping ignored for the sequence axis** — a custom mapping does not
   rename anything.

## 7. Complexity

With `N` sequences, `L` alignment columns and `B` blocks:

- time: `O(N·L)` character mappings plus `O(total file bytes)` line splitting;
- space: `4·N·L` bytes for the matrix, plus `N` Python strings of length `L` while
  blocks are concatenated (`:69-72`) — peak ≈ `2×` the final matrix;
- practical caps: none in code; a Pfam seed alignment (tens of sequences) is
  trivial, a 100 k×10 k alignment would need 4 GB;
- `memory_modes: ["full"]`, no streaming.

## 8. Environment

- environment `core`, no declared dependencies, no binaries, no network.
- CPU only; Python + NumPy.
- prepare command: `operon env prepare core` (this host reports the `core`
  environment as not installed; see the graph-compile note in §9).

## 9. Canonical usage

The direct graph is **invalid**; this is the measured evidence:

```json
{"schema_version": 2, "name": "stockholm contract probe",
 "base_dir": "T04-protein-family-conservation",
 "nodes": [
  {"id": "sto", "kind": "source", "title": "Pfam PF00001 seed Stockholm",
   "position": {"x": 0, "y": 0}, "params": {}, "input_count": 0,
   "source": {"reader": "StockholmReader", "path": "input/Pfam_PF00001_seed.sto",
              "dims": ["sequence", "position"], "labels": {}, "args": {}}},
  {"id": "cons", "kind": "operator", "title": "msa_consensus", "position": {"x": 300, "y": 0},
   "params": {"output": "consensus"}, "input_count": 1, "operator": "msa_consensus"}],
 "edges": [{"id": "e1", "source": "sto", "sourceHandle": "out",
            "target": "cons", "targetHandle": "in-0"}],
 "memory": {"enabled": true}}
```

`operon_validate` returns `输入输出契约不兼容：缺少 info.representation` — the edge
never compiles.

The working path is a 1:1 gap-stripped FASTA conversion followed by `FastaReader`:

```text
1. read the .sto, keep the aligned columns as characters
2. write one FASTA record per sequence, header = the Stockholm name, body = the
   ungapped (or gap-stripped) aligned row, identical length for all records
3. source: {"reader": "FastaReader", "path": "input/<converted>.fasta",
             "dims": ["sequence", "position"], "labels": {}, "args": {}}
4. that output carries info.representation == "sequence_codes" and info.sequences,
   so msa_consensus / msa_trim / msa_column_stats / msa_identity_matrix accept it
```

Real execution evidence for the reader itself: job
`exec-82b1dc28eca24e93853dbc3e2948fe6a` (T04 step `s1` ok, reading
`Pfam_PF00001_seed.sto`). That job proves parsing works; it does **not** prove the
MSA path, which is what fails at compile time.

| do | don't |
| --- | --- |
| use this reader to inspect/convert an alignment | wire it directly into `msa_*` |
| convert to aligned FASTA and use `FastaReader` | assume gaps are NaN |
| check `alphabet` yourself before trusting codes | treat code `5` as "missing" |
| keep sequence order from the label dict | assume rows are sorted |

## 10. Pitfalls

1. **`msa_*` refuses the output.** Symptom:
   `输入输出契约不兼容：缺少 info.representation` at compile time. Root cause:
   `info` is `{missing_code, alphabet}` (`src/reader/readers/stockholm_reader.py:91`)
   and the contract declares `info_open: false` with no representation; all four MSA
   operators require `const "sequence_codes"`
   (`msa_consensus.py:51`, `msa_trim.py:46`, `msa_column_stats.py:45`,
   `msa_identity_matrix.py:44`). Fix: convert to aligned FASTA → `FastaReader`.
   `zh: Stockholm 输出缺 info.representation，MSA 算子直接拒绝。`
2. **Gap is `5`, not NaN.** Symptom: gap fraction computed as `np.isnan` is 0.
   Root cause: `:83`. Fix: compare against the code table.
3. **Protein alignments silently become `5`s.** Symptom: `data` is nearly constant.
   Root cause: hard-coded DNA table (`:13`). Fix: convert through FASTA/protein
   path (`msa:*` operators detect the protein alphabet themselves).
4. **`alphabet` key lies.** Symptom: a protein file reports `"dna"`. Root cause:
   `:91` is a literal. Fix: do not trust it.
5. **All-gap and short rows vanish.** Symptom: `n` is smaller than the file's
   sequence count. Root cause: `:73` and `:65-68`. Fix: inspect the raw file.
6. `UPSTREAM:` the missing `representation`/`sequences` metadata is a defect of the
   reader, not of the operators; fixing it would require writing
   `representation: "sequence_codes"` and the aligned strings, exactly as
   `FastaReader` does (`fasta_reader.py:192-199`).
7. `UPSTREAM:` the reader also ignores the `labels` argument in practice (§3b).

## 11. Pre-submit checklist

- [ ] `source.dims == ["sequence","position"]`, `labels: {}`, `args: {}`.
- [ ] expected: `form.data.shape == (n_sequences, alignment_width)`,
      `dtype float32`, values ⊆ `{0,1,2,3,4,5}`.
- [ ] sanity: for `Pfam_PF00001_seed.sto`, `info["alphabet"] == "dna"` and the
      distinct values are a subset of `{0,1,2,3,4,5}`; count `(data == 5)` to see
      the gap+ambiguity fraction.
- [ ] confirm the consumer does **not** require `representation` or `sequences`
      (only then is a direct edge legal).

## 12. Evidence

- job `exec-82b1dc28eca24e93853dbc3e2948fe6a` — T04 step `s1` ok
  (`docs/ops-sop/_generated/verified_usage.json` → `StockholmReader`).
- input `input/Pfam_PF00001_seed.sto` (and `Pfam_PF00042_seed.sto`,
  `Pfam_PF00240_seed.sto`) under `workspace/T04-protein-family-conservation/`.
- measured contract rejection: `operon_validate` on the §9 graph →
  `输入输出契约不兼容：缺少 info.representation`.
- `UNVERIFIED: no artifact md5 for a StockholmReader-only output was captured; the
  shape/encoding facts above come from the source and the probe contract.`
- coverage link: `docs/ops-sop/INDEX.md`.
