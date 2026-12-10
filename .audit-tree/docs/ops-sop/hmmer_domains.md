---
id: hmmer_domains
kind: operator
title: HMMER domain annotation
version: 1.0.0
code_sha: 2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533
entry_point: src.task.step.steps.hmmer_domains:HmmerDomainsStep
category: Sequence
env: hmmer
verified_jobs: [exec-d49a0346800c465cae9849e97be64c77]
verified_tasks: [T04-protein-family-conservation]
verified_verdict: full
sop_version: 1
updated: 2026-11-29
---

## 0. Contract in one paragraph

`hmmer_domains` shells out to the **official `hmmscan` binary** against a pressed HMM
database (normally `Pfam-A.hmm`), parses the `--domtblout` table and returns **one row per
domain hit** as a dense `[domain, statistic]` `float32` form with eight columns — `evalue`,
`score`, `hmm_from`, `hmm_to`, `ali_from`, `ali_to`, `env_from`, `env_to`
(`library/seed/src/task/step/steps/hmmer_domains.py:18-27`). The `domain` axis is a *flat
list of all hits across all queries*, labeled `"<target>:<n>"` and sorted by E-value
(`:243`, `:258-261`): the query each hit came from is **not** in the matrix and lives only
in `info.domains`. Three practical consequences: the operator needs a filesystem path to a
**pressed** HMM file plus an `hmmscan` executable (on `PATH` or absolute); it **fails hard
when there are zero hits** (`:238-242`), so "no domain" is an error, not an empty table;
and it does **not** apply Pfam gathering thresholds — the command line carries no
`--cut_ga`/`-E`, so hits up to hmmscan's default reporting E-value are returned and must be
filtered by the `evalue` column.

## 1. Identity and provenance

- kind `operator`, id `hmmer_domains`, version `1.0.0`.
- `code_sha` `2ba29b858123aa50bfa973ec490f70439974a8f87b11ba591cd91645fb222533`.
- entry point `src.task.step.steps.hmmer_domains:HmmerDomainsStep`.
- declaring module `library/seed/src/task/step/steps/hmmer_domains.py` (284 lines);
  `provider = "operon-core"` (`:160`), `protocol_revision = '3.7'` (`:163`),
  `protocol_version = 3` (`:166`).
- parameter sidecar `hmmer_domains.HmmerDomainsStep.parameters.json` (`:161`);
  documentation sidecar `hmmer_domains.HmmerDomainsStep.md`
  (`documentation.status = generated`).
- external dependency is an **executable + database**, not a Python package: the only
  Python imports are `os`, `subprocess`, `sys`, `tempfile`, `pathlib`, `numpy` (`:5-11`).
- shipped by the `seed` library bundle; used by the research task
  `T04-protein-family-conservation` (see §12).
- related operators: `protein_composition`/`protein_properties` (composition, no
  domains), `motif_scan` (explicit motifs, no profile HMMs), `find_orfs` (ORF discovery).

## 2. Ports, forms and metadata (machine truth)

| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | `[sequence, position]` — declared, `ndim: 2`, `numeric: True`, `dims: [{param: sequence_dim}, {param: position_dim}]` (`library/seed/src/task/step/steps/hmmer_domains.py:173-187`) | sequence labels are discarded (only the strings reach the FASTA) | **`sequence_codes` only** — enforced by the contract (`const: "sequence_codes"`, `:183-185`) | yes, exactly 1 (`inputs_arity = 1`, `:202`) | `hmmer_domains需要 1 个输入，请连接全部端口。` (`operon/planning/graph_compiler.py:228`) |
| out-0 | `[domain, statistic]` (`:262-270`) | `domain` = `"<target>:<n>"` with `n` = 1-based rank in the **global** E-value sort (`:258-261`); `statistic` = `{evalue: 0, score: 1, hmm_from: 2, hmm_to: 3, ali_from: 4, ali_to: 5, env_from: 6, env_to: 7}` (`:18-27`) | dense `float32` (`:257`) | — | — |

