---
id: FastaReader
kind: reader
title: FastaReader
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.reader.readers.fasta_reader:FastaReader
category: uncategorized
env: core
verified_jobs: [exec-e4cd9f6ab15947deaae0d80895f86e89, exec-a84c5ce4362d4f6b96493da065291fe3, exec-62f1c9e5f00746bcb0060b838eb978cc, exec-82b1dc28eca24e93853dbc3e2948fe6a]
verified_tasks: [T01-IL7Ra, T03-AlphaFold2-pLDDT-confidence, T04-protein-family-conservation]
verified_verdict: full
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`FastaReader` parses an unaligned FASTA file into a dense 2-D form whose axes are
`dims[0] = sequence` (one row per `>` record) and `dims[1] = position` (columns up
to the longest record), with every residue replaced by a small integer code and
short records right-padded with `NaN`. It is the *only* reader in this batch that
writes `info.representation = "sequence_codes"` together with `info.sequences`, so
it is the supported entry point for `msa_*` and `phylo_*` operators, which read
`info.sequences` (not the matrix) for alphabet detection. The alphabet is either
declared (`dna|rna|protein`) or guessed from the observed characters; protein uses
a 21-letter table `ACDEFGHIKLMNPQRSTVWY*` plus a ColabFold `:` chain separator, and
every other letter collapses to the single "unknown" code — silently
(`src/reader/readers/fasta_reader.py:119-206`).

## 1. Identity and provenance

