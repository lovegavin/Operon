# Operator SOP set

One document per reader/operator that the five task suites (T01–T05) actually
executed. The goal is narrow and practical: an agent that has read a SOP plus
the MCP descriptor can wire the operator into a workflow **correctly on the
first submission**, including the parts the descriptor does not say out loud.

The set is generated from machine truth, not from memory:

| Input | Source | Copy |
| --- | --- | --- |
| Descriptor | `operon_operator_describe --view full --sections '*'` (one id per call) | `_generated/descriptors/<id>.json` |
| Implementation | `operon_operator_source` (byte-identical to `library/seed/src/...`) | `_generated/sources/<id>.py` |
| Usage evidence | `executed`/`readers_executed` of the five `coverage.json` files | `_generated/verified_usage.json` |

Line citations in the documents refer to the copied sources, which preserve the
original line numbers (`src/task/step/steps/<id>.py:<line>`).

## Layout

```
docs/ops-sop/
  TEMPLATE.md              mandatory structure (sections 0–12, front matter)
  README.md                this file
  INDEX.md                 generated table: id, verdict, category, env
  <id>.md                  49 documents, file name == operator/reader id
  _generated/descriptors/  descriptor JSON per id
  _generated/sources/      registered source per id
  _generated/verified_usage.json
```

## Contract of every document

1. Front matter: `id`, `kind`, `title`, `version`, `code_sha`, `entry_point`,
   `category`, `env`, `verified_verdict`, `sop_version`, `verified_jobs`,
   `verified_tasks`, `updated`. `version`/`code_sha`/`entry_point`/`env` are
   copied from the descriptor so a stale SOP is detectable.
2. Sections `## 0.` … `## 12.` exactly as in `TEMPLATE.md`: contract summary,
   identity, ports/forms/metadata, parameter table, code walkthrough with
   `path:line`, mathematics (formulas, assumptions, dof, guards,
   interpretation), boundaries and verbatim errors, complexity, environment,
   recommended usage with a runnable graph fragment, numbered pitfalls, a
   pre-submission checklist, and evidence.
3. `python tools/sop_check.py --strict` must pass. The checker compares front
   matter to the descriptor, requires all schema parameters as rows in the
   parameter table, requires an `in-0` port row and an `info key` table,
   requires at least three `path:line` citations, and rejects TODO/TBD/FIXME.

## Verified verdicts

- `full` — the operator worked as its documentation says on the first correct
  wiring; no silent traps found.
- `careful` — it works, but correct use needs knowledge that is not in the
  descriptor (mandatory dimension parameter, label naming, single-input plus
  path parameter, output that cannot be exported as CSV, DNA-only restriction,
  environment that must be prepared, etc.). The pitfall list is the point of
  the document.
- `broken` — a real limitation that cannot be worked around on the caller side
  without an upstream fix.

The per-id verdicts and the recommended alternative for each `careful`/`broken`
case are in `INDEX.md`.

## Snapshot (2026-11-29)

- 49 documents cover every operator and Reader that T01-T05 executed
  (`docs/ops-sop/INDEX.md`): **17 `full`, 31 `careful`, 1 `broken`**.
- The one `broken` id is `phylo_bootstrap`: it filters every column through
  `_CODES = {"A","C","G","T","U"}`, so a protein alignment always ends in
  `fewer than three comparable alignment columns`. Protein support has to be
  measured as `docs/ops-sop/tree_consensus.md` describes (column resampling plus
  `phylo_neighbor_joining` per replicate), which is what T04 did for 300 trees.
- Coverage at the same commit: 169 of 1079 operators and 29 of 110 Readers
  (`docs/coverage/PLAN.md`), after T01/T02 were re-audited with the `op` key.
- Every document records the jobs and artifact md5s that prove it. Where a
  number or behaviour could not be verified from a recorded run, the document
  says `UNVERIFIED` in section 12 instead of guessing.

## Agent quickstart

1. `grep` the id in `docs/ops-sop/INDEX.md` and open `docs/ops-sop/<id>.md`.
2. Read sections 0-3 first; they decide whether the wiring can be correct at
   all (ports, dims, labels, required parameters).
3. If the verdict is `careful`, read the pitfall list in section 10 before
   writing the graph; every entry there is a failure we actually hit.
4. Copy the fragment in section 9, adjust paths, then
   `operon_validate` -> `operon_workflow_prepare_environment` (only when the
   document's section 8 says an isolated environment is needed) -> submit.
5. Reproduce the proof: section 12 lists the job ids and artifact hashes the
   document was written against.

## Cross-cutting rules (true for every workflow, learned the hard way)

1. **Source nodes are nested.** A source node is
   `{"id","kind":"source","source":{"reader","path","dims","labels","args","location":{"kind":"local"}}}` —
   `reader`/`path` at the node level are rejected with pydantic
   `Extra inputs are not permitted`.
2. **Edges need ids.** Every edge is
   `{"id","source","target","sourceHandle":"out","targetHandle":"in-N"}`; a
   missing `id` fails with `edges.N.id Field required`.
3. **`base_dir` for ssh workflows must be an absolute local task path**;
   a relative one raises
   `ssh workflow requires base_dir to be an absolute local task path`. Every
   ssh graph in this repo uses
   `<workspace>/<TASK>`.
4. **At most 20 entries per port list.** A graph with 25 chained replicates was
   rejected by schema validation
   (`List should have at most 20 items after validation, not 25`); split the
   work into several graphs instead.
5. **Every source needs a sink.** A source node without an export/sink is
   scheduled on the desktop host, where the isolated environment often is not
   installed, and readiness blocks. Give it an export or pin
   `location.kind: "ssh"`.
6. **`operon_jobs` with no argument returns every job with its full graph**
   (8.6 MB in our workspace). Poll with `operon_jobs_many`/`operon_job`.
7. **Desktop and remote must share one library identity.** Mixing a rebuilt
   local registry with a running desktop process yields
   `Implementation code hash mismatch` or `服务端代码或算子库与桌面端不一致`;
   restart the application after a registry rebuild, then reconnect the remote.
8. **Isolated environments are explicit.** A missing environment blocks
   readiness (`isolated environment 'openmm81' is not installed`); call
   `operon_workflow_prepare_environment` before validating again.
9. **No silent coercion is documented as safe.** Where an operator can accept a
   wrong-but-valid input and produce a plausible wrong result, the SOP marks it
   `SILENT` and gives the guard that detects it.

## Provenance

- Tasks: T01 `IL7Ra`, T02 `GLP1R-ACTIVATE-VHH`, T03 `AlphaFold2-pLDDT-confidence`,
  T04 `protein-family-conservation`, T05 `GEO-differential-expression`.
- 68 recorded job submissions (45 complete, 23 failed) and 300 additional
  bootstrap replicate trees produced the evidence used in the pitfall lists.
- Coverage at the time of writing: 29/110 readers, 169/1079 operators
  (`tools/coverage_audit.py`).