There is **no query dim**: `n` records = total domains over all input sequences. The
projection `query → domain` exists only in `info.domains` (each record keeps
`"query": fields[3]`, `:54`), so a CSV exported from the matrix alone cannot attribute a
domain to a sequence. For multi-sequence annotation, either run one sequence per job or
join on `info.domains`.

Output `info` keys written (`:271-278`):

| info key | value | notes |
|----------|-------|-------|
| `missing_code` | `NaN` | schema-declared (`:195`) |
| `n_domains` | number of rows | equals `len(records)` |
| `n_targets` | distinct HMM names | one Pfam family can hit several times |
| `hmm_path` | absolute-ish POSIX path used | `Path(...).expanduser().as_posix()`, **not** resolved (`:229`, `:275`) |
| `queries` | number of input sequences | |
| `domains` | the full parsed records | includes `target`, `accession`, `query`, `full_evalue`, `full_score` and the 8 matrix fields (`:51-65`) — the only place `query` and the full-sequence E-value survive |

`info` keys **read**: `info.alphabet_map` / `info.sequences` through `decode_sequences`
(`:214-218`); nothing else. `missing_code` is filtered out of the export payload
(`:155`).

## 3. Parameters

| name | type | default | allowed values / range | required | effect | violation error |
|------|------|---------|------------------------|----------|--------|-----------------|
| `sequence_dim` | string | `sequence` | dim present in the input | no | input sequence axis (`library/seed/src/task/step/steps/hmmer_domains.py:216`) | `sequence input expected [sequence, position], got …` |
| `position_dim` | string | `position` | dim present in the input | no | input position axis (`:217`) | same |
| `hmm_path` | string | `""` | path to a pressed HMM file; fallback env `OPERON_PFAM_HMM` | **yes** (empty and no env → error) | HMM database passed as the first hmmscan argument (`:221-229`, `:103`) | `hmmer_domains: hmm_path is required; set it to a pressed Pfam-A.hmm (see docs/large_resources.md for the download instructions)` |
| `hmmscan_path` | string | `hmmscan` | executable name on `PATH`, or absolute path; a `*.py` path runs under the current interpreter | no | launcher of the subprocess (`:230-232`, `:91-95`) | `hmmer_domains: '{binary}' was not found on PATH` |
| `cpu` | integer | `1` | 1–64 (schema); `max(1, int(...))` in code | no | `--cpu N` thread hint for HMMER (`:102`, `:235`) | `ValueError` from `int()` on text |
| `timeout_seconds` | number | `1800` | 30–14400 (schema) | no | `subprocess.run(timeout=...)`; exceeded → error (`:118-121`, `:236`) | `hmmer_domains: hmmscan timed out after 1800 s` |
| `output` | string | `domains` | any step-unique name | no | output form name; unset → step name (`:213`) | none |

### hmm_path

Resolution: `params["hmm_path"]` stripped, else `os.environ["OPERON_PFAM_HMM"]`
(`:221-223`); an empty result is a hard error naming `docs/large_resources.md` (`:224-228`).
The path is `expanduser()`-ed but **not** existence-checked here — the check happens in
`run_hmmscan` (`:82-85`) and its message is `hmm_path '<path>' is not a file`. The operator
does **not** test for the `.h3f/.h3i/.h3m/.h3p` press artefacts; a non-pressed file passes
the `is_file()` test and then fails inside hmmscan with a non-zero exit whose last stderr
lines are surfaced (§6).

### hmmscan_path

A bare name (`"hmmscan"`) is resolved by `subprocess` through `PATH`; an absolute path is
used verbatim. Two quirks: the failure message always says *on PATH*, even for a bad
absolute path (`:114-117`); and a path ending in `.py` is launched as
`[sys.executable, binary]` (`:91-95`), a test hook that will silently reinterpret a real
wrapper script named `*.py`.

