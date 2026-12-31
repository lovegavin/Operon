# OperonSI working policy

The only product and architecture specification is the complete signed protocol set in
`docs/protocol/`. Read it directly before touching code. It supersedes every deleted
design, model, audit, handover, roadmap, release note, guide and example document.

- Do not edit, rewrite, reformat, translate or add to `docs/protocol/` without an
  explicit new user decision.
- Do not add any other product, design, architecture, process, trial, release or
  acceptance document. Do not write new Markdown under `docs/`, at repository root,
  inside packages, libraries, examples or tests.
- Do not recreate deleted documents from Git history. Old commits and generated
  artifacts are evidence only and have no authority.
- Code comments and docstrings are implementation notes, not specifications. When
  describing behaviour, cite the authoritative protocol file rather than inventing
  a second architecture.
- Legal attribution files under `THIRD_PARTY_NOTICES/`, `LICENSE` and `NOTICE` are
  not product documentation and must be retained.
- Record implementation evidence as tests or machine-readable test output, not as a
  narrative document. Passing small tests, successful packaging, a pushed commit,
  a smoke run or an old UI recording never establishes acceptance.
- Keep the working tree truthful: unfinished implementations must not be presented
  as launchable, and no acceptance film may be made from a historical build.

`tests/test_documentation_policy.py` and `scripts/check_docs.py` enforce the
repository document boundary. `AGENTS.md` itself is the sole agent-policy file.