- kind `reader`, id `FastaReader`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.reader.readers.fasta_reader:FastaReader`.
- declaring module `library/seed/src/reader/readers/fasta_reader.py` (265 lines);
  no shared helper — parsing, encoding and label assignment are all local, so the
  file is the single source of truth.
- documentation sidecar `fasta_reader.FastaReader.md`
  (`documentation.status = generated`, sha256
  `15377414a1714c771a525e6e92983993be8fb6c8501251a851eba56f67c7980a`), summarized
  in `docs/ops-sop/_generated/descriptors/FastaReader.json`.
- shipped by the `seed` library bundle; `descriptor.category` is `null`, hence the
  front-matter category `uncategorized`.
- related readers a user confuses it with:
  - `StockholmReader` — also a sequence alignment, but it does **not** set
    `representation`/`sequences` and therefore cannot feed MSA operators.
  - `CsvReader`/`TxtReader` — for per-residue *measurements* (`sequence<TAB>position<TAB>value`).
  - `RNK`, `GmtReader` — gene lists, not residues.

## 2. Ports, forms and metadata (machine truth)

Readers are source nodes: no input ports, one implicit output named after the
source. The `in-0` row describes the file the reader consumes.

| port | dims | labels | representation | required | wrong-count error |
| --- | --- | --- | --- | --- | --- |
| in-0 (file `.fasta/.fa/.fna/.faa`) | reader output is `[sequence, position]`; the file itself has no declared axis shape | — | text | yes | `FASTA reader requires exactly two dims, got {dims}` (`src/reader/readers/fasta_reader.py:121-123`) |
| out | `["sequence","position"]` (must be exactly what the node declares — `dims[0]` is the sequence axis, `dims[1]` the position axis) | `sequence`: record ids (`builtin`) or `0..n-1` (`auto`); `position`: always `{"0":0,…,"max_len-1":max_len-1}` | `sequence_codes` | — | `row label count does not match data` is impossible here (labels are built from the same lists as the data) |

The reader accepts any dim names; only the **positions** in `dims` matter
(`sequence_dim, position_dim = dims[0], dims[1]`,
`src/reader/readers/fasta_reader.py:124`). Operators such as `msa_consensus`
default to `sequence`/`position`, so declaring the dims the other way round makes
the edge `incompatible` at compile time.

| info key | written by | required | semantics |
| --- | --- | --- | --- |
| `missing_code` | always | yes | `np.nan` — the value used for right-padding of short records (`src/reader/readers/fasta_reader.py:192-193`) |
| `sequences` | always | declared optional, functionally required by MSA | `list[str]`, one raw string per record, **in file order**; gaps are not removed, case is preserved from the file (`src/reader/readers/fasta_reader.py:194`) |
| `alphabet` | always | yes | `"dna"`, `"rna"` or `"protein"` — the *resolved* alphabet, not the requested one (`src/reader/readers/fasta_reader.py:195`) |
| `representation` | always | yes | constant `"sequence_codes"` (`src/reader/readers/fasta_reader.py:196`); the compile-time requirement of every `msa_*` operator |
| `alphabet_map` | always | no | `{char: code}` actually used, e.g. `{"A":0,…,":":22}` for protein (`src/reader/readers/fasta_reader.py:197`) |
| `unknown_code` | always | no | the fallback code: `5` for nucleotide, `21` for protein (`src/reader/readers/fasta_reader.py:198`) |
| `encoders` | **never** | declared optional | declared in the output contract, but the reader builds the `Form` directly instead of going through `_table_common.table_form`, so no encoder is ever attached — nothing downstream may rely on it (`src/reader/readers/fasta_reader.py:201-206`) |

`info_open` is `false` in the descriptor: the key set above is closed.

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
| --- | --- | --- | --- | --- | --- | --- |
| `alphabet` | string | `"auto"` | `auto`, `dna`, `rna`, `protein` | optional | forces the coding table instead of inferring it; `auto` runs `_infer_alphabet` (`src/reader/readers/fasta_reader.py:140`) | `alphabet: 'dnaa' is not one of ['auto', 'dna', 'rna', 'protein']` (schema, before `read()`); the reader also guards it: `FASTA reader: alphabet must be one of ['auto', 'dna', 'rna', 'protein'], got 'dnaa'` (`src/reader/readers/fasta_reader.py:128-131`) |

Unknown parameter keys are accepted (`additionalProperties: true`), so a typo
such as `{"alphabets": "protein"}` is **silently ignored** and `auto` inference
runs instead.

### alphabet

`auto` is not "guess from the file name": `_infer_alphabet` inspects the raw
characters. `-`/`.` are discarded, an empty alignment defaults to `dna`, any
character from `EFILPQXZJ*` forces `protein`, a subset of `ACGTN` is `dna`, a
subset of `ACGUN` is `rna`, the union picks `rna` when a `U` is present, a subset
of `ACDEFGHIKLMNPQRSTVWYBXZJOU*` is `protein`, and everything else falls back to
`protein` (`src/reader/readers/fasta_reader.py:243-265`). Consequence: a
protein file that happens to contain only `A,C,G,T` (a short peptide) is
classified `dna` unless you declare `alphabet: "protein"`.

## 4. Code path

1. `read_source` resolves the reader, and because `FastaReader` declares no custom
   `probe` it falls back to the base probe (file size only) — the number of
   sequences and the maximum length are known **only after** the file is parsed
   (`src/reader/base.py:60`). The parameter dict is schema-validated before this
   point (`operon_sdk/protocol.py:173-202`).
2. `read()` starts at `src/reader/readers/fasta_reader.py:119`; the first check is
   the dim count (`:120-123`), then the alphabet name is lower-cased and validated
   (`:126-131`).
3. `_parse_fasta` (`:209-240`) reads the file as UTF-8 text, skips blank lines,
   starts a new record on any line beginning with `>`, takes **only the first
   whitespace-delimited token** of the header as the id (`sid = parts[0]`), and
   names anonymous records `seq0`, `seq1`, … A non-blank line before the first
   `>` raises `FASTA sequence data appears before the first '>' header` (`:232-234`).
   Sequence text is concatenated verbatim; no gap stripping, no case folding.
4. `max_len` and `n` are computed (`:137-138`), the alphabet resolved (`:140`), and
   the code table chosen: protein starts from `_PROTEIN_MAP` and adds
   `":": 22` for ColabFold multimer chain separators (`:141-147`); nucleotide uses
   `_CHAR_MAP` with `unknown = 5` (`:148-150`).
5. The matrix is allocated as `np.full((n, max_len), np.nan, dtype=np.float32)`
   (`:152`) and filled cell by cell with `codes.get(ch.upper(), unknown)`
   (`:153-155`). Because the array is pre-filled with `NaN`, the padding cells and
   any residue mapped to `NaN` are indistinguishable — but no residue maps to
   `NaN`, so the padding is uniquely the `NaN` region.
6. Labels: the sequence rule defaults to `"builtin"` (`labels.get(sequence_dim,
   "builtin")`, `:159`) which calls `unique_labels(ids, …, "fasta")` (`:160-161`);
   `"auto"` switches to positional names `"0"…"n-1"` (`:162-163`); a dict is taken
   as an explicit `{name: index}` mapping and cast with `int(v)` (`:164-167`).
   The position rule defaults to `"auto"` (`:174`) and both `auto` and `builtin`
   give index names (`:175-181`) — a FASTA record carries no per-residue names.
7. `info` is assembled (`:192-199`) and the `Form` is returned (`:201-206`). No
   contract validation is run inside the reader; `read_source` validates the
   form against the declared output contract afterwards
   (`src/reader/__init__.py:187-188`).

Contract disagreement worth knowing: the output contract declares an optional
`encoders` object, but a FASTA form never carries one; the contract is wider than
the implementation, which is harmless as long as no operator requires `encoders`
from a FASTA source (none does — `msa_consensus` requires `representation`).

## 5. Mathematics

No statistical transformation: the reader performs an exact character-to-integer
re-encoding plus rectangular padding. Formally, for records $s_1,\dots,s_n$ with
$L=\max_i |s_i|$,

$$
X_{ij} = \begin{cases} c(s_{ij}) & j < |s_i| \\ \mathrm{NaN} & j \ge |s_i| \end{cases},
\qquad X \in \mathbb{R}^{n \times L},\ \text{dtype } \mathtt{float32}
$$

with the code maps

- nucleotide: `A→0, C→1, G→2, T→3, U→3, N→4`, anything else `→5`
  (`src/reader/readers/fasta_reader.py:66-67`);
- protein: `ACDEFGHIKLMNPQRSTVWY* → 0…20` in that order, anything else `→21`, and
  `':' → 22` (`src/reader/readers/fasta_reader.py:70-72`, `:146`).

Assumptions and consequences:

- `T` and `U` intentionally collide on code `3`, so a DNA/RNA matrix is not
  invertible without `info.alphabet`; `sequences` keeps the original letters and
  is the authoritative representation for anything that needs to decode.
- Every non-standard letter (`B`, `Z`, `J`, `U`, `O`, `X`, `-`) maps to the single
  `unknown_code`, so the matrix loses the distinction between them. `X` and `*`
  are legal for the MSA operators (`_msa_utils.py:14-19`) but `B/Z/J/U/O` are not,
  and those operators read `info.sequences` — the loss shows up as
  `msa: unsupported alignment characters [...]`, not as a matrix artefact.
- Alignment: the matrix is a padded rectangle, **not** an alignment. Two records
  of different length are not aligned to each other; only genuinely aligned input
  (equal lengths, gaps as `-`) is valid for `msa_*`.
- No normalisation, no zero-centering, no dtype promotion beyond `float32`.
- Degrees of freedom: none; the transform is bijective on `(ids, sequences)` given
  `alphabet_map`, which is why `info.alphabet_map` is exported.

## 6. Preconditions and failures

| precondition | violated behaviour |
| --- | --- |
| exactly two `dims` in the node | loud: `FASTA reader requires exactly two dims, got {dims}` |
| `dims[0]` is the sequence axis, `dims[1]` the position axis | **silent**: a swapped declaration transposes the matrix and still returns a form |
| every record starts with `>` | loud: `FASTA sequence data appears before the first '>' header` |
| at least one non-empty record | loud: `FASTA file contains no sequences` |
| `alphabet` in the enum | loud twice: schema (`alphabet: … is not one of …`) and reader (`FASTA reader: alphabet must be one of …`) |
| label rules are `builtin`/`auto`/dict | loud: `FASTA reader: unsupported label rule for '<dim>': <rule>` |
| residue characters inside the declared alphabet | **silent**: encoded as `unknown_code` |
| file is UTF-8 | loud as a Python `UnicodeDecodeError` (not wrapped by the reader) |

| error message (verbatim) | cause | fix |
| --- | --- | --- |
| `FASTA reader requires exactly two dims, got ['sequence']` | node declared a 1-D source | declare `["sequence","position"]` |
| `FASTA reader: alphabet must be one of ['auto', 'dna', 'rna', 'protein'], got 'prot'` | misspelled `alphabet` | use one of the four values |
| `FASTA file contains no sequences` | empty file, or only blank lines | check the file |
| `FASTA sequence data appears before the first '>' header` | plain sequence text without a header | prepend `>id` |
| `FASTA reader: unsupported label rule for 'sequence': 'row'` | `labels={"sequence": "row"}` (a table-style rule) | use `builtin`, `auto` or an explicit dict |
| `FASTA reader: unsupported label rule for 'position': 3` | non-dict, non-string rule | same |

SILENT cases, in order of how often they bite:

1. **Duplicate record ids are renamed.** `unique_labels` turns the second `sp|P1|x`
   into `sp|P1|x#1` and prints a console note only; `info.sequences` keeps the
   duplicates in order, so row *k* still maps to sequence *k* — but a downstream
   join by label sees a name that is not in the file
   (`src/reader/readers/_labels.py:13-30`).