## 4. Code logic (step by step)

1. `out_name` from params (`library/seed/src/task/step/steps/hmmer_domains.py:213`);
   `decode_sequences(inputs[0], sequence_dim, position_dim)` (`:214-218`); an empty
   sequence list → `hmmer_domains: the input carries no sequence` (`:219-220`).
2. Resolve `hmm_path` (param → `OPERON_PFAM_HMM` → error) and `hmmscan_path`
   (param → `"hmmscan"`) (`:221-230`).
3. `run_hmmscan(Path(binary), hmm, sequences, cpu=..., timeout=...)` (`:231-237`),
   which (`:74-130`):
   - rejects a non-file HMM (`:82-85`);
   - creates a temp dir and writes `queries.faa` with `>query<N>` headers, 70-char lines
     (`:86-89`, `write_fasta` at `:30-36`);
   - builds `[launcher, "--domtblout", table, "--noali", "--cpu", N, hmm, fasta]`
     (`:96-105`) — note the operand order: **HMM first, sequences second**;
   - runs it with `check=False`, `capture_output=True`, `timeout` (`:106-113`);
     `FileNotFoundError` → *not found on PATH* (`:114-117`); `TimeoutExpired` → *timed
     out* (`:118-121`); non-zero exit → *failed with exit code N:* + last three stderr
     lines (`:122-127`); missing table → *produced no domtblout file* (`:128-129`);
   - parses the table with `parse_domtbl` (`:39-71`, `:130`).
4. `parse_domtbl` skips blank/`#` lines and any line with **fewer than 22 fields**
   (`:44-49`), then maps domtbl columns: `target=0`, `accession=1`, `query=3`,
   `full_evalue=6`, `full_score=7`, `evalue=12`, `score=13`, `hmm_from=15`,
   `hmm_to=16`, `ali_from=17`, `ali_to=18`, `env_from=19`, `env_to=20` (`:51-65`); a
   numeric-conversion failure raises `cannot parse a domtblout row: '<line>'` (`:66-69`).
   The 1-based domtbl column numbers are therefore: 1 target, 2 accession, 4 query,
   7 full E-value, 8 full score, 13 i-Evalue, 14 domain score, 16/17 HMM from/to,
   18/19 alignment from/to, 20/21 envelope from/to.
5. No records at all → `hmmer_domains: hmmscan reported no domain above the reporting
   threshold` (`:238-242`) — a **hard failure**, not an empty result.
6. Records are sorted by `(evalue, target)` (`:243`), projected into the 8-tuple rows in
   `_STATISTICS` order (`:244-256`), cast to `float32` (`:257`), and labeled
   `"<target>:<index+1>"` (`:258-261`).
7. The `Form` is built with `dims=["domain", "statistic"]` and the `info` block of §2
   (`:262-279`); `self._export_data = _export_summary(result)` (`:280`, helper `:149-157`)
   keeps `dims`, `labels` and `info` (minus `missing_code`) with numpy values converted by
   `_jsonable` (`:134-146`, non-finite floats → `None`); the form is assigned to the
   output port (`:281`).

Contract disagreements found while reading:

- **The query dimension is dropped.** The declared output is a 2-D `[domain, statistic]`
  form regardless of how many sequences came in (`:262-270`), so a 50-sequence FASTA
  produces a bag of domains with `"<target>:<n>"` labels. Sorting is global (`:243`), so
  even the row order interleaves queries.
- **Zero hits is an error.** A perfectly good protein with no Pfam domain cannot produce
  an empty table; the step fails (`:238-242`). Any pipeline that treats a step error as
  "no annotation found" is mis-coding this contract.
- **No threshold control.** The command line is fixed (`:96-105`): no `--cut_ga`, no
  `-E`, no `--domE`, no `-Z`, and `--noali` only suppresses the human-readable alignment.
  The reported hits are whatever hmmscan's defaults report (per-domain reporting E-value
  10), so weak/non-significant hits appear as rows.
