# Archive

**Answers:** what frozen history is kept, and where its replacement lives.

Everything here is frozen history. It is kept because reports, audits and live
tests cite it; nothing here is an implementation authority. When a page here and
a current page disagree, the current page wins.

| Item | Archived | Replacement / why |
| --- | --- | --- |
| `OPERON-TECHNICAL-REPORT-2026-12-10.md` | 2026-12-10 | Superseded by `../OPERON_TECH_REPORT.md`; one-page pointer |
| `HANDOVER-2026-12-10.md` (was `docs/coverage/`) | 2026-12-10 | 5.x round handover; live plan-contract tests read it by path |
| `test-spec-desktop.md` (was `docs/design/`) | 2026-12-10 | Desktop test specification; superseded by `../design/TEST-SPEC-6.0.md`, still parsed by `tests/test_plan_contract.py` |
| `test-spec-sandbox.md` (was `docs/design/`) | 2026-12-10 | Sandbox test specification; same plan-contract dependency |
| `port-contract-inventory.md` (was `docs/design/`) | 2026-12-10 | Generated port inventory behind the 5.x port rule; reference only |
| `OPERON_3_TEST_ACCEPTANCE.md` | 2026-12-10 | 3.0 acceptance material; optional input of `scripts/package_candidate.py` |
| `OPERON_3_TEST_INSTRUCTIONS_ZH.md` | 2026-12-10 | 3.0 tester instructions; optional input of the candidate packager |
| `verification/`, `docs/coverage/**`, `docs/releases/**`, `docs/DESIGN-*-2026-12-10.md`, `docs/operators/`, `docs/ops-sop/` | 2026-12-11 | Historical evidence, round reports and generated trees; git history keeps every byte |

Rules:

1. One row per archived item: original path -> replacement or reason.
2. Archived content is immutable; supersede it with a current page instead.
3. Live pages must not link into this directory; cite the path or commit as text.