2. **Unknown residues collapse** to `5`/`21` with no warning (see §5).
3. **`alphabet: auto` misclassification** of short peptide files as `dna`
   (`src/reader/readers/fasta_reader.py:254-262`).
4. **Unknown parameter keys are ignored** (`additionalProperties: true`), so
   `"alphabets": "protein"` does nothing.

## 7. Complexity

Let $n$ = number of records, $L$ = length of the longest record, $R=\sum_i |s_i|$
total residues.

- Time: $O(R + nL)$ — the parse is $O(\text{bytes})$, the fill loop touches the
  full padded rectangle (`src/reader/readers/fasta_reader.py:153-155`). The
  Python-level double loop dominates: a 100 k × 1 000 matrix (10^8 cells) is not
  practical.
- Space: $4nL$ bytes for the `float32` matrix, plus $O(R)$ for `info.sequences`
  and the raw text ($\approx R$ bytes).
- Practical caps: one node per FASTA file, no streaming — the whole matrix is
  materialised in RAM (`memory_modes: ["full"]`). A Pfam seed alignment
  (`PF00001_seed.fasta`, tens of sequences) is trivial; a full UniProt dump is not
  a valid input. The port count limit (20) does not bind a source node.

## 8. Environment

- environment `core` (`descriptor.resources.environment`), no declared
  dependencies (`dependencies: null`), no external binaries.