- `full_evalue`/`full_score` are parsed and kept in `info.domains` but never reach the
  matrix; a consumer that wants the sequence-level E-value must read the JSON info, which
  most CSV exporters drop.
- `_statistics` has no `bias`, no `acc` (mean posterior accuracy), no `strand`, no
  `tlen/qlen`: the panel is coordinates + two scores only.

## 5. Mathematics

### 5.1 E-value and bit score

HMMER compares a query sequence against each profile HMM using a log-odds score. The raw
score (nats) is converted to a **bit score** by the per-model calibration constants
$\lambda$ and $K$ (set by `hmmbuild`'s null-model fitting):

$$ S_{\text{bits}} = \frac{\lambda \cdot \text{raw} - \ln K}{\ln 2} $$

and the p-value comes from the Gumbel/exponential tail of the null score distribution:
$P(S) \approx 1 - \exp\!\big(-e^{-\lambda(S_{\text{nats}}-\mu)}\big)$. The **E-value**
reported by HMMER is that p-value multiplied by the size of the searched database
$Z$ (number of models in the HMM file, ≈ 20 000 for Pfam-A):

$$ E = Z \cdot P(S) \;\approx\; Z \cdot e^{-\lambda(S_{\text{nats}}-\mu)} $$

Units: $E$ is an *expected count* of chance hits with score ≥ S per query, dimensionless;
$S$ is in bits, where one additional bit means the odds double. Interpretation anchors:
$E = 1$ means one false hit of that score is expected by chance per query; $E = 10^{-3}$
is a customary "probably real" line; Pfam's per-family **gathering thresholds** (the
`GA` line in each HMM, typically $10^{-5}$ to $10^{-3}$ for domains) are the field
standard for membership — and they are **not** applied here (no `--cut_ga`), so the
`evalue` column is the only filter available.

What the matrix stores:

- `evalue` = domtbl column 13, the **i-Evalue** (independent E-value): the domain's
  E-value computed as if it were the only domain in the sequence, with the same database
  size $Z$. It is the number to compare across models and queries.
- `score` = domtbl column 14, the **domain bit score** (not the full-sequence score).
- `full_evalue`, `full_score` (columns 7, 8) are parsed into `info.domains` only.

Assumptions and biases: $Z$ is taken from the HMM file actually pressed, so E-values can
only be compared between runs that used the **same** database; HMMER's null model is
composition-blind beyond the profile's own background, so short, low-complexity or
biased-composition queries can produce optimistic E-values; repeated domains of the same
family produce one record each (a 3×-repeat protein gives 3 rows, one of them likely with
a better i-Evalue than the full-sequence E-value would suggest).

### 5.2 Coordinates

For each domain record, with the query protein sequence $Q$ and the profile's match states
$1..M$:

- `hmm_from`, `hmm_to` — 1-based, inclusive positions **on the HMM profile** (which match
  states the domain occupies). Units: HMM positions; a family 200 aa long may use only
  30 of them.
- `ali_from`, `ali_to` — 1-based, inclusive positions **on the query** covered by the
  alignment.
- `env_from`, `env_to` — 1-based, inclusive positions of the **envelope**: the region of
  the query the domain is believed to occupy, normally wider than the alignment (it
  accounts for unaligned flanks that still belong to the domain).

Because the output is `float32` (`:257`), coordinates beyond $2^{24} = 16\,777\,216$ would
lose integer precision — irrelevant for proteins, but the dtype is the reason a "domain"
row shows `12345.0` instead of `12345` if printed raw. The columns are stored as floats,
not ints: integer comparisons must round.

Guards: none on the coordinates themselves (HMMER guarantees ordering); a `len(fields) <
22` line is silently skipped before parsing (`:48-49`), which is the only place a
malformed domtblout row can vanish without a trace.

