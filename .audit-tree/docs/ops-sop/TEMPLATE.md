# Operon operator SOP — authoring template (v1)

Every file `docs/ops-sop/<id>.md` MUST follow this structure exactly. The consumer is
an LLM agent that receives only the descriptor from MCP (`operon_operator_describe`)
plus this SOP. The SOP must let that agent pick correct parameters, wire correct
ports, predict every failure, and justify the result scientifically.

Rules:

1. **Machine truth first.** Parameter names, types, defaults, dims, labels and
   environment facts MUST be copied from the generated descriptor
   (`docs/ops-sop/_generated/descriptors/<id>.json`), never from memory.
2. **No invented facts.** Every behavioural claim needs a `path:line` citation into
   `library/seed/src/...` (the downloaded copy lives in
   `docs/ops-sop/_generated/sources/<id>.py`). If something cannot be verified,
   write `UNVERIFIED: <what and why>` — never guess.
3. **Formulas must be derived, not quoted.** State the estimator, its assumptions,
   the exact discrete formula as implemented, and how each guard changes it.
4. **Failure strings are contractual.** Quote them verbatim; the agent will grep for
   them.
5. **Write in English.** Keep Chinese only inside the `zh:` one-liners of the
   pitfalls section if it clarifies a trap.
6. File name is `<id>.md`; the id must match the descriptor id byte-for-byte.

---

## Front matter (YAML)

```yaml
---
id: <operator id>
kind: operator | reader
title: <descriptor title>
version: <descriptor version>
code_sha: <descriptor code_sha>
entry_point: <descriptor entry_point>
category: <descriptor category or "uncategorized">
env: <isolated environment name, or "core">
verified_jobs: [exec-..., exec-...]
verified_tasks: [T01, T03]
verified_verdict: pass | pass_with_caveats | fail
sop_version: 1
updated: 2026-11-29
---
```

`verified_jobs` lists only jobs that completed and whose artifacts were checked.
`verified_verdict` = `fail` when the operator cannot be used as designed (e.g. the
alignment operator that only accepts nucleotides).

## 0. Contract in one paragraph

What goes in, what comes out, what the caller must guarantee, one sentence on when
NOT to use it.

## 1. Identity and provenance

kind, id, version, code_sha, entry point, declaring module, documentation sidecar,
source file(s) with line counts, library bundle that ships it, related operators
(the ones a user typically confuses it with, and how they differ).

## 2. Ports, forms and metadata (machine truth)

For each input port: index, dims names (exact strings), labels convention, accepted
representations, whether `input_count` applies, and what happens when the port count
is wrong. For each output: dims, labels, representation, and the exact `info` keys
written. Then a table of `info` keys **read** by the implementation: key, required?,
expected type/shape, effect when missing.

Tables:

```
| port | dims | labels | representation | required | wrong-count error |
|------|------|--------|----------------|----------|-------------------|
| in-0 | [feature, sample] | feature auto, sample auto | dense form | yes | `...` |
```

```
| info key | written by | required | semantics |
|----------|-----------|----------|-----------|
```

## 3. Parameters

One row per parameter in the descriptor schema:

```
| name | type | default | allowed values / range | required | effect | violation error |
```

Then, for every parameter whose effect is non-obvious, a `### name` subsection with
the code path that consumes it (`file:line`), default-resolution order (parameter →
descriptor default → implementation fallback), and the exact branch it gates.

## 4. Code logic (step by step)

Ordered walkthrough of `run()`: validation order (which error fires first matters),
data reshaping, label alignment, missing-value policy, numerical guards, output
assembly. Cite `path:line` for each step. Note any place where the implementation
disagrees with the declared contract (this is a first-class finding, not a footnote).

## 5. Mathematics

For each reported quantity:

- definition and estimator,
- exact discrete formula as implemented (LaTeX),
- assumptions / model,
- degrees of freedom or correction terms,
- numerical guards (clipping, epsilon, fallbacks) and their effect on the number,
- interpretation guidance (what a value means biologically or statistically),
- known biases in this implementation.

If the operator performs no arithmetic (pure I/O), write
`No mathematical transformation: <one-line description of the rule-based logic>`
and describe the logic instead.

## 6. Boundaries and failure modes

Two tables:

```
| precondition | violated behaviour |
```

```
| error message (verbatim) | cause | fix |
```

Include silent-wrong-answer boundaries (cases that do NOT error but return a
scientifically wrong number) — these are the dangerous ones and must be labelled
`SILENT`.

## 7. Complexity and resources

Time complexity in n (rows), m (columns), k (categories) with the dominant term and
the code line that causes it; space complexity incl. materialisation
(`dense` vs `sparse`), and the practical limit observed (matrix size, port count
≤ 20, timeouts). Note if the operator is O(n²) in a way that will hit a wall at a
concrete n.

## 8. Environment, dependencies, resources

Isolated environment name, exact package pins from the descriptor, external binaries
and catalogs/resources (with the resource ids), CPU/GPU, network endpoints, and the
prepare/repair command that makes the environment ready. State whether the operator
degrades when a resource is missing (and with which message).

## 9. Recommended usage (verified recipes)

A canonical graph fragment (YAML or JSON node + edges) that is known to validate and
run, the request/job id that proves it, and a "do / don't" contrast table. Include
the reader that must precede it and the exporter that must follow it (or state that
the output cannot be exported as CSV and why).

## 10. Pitfalls

Numbered list. Each item: symptom → root cause (`file:line` if in code, else
"contract gap") → exact fix. Mark upstream defects as `UPSTREAM:`. Add `zh:` one-line
restatement when the trap is easy to misread.

## 11. Pre-submit checklist

- [ ] checks an agent can perform with MCP only (`operon_validate`,
      `operon_workflow_check_environment`, port counts, label spelling, dtype, path
      staging, environment readiness).
- [ ] expected output shape/dims/labels.
- [ ] the number to sanity-check against (orders of magnitude or a known reference).

## 12. Evidence

Jobs, artifact paths, md5s, and which report section cites the number. Link the
coverage entry.
