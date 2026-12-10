# Archive

**Answers:** what is kept as frozen history and why.
Everything here is **frozen history**. It is kept because reports and audits
cite it; nothing here is an implementation authority. When a page here and a
current page disagree, the current page wins.

| Item | Date | Why archived |
| --- | --- | --- |
| `OPERON-TECHNICAL-REPORT-2026-12-10.md` | 2026-12-10 | Rewritten and superseded by `../OPERON_TECH_REPORT.md`; kept as a one-page pointer |
| `../coverage/`, `verification/` | 2026-12-10 及以前 | Audit evidence and round handovers from the 5.x line; removed from the tree in the 2026-12-11 cleanup and retained in git history |

Rules:

1. Add a dated row above when archiving; never edit archived content to match
   newer decisions — supersede it with a current page instead.
2. Point-in-time numbers inside archived files are not maintained.
3. Superseded trees (`docs/coverage/`, `verification/`, `docs/releases/`) are
   deleted rather than browsed: cite the commit instead of the old path.