## 6. Boundaries and failure modes

| precondition | violated behaviour |
|---|---|
| exactly one input port | graph compile error |
| input representation is `sequence_codes` | engine contract error before `run()` |
| at least one sequence | `StepError` `the input carries no sequence` |
| `hmm_path` set (param or `OPERON_PFAM_HMM`) | `StepError` naming `docs/large_resources.md` |
| `hmm_path` points at a file | `StepError` `is not a file` |
| HMM file is **pressed** (`.h3f/.h3i/.h3m/.h3p` present) | hmmscan exits non-zero; message carries its stderr tail |
| `hmmscan` resolvable (PATH or absolute) | `StepError` `was not found on PATH` |
| hmmscan finishes within `timeout_seconds` | `StepError` `timed out after N s` |
| hmmscan writes a domtblout file | `StepError` `produced no domtblout file` |
| at least one domain passes the reporting threshold | `StepError` `reported no domain above the reporting threshold` |
| domtblout rows are numeric | `StepError` `cannot parse a domtblout row: '<line>'` |

| error message (verbatim) | cause | fix |
|---|---|---|
| `hmmer_domains需要 1 个输入，请连接全部端口。` | wrong edge count (`operon/planning/graph_compiler.py:228`) | connect exactly one producer |
| `info.representation 需要 sequence_codes；上游为 ['sequence_text']` | plain-text form instead of a reader output (`src/core/contracts.py:119-201`) | put `FastaReader` in front |
| `hmmer_domains: the input carries no sequence` | empty form (`library/seed/src/task/step/steps/hmmer_domains.py:220`) | check the FASTA |
| `hmmer_domains: hmm_path is required; set it to a pressed Pfam-A.hmm (see docs/large_resources.md for the download instructions)` | no param, no env (`:225-228`) | set `hmm_path` or `OPERON_PFAM_HMM` |
| `hmmer_domains: hmm_path 'resources/pfam/Pfam-A.hmm' is not a file` | wrong relative path / typo, cwd-dependent (`:82-85`) | pass an absolute path |
| `hmmer_domains: 'hmmscan' was not found on PATH` | no HMMER in the active environment (`:114-117`) | install HMMER or set an absolute `hmmscan_path` (verified path in §8) |
| `hmmer_domains: 'hmmscan' was not found on PATH` (for an absolute path) | the file does not exist / is not executable — same message (`:114-117`) | check the path and `chmod +x` |
| `hmmer_domains: hmmscan timed out after 1800 s` | database too large for the deadline (`:118-121`) | raise `timeout_seconds` (≤ 14400) or reduce queries |
| `hmmer_domains: hmmscan failed with exit code 1: Failed to open binary auxfiles for Pfam-A.hmm.h3f | ...` | HMM not pressed (`:122-127`) | run `hmmpress` |
| `hmmer_domains: hmmscan produced no domtblout file` | hmmscan killed/odd version (`:128-129`) | check HMMER version ≥ 3 |
| `hmmer_domains: cannot parse a domtblout row: '...'` | unexpected domtblout layout (`:66-69`) | check the HMMER version; the parser assumes domtbl v3 |
| `hmmer_domains: hmmscan reported no domain above the reporting threshold` | **zero hits** (`:238-242`) | expected for proteins without Pfam domains — but it is an error; see SILENT 2 |

Silent-wrong-answer boundaries:

1. **SILENT** — domtblout lines with `< 22` whitespace fields are skipped (`:48-49`); a
   truncated write or a non-standard wrapper silently loses hits.
2. **SILENT (in pipelines)** — zero hits aborts the step (`:238-242`). A route that records
   step errors as "no annotation" cannot distinguish "no domain" from "HMMER broken";
   conversely a route with `on_error: continue` loses the whole result.
3. **SILENT** — no `--cut_ga`: hits with E-values up to hmmscan's default reporting
   threshold (≈10) are returned, and a CSV of all rows over-states family membership. The
   `score`/`evalue` columns are the only signal.