- CPU only (`supports_cuda: false`); pure Python + NumPy.
- memory mode `full` — no spill path; the reader is not memory-managed beyond the
  engine's admission.
- prepare command: `operon env prepare core` (or the desktop equivalent). On this
  host preparation is currently reported as
  `isolated environment 'core' is not installed; configure OPERON_ENV_CORE …` —
  a host configuration gap, not a reader requirement.

## 9. Canonical usage

```json
{"schema_version": 2, "name": "Pfam seed consensus", "base_dir": "T04-protein-family-conservation",
 "nodes": [
  {"id": "aln", "kind": "source", "title": "Pfam seed alignment", "position": {"x": 0, "y": 0},
   "params": {}, "input_count": 0,
   "source": {"reader": "FastaReader", "path": "input/PF00001_seed.fasta",
              "dims": ["sequence", "position"], "labels": {}, "args": {}}},
  {"id": "cons", "kind": "operator", "title": "msa_consensus", "position": {"x": 300, "y": 0},
   "params": {}, "input_count": 1, "operator": "msa_consensus"}],
 "edges": [{"id": "e1", "source": "aln", "sourceHandle": "out", "target": "cons", "targetHandle": "in-0"}],
 "memory": {"enabled": true}}
```

`operon_validate` on this graph returns `valid: true`, edge status `compatible`,
and the planner fills `args = {"alphabet": "auto"}`. Real evidence that the reader
executed: job `exec-82b1dc28eca24e93853dbc3e2948fe6a`
(`T04-protein-family-conservation`, step `s2`) and job
`exec-62f1c9e5f00746bcb0060b838eb978cc` (`s1`–`s2` sequence sources). For a
downstream structure consumer the reader must be followed by a PDB/CA-aware
operator, not by another FASTA read.