4. **SILENT** — the matrix has no query column (`:262-270`): for a multi-sequence input the
   domains of all sequences are pooled, sorted globally and labeled `"<target>:<n>"`. Two
   sequences hitting the same family produce `PF00069.28:1` and `PF00069.28:2`; only
   `info.domains[i]["query"]` tells them apart, and CSV export of the form does not carry
   it.
5. **SILENT** — `hmm_path` in `info` is `expanduser()`-ed, not resolved (`:229`, `:275`):
   a relative path is recorded relative to the job cwd, so provenance can be ambiguous.
6. **SILENT** — labels/sort depend on the data (`:243`): adding one strong hit renumbers
   every later row, so labels are not stable keys across runs.

## 7. Complexity and resources

- Time: dominated by `hmmscan`, which is $O(N_{\text{HMMs}} \cdot |Q|)$ per query with an
  accelerating filter; for Pfam-A (~20 000 models) a single 300-aa protein takes ~1–3 s on
  one core, so 1 000 queries ≈ 20–50 CPU-minutes. `cpu > 1` passes `--cpu N` (`:102`),
  which HMMER uses for its worker threads; the operator itself is a single subprocess.
- The operator's own work is negligible: O(#queries) to write the FASTA
  (`:30-36`), O(#hits) to parse and sort (`:39-71`, `:243`).
- Space: the pressed Pfam-A database is ~1.5 GB on disk (the in-memory model set HMMER
  maps is comparable); the step's Python footprint is O(#hits) plus the temp FASTA
  O(Σ|Q|). The domination of the HMM database is why this operator is the one in this batch
  with an explicit environment (`hmmer`) and a large-resource path.
- Port cap 20 (`operon/planning/graph_models.py:67`); uses 1 input, 1 output.
- GPU: not supported and not used — no `supports_cuda` key is declared for this step
  (`:199` only lists memory modes and the estimator), so it inherits the engine default of
  no CUDA.
- `resources.memory_modes: ["full"]` (`:199`): the step is admitted only in full-memory
  mode, so it cannot be run in a streaming/spill slot.

## 8. Environment, dependencies, resources

- environment `hmmer` (descriptor `resources.environment`); Python imports `numpy` only
  (`:11`, `:200`). The **real** dependency is the HMMER 3.x suite: `hmmscan` must be
  installed in (or visible to) the `hmmer` environment.
- external data: a **pressed** Pfam-A database. Download the current `Pfam-A.hmm.gz` from
  InterPro/EBI, decompress, then:

  ```bash
  hmmpress Pfam-A.hmm      # creates Pfam-A.hmm.h3f .h3i .h3m .h3p
  ```

  The operator checks only that `Pfam-A.hmm` is a file (`:82-85`); the four press
  artefacts are what hmmscan actually opens, so an un-pressed file fails at run time with
  the stderr tail in the error message.
- verified paths from our runs (`T04-protein-family-conservation`):
  `hmm_path: /public/home/lihj/operon-resources/pfam/Pfam-A.hmm`,
  `hmmscan_path: /public/home/lihj/miniforge3/envs/alphafold2/bin/hmmscan`. Both are
  absolute, which is the recommended form: a bare `hmmscan` depends on the job's `PATH`,
  and a relative `hmm_path` depends on the job working directory.
- `OPERON_PFAM_HMM` can replace `hmm_path` (`:221-223`), handy for a site-wide database
  path baked into the environment; it is read at run time and is **not** recorded in the
  step parameters, so reproducibility requires recording the environment.
- prepare command: none from Operon — install HMMER in the `hmmer` environment
  (e.g. `conda install -c bioconda hmmer`) and download/press Pfam-A once. There is no
  `operon` resource download for this catalog in the descriptor, so the file is managed by
  the operator installation, not by the engine.
- GPU: none. Degradation: none — a missing binary, a missing HMM, a non-pressed HMM and a
  zero-hit result are all hard errors; there is no fallback to a Python HMM library.

## 9. Recommended usage (verified recipes)

Minimal valid graph — protein FASTA, domain annotation, CSV export:

```yaml
sources:
  proteins:
    path: input/protein.faa
    dims: [sequence, position]
    labels: {}
    reader: FastaReader
steps:
  - name: hmmer_domains
    inputs: [proteins]
    params:
      hmm_path: /public/home/lihj/operon-resources/pfam/Pfam-A.hmm
      hmmscan_path: /public/home/lihj/miniforge3/envs/alphafold2/bin/hmmscan
      cpu: 8
      timeout_seconds: 1800
      output: domains
  - name: export_results
    inputs: [domains]
    params: {format: csv, filename: domains}
```

For attribution, keep **one query per run** (or join the CSV with `info.domains`), because
the matrix has no query dim (§2). Filter the CSV on `evalue < 1e-3` (or the family's GA
threshold) before claiming membership.

Proving job: `exec-d49a0346800c465cae9849e97be64c77` (`T04-protein-family-conservation`,
step `s6`) — recorded as `ok`, i.e. the full path (HMM file, binary, parse, 8-column
form) ran end-to-end. The task's parameters and the resulting hit table are not recorded
in `docs/ops-sop/_generated/verified_usage.json`, so the per-hit numbers remain
UNVERIFIED.

| do | don't |
|---|---|
| give absolute paths for `hmm_path` and `hmmscan_path` | rely on a bare `hmmscan` or a relative HMM path |
| `hmmpress` the database once, after every download/update | point `hmm_path` at a fresh unpressed `Pfam-A.hmm` |
| filter `evalue` before calling a hit a family member | treat every row as a Pfam assignment — no GA cut is applied |
| run one sequence per job for per-sequence annotation | assume the `domain` axis is per query |
| check `n_domains`/`n_targets` in `info` | expect an empty table for a domain-free protein — it errors |
| keep the HMMER version pinned with the database | mix E-values from two Pfam releases |

Reader before: `FastaReader` (protein FASTA, `[sequence, position]`, `sequence_codes`).
Exporter after: `export_results` (`format: csv`, or JSON to keep `info.domains`).

## 10. Pitfalls

1. **Symptom:** `hmmscan failed with exit code 1: Failed to open binary auxfiles for
   Pfam-A.hmm.h3f …`.
   **Root cause:** the HMM database was never pressed; the operator only checks
   `is_file()` (`library/seed/src/task/step/steps/hmmer_domains.py:82-85`).
   **Fix:** run `hmmpress Pfam-A.hmm` next to the file.
   `zh:` 数据库要先用 hmmpress 生成 .h3f/.h3i/.h3m/.h3p，否则 hmmscan 直接退出。
2. **Symptom:** `'hmmscan' was not found on PATH` although the binary exists.
   **Root cause:** the message is hard-coded and also fires when the **absolute** path is
   wrong or non-executable (`:114-117`).
   **Fix:** check the exact path and `chmod +x`; or install HMMER into the `hmmer`
   environment.
3. **Symptom:** a protein with no Pfam domain fails the whole route.
   **Root cause:** zero records is a hard `StepError` (`:238-242`).
   **Fix:** screen/annotate per protein, or run the job per family; do not treat the error
   as "no domains".
4. **Symptom:** dozens of weak hits, many obviously wrong families.
   **Root cause:** no `--cut_ga`/`-E` in the fixed command line (`:96-105`).
   **Fix:** filter on `evalue` (and prefer the family GA threshold) downstream.
5. **Symptom:** the CSV's domain labels do not match the sequences.
   **Root cause:** global sort and `"<target>:<n>"` labels over a pooled domain axis
   (`:243`, `:258-261`).
   **Fix:** one query per job, or export JSON and join on `info.domains[*]["query"]`.
6. **Symptom:** the same job gives different `evalue`s after a Pfam update.
   **Root cause:** $Z$ (database size) and the models changed (`:103`).
   **Fix:** pin the Pfam release; record `hmm_path` and the file's md5.
7. **Symptom:** the run times out at exactly 1800 s.
   **Root cause:** default `timeout_seconds` (`:236`).
   **Fix:** raise it (schema ≤ 14400) or batch fewer sequences per job.

## 11. Pre-submit checklist

- [ ] `operon_validate` passes; one edge into `in-0`; the producer exposes
      `representation: sequence_codes`.
- [ ] `hmm_path` is absolute, exists, and has `.h3f/.h3i/.h3m/.h3p` siblings.
- [ ] `hmmscan_path` is absolute and executable (or `hmmscan` is on the job's `PATH`).
- [ ] `cpu` and `timeout_seconds` are sized to the number of queries (Pfam-A ≈ 1–3 s per
      protein per core).
- [ ] output is `[n_domains, 8]` `float32` with the `_STATISTICS` labels.
- [ ] plan for the zero-hit error, and for the missing query column.
- [ ] sanity: a known kinase should hit `PF00069` with `evalue ≪ 1e-3` and
      `hmm_from/hmm_to` inside the kinase profile length; a random 100-mer should either
      fail with "no domain" or produce only `evalue > 1` rows.

## 12. Evidence

- `exec-d49a0346800c465cae9849e97be64c77` (`T04-protein-family-conservation`, step `s6`):
  recorded `ok`; proves the binary + pressed Pfam-A path works end-to-end and that the
  8-column form is produced.
- Domain-level numbers on disk (Pfam scans of the same task):
  `T04-protein-family-conservation/results/req-1db40cde8f39ccf5c0a64c41/results/artifacts/exports/9e1c93a3fd2843acbfd819f195abe370/t04_PF00042_domains.csv`
  (150 B, md5 `74d16f6e269c71909ef0961e3f48cac2`) holds the header
  `domain,evalue,score,hmm_from,hmm_to,ali_from,ali_to,env_from,env_to` and one row
  `Globin:1,8.200000252145401e-07,31.100000381469727,4.0,108.0,4.0,109.0,2.0,115.0`
  (float32 widening of 8.2e-07 and 31.1 in the export).
- `.../6960916432d844b5bb483da3b854d970/t04_PF00240_domains.csv` 309 B, md5
  `cea74ff580f8f1bf8c654059d88c69af`; `.../c118ff5bbae548c6babb2b195ca3466a/t04_PF00001_domains.csv`
  150 B, md5 `d7cbd9d522762d6dbfc93beb9d97d33f`.
- Step export `T04-protein-family-conservation/results/runs/20261129T101930-1a9ea17c52be/steps/03_hmmer_domains.json`
  (siblings `07_`, `11_`): dims `[domain, statistic]`, domain label `7tm_1:1`, statistic
  order `evalue ... env_to`, info `n_domains 1, n_targets 1, hmm_path
  "/public/home/lihj/operon-resources/pfam/Pfam-A.hmm", queries 1`, and a `domains`
  record `{target 7tm_1, accession PF00001.28, query query1, full_evalue 0.01,
  full_score 16.8, evalue 0.015, score 16.3, hmm_from 23, hmm_to 102}` - the domain
  i-Evalue (0.015) is larger than the full-sequence E-value (0.01), exactly the two
  levels the operator exposes.
- Verified field paths: `/public/home/lihj/operon-resources/pfam/Pfam-A.hmm`,
  `/public/home/lihj/miniforge3/envs/alphafold2/bin/hmmscan` (from the task brief, not from
  the verified-usage file).
- A run that exercises the zero-hit error or a multi-query input: **UNVERIFIED** by any
  recorded job.
- Coverage entry: `docs/ops-sop/_generated/verified_usage.json` → `hmmer_domains`.