| do | don't |
| --- | --- |
| declare `dims: ["sequence","position"]` | swap them; nothing complains, the matrix transposes |
| feed only *aligned* FASTA to `msa_*` | feed a multi-record unaligned file and expect an alignment |
| set `alphabet: "protein"` for peptides | rely on `auto` for sequences made only of `ACGT` |
| keep `labels: {}` | pass a table-style rule like `"row"` |
| use `info.sequences` when the letters matter | decode the matrix without `alphabet_map` |

## 10. Pitfalls

1. **Unaligned FASTA into an MSA operator.** Symptom: `msa: sequences are not
   aligned; lengths [...]`. Root cause: the reader pads to the max length but does
   not align (`src/reader/readers/fasta_reader.py:152`); the MSA helper checks
   equal lengths (`_msa_utils.py:22-37`). Fix: use a genuinely aligned FASTA
   (`PF00001_seed.fasta`), or align first. `zh: FASTA 只补齐不对齐。`
2. **`B/Z/J/U/O` in a protein alignment.** Symptom:
   `msa: unsupported alignment characters ['B', 'J', ...]`; the reader accepted the
   file and the matrix looks fine. Root cause: `detect_alphabet` only accepts
   `ACDEFGHIKLMNPQRSTVWYX*` for protein (`_msa_utils.py:39-48`). Fix: replace the
   ambiguity codes with `X` before the run.
   `zh: 非标准氨基酸字母会被 MSA 拒绝。`
3. **Short peptide read as DNA.** Symptom: `sequence_stats`/`msa` report a 4-letter
   alphabet for a peptide. Root cause: `auto` sees only `ACGT`
   (`src/reader/readers/fasta_reader.py:256-258`). Fix: declare
   `alphabet: "protein"`. `zh: 只含 ACGT 的肽段会被判成 DNA。`
4. **Header parsed as the whole description.** Symptom: labels contain spaces.
   Root cause: `sid = parts[0]` keeps only the first token
   (`src/reader/readers/fasta_reader.py:224-228`) — the opposite of what a user
   reading `>sp|P12345|NAME description` might expect if they wanted the full text.
   Fix: pre-process ids. `zh: 只取表头第一个字段。`
5. **Duplicate ids are renamed silently.** Symptom: `…|NAME#1` labels. Root cause:
   `unique_labels` (`src/reader/readers/_labels.py:13-30`). Fix: de-duplicate the
   FASTA ids.

## 11. Pre-submit checklist

- [ ] node `source.reader` is `FastaReader`, `dims` is `["sequence","position"]`.
- [ ] `alphabet` is explicit for peptides and for anything ambiguous.
- [ ] expected output: `data.shape == (n_records, max_len)`, `dtype float32`,
      `info.representation == "sequence_codes"`, `len(info.sequences) == n_records`.
- [ ] sanity: `data[:, :L_min]` has no `NaN`, the `NaN` region starts exactly at
      each record's own length.
- [ ] downstream operator requires `representation` (MSA/phylo) — the edge is
      `compatible`; anything that requires `sequences` also works.

## 12. Evidence

- jobs `exec-e4cd9f6ab15947deaae0d80895f86e89`,
  `exec-a84c5ce4362d4f6b96493da065291fe3`,
  `exec-62f1c9e5f00746bcb0060b838eb978cc`,
  `exec-82b1dc28eca24e93853dbc3e2948fe6a`
  (`docs/ops-sop/_generated/verified_usage.json` → `FastaReader`).
- verified notes: `T01-IL7Ra` re-encoded MPNN designs as a protein sequence table;
  `input/t01_designs8.fa` (688 B) is a legal sequence source; `T03` step `s2`
  read sequences for pLDDT work; `T04` step `s2` read the Pfam seed alignment.
- artifacts are named by the producing step under
  `workspace/<task>/results/`; the shape/`info` checks in §11 are the coverage
  contract. `UNVERIFIED: no md5 of a FastaReader-only artifact was captured here.`
- coverage link: `docs/ops-sop/INDEX.md`.
