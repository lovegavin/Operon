# Operon 1.0.0 — release notes

> **CANDIDATE STATUS — 2026-12-18 (Asia/Shanghai) — BUILD102 MCP ENDPOINT AND CANVAS GEOMETRY CANDIDATE ONLY; NOT FINAL RELEASE ACCEPTANCE; NO FRESH BUILD102 V2 ACCEPTANCE CLIPS (0/58); ORIGINAL ALL-1079 UNMET.**
> The user's run-only remote policy and active goal remain governing. Build102 supersedes build101 as the candidate under test. Build101 and all earlier candidates, artifacts and acceptance counts are historical and do not count for build102. The lead directed packaging to freeze build102 after the MCP endpoint-discovery and Studio canvas-geometry changes.
> Against the sealed build101 source snapshot, packaging measured **five changed existing files**: three runtime files (`operon/mcp_service.py`, `operon/root_cli.py`, `operon/serve.py`), the Studio bundle (`src/web/v0/studio/app.js`), and one existing test (`tests/test_mcp_parity_v0.py`). It measured **17 additions**: the new test file `tests/test_studio_canvas_geometry.py` and sixteen automatic asset-fetch snapshots (eight status and eight verify files). It measured **eight removals**, all older automatic asset-fetch status snapshots. Those snapshot rotations are not product source or acceptance evidence. See `docs/audit/1.0.0/BUILD102-MCP-ENDPOINT-CANVAS-GEOMETRY-CANDIDATE-2026-12-18.md`.
> Build102 makes the active serve endpoint discoverable to a separate CLI process through a non-secret, PID-checked local runtime record, with explicit endpoint/environment precedence retained. It normalises Studio canvas pointer coordinates for CSS zoom and retains canvas view position and zoom in undo/redo snapshots. These are code and contract-test changes; packaging did not run a browser or record a new acceptance clip.
> **Packaging-measured local checks:** a targeted MCP and Studio suite (eleven test modules; see the evidence log) **exit 0 — 138 passed, 1 warning in 20.76s**. The five new canvas-geometry contract tests **exit 0 — 5 passed in 0.20s**. Windows Node v24.20.0 syntax check of canonical `src/web/v0/studio/app.js` **exit 0** with empty stdout/stderr. These are local checks, not browser/live acceptance or whole-repository green status. The lead separately reported a focused run of 116 passed with 1 warning and a passing Node check; full-repository pytest was reported by the lead as pre-existing uncollectable with 23 errors from missing optional sklearn/rdkit/torch dependencies and legacy imports. Packaging attributes those reports to the lead and did not rerun the full repository.
> **Scan status:** no vulnerability scanner report was produced for this candidate. No vulnscan, trivy, grype or pip-audit scanner was configured and no prior report was available (lead confirmed); no CVE-free or scan-clean claim is made.
> **Observed limits and provenance:** packaging did not edit product source/frontend, restart the server, execute Windows setup, record video, render SRT or perform fresh V2 acceptance. The previously known stale logout assertion remains unwaived. `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule, not independently authenticated proof of origin. No fresh build102 acceptance video or SRT was produced by packaging.
> Everything below this block is historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS — 2026-12-18 (Asia/Shanghai) — BUILD101 MCP PARITY CANDIDATE ONLY; NOT FINAL RELEASE ACCEPTANCE; NO FRESH BUILD101 V2 ACCEPTANCE CLIPS (0/58); ORIGINAL ALL-1079 UNMET.**
> The user's run-only remote policy and active goal remain governing. Build101 supersedes build100 as the candidate under test. Build100 and all earlier candidates, artifacts and acceptance counts are historical and do not count for build101. The lead directed packaging to freeze build101 after the MCP/Studio authorization-parity patch and its documentation updates.
> Against the sealed build100 source snapshot, packaging measured **11 changed existing files**: seven runtime files (`operon/mcp_server.py`, `operon/mcp_service.py`, `operon/root_cli.py`, `operon/serve.py`, `src/web/v0/app.py`, `src/web/v0/auth.py`, `src/web/v0/studio/app.js`), two existing tests (`tests/test_mcp_v0.py`, `tests/test_web_v0.py`), and two documentation files (`docs/design/OPERON-MODEL-1.0.0.md`, `docs/user/TRIAL-GUIDE-1.0.0.md`). One test file was added (`tests/test_mcp_parity_v0.py`). Automatic asset-fetch scheduler snapshot rotations are separately listed in the evidence; they are not product source or acceptance evidence. See `docs/audit/1.0.0/BUILD101-MCP-PARITY-CANDIDATE-2026-12-18.md`.
> Build101 aligns MCP and Studio with the shared catalog role policy. MCP exposes the whole catalog, computes `tools/list` from the effective token's account, role and scope on each request, and keeps ticket gating unchanged. Studio's `can_execute` uses the same shared `role_allows` policy rather than a separate hard-coded agent exception. `mcp-token.issue` returns a one-time copyable client configuration; it is rendered from the same payload returned by the CLI and can use `OPERON_MCP_URL` for the active serve endpoint. The previously implemented one-time-config cleanup on successful revocation remains in force.
> **Packaging-measured local checks:** canonical focused gate **exit 0, FOCUSED: PASS — 322 passed, 2 skipped** (batches: 121 passed/1 warning in 34.07s; 105 passed/1 warning in 9.08s; 96 passed, 2 skipped/1 warning in 20.94s). The targeted MCP parity suite **exit 0 — 134 passed, 1 warning in 19.78s**. Windows Node v24.20.0 syntax check of canonical `src/web/v0/studio/app.js` **exit 0** with empty stdout/stderr. Static patch review rc 0 covered the seven changed runtime files against the immutable build100 archive. These are local checks, not browser/live acceptance or whole-repository green status.
> **Observed limits:** packaging also observed an exploratory broader MCP-related run with **144 passed, 3 failed**; the failures are `test_mcp_agent_contracts.py::test_sessions_always_return_an_items_envelope`, `test_mcp_agent_contracts.py::test_workflows_default_to_labels_and_keep_the_full_view_reachable`, and `test_mcp_adapter_gaps.py::test_local_prepare_accepts_dependencies_and_repair_route`. They are not waived or claimed fixed. The lead separately reports the latest focused run as 116 passed/1 warning, a passing Node check, and full-repository pytest remaining pre-existing **uncollectable with 23 errors** from missing optional sklearn/rdkit/torch dependencies and legacy imports; packaging attributes those lead-reported observations and does not claim a whole-repository green suite. The previously known stale logout assertion remains unwaived.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin. No fresh build101 acceptance video or SRT was produced by packaging.
> Everything below this block is historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS — 2026-12-18 (Asia/Shanghai) — BUILD100 MCP REVOKE-CONFIG CLEANUP CANDIDATE ONLY; NOT FINAL RELEASE ACCEPTANCE; NO FRESH BUILD100 V2 ACCEPTANCE CLIPS (0/58); ORIGINAL ALL-1079 UNMET.**
> The user's run-only remote policy m18398 and active goal rev18 remain governing. Build99 is invalidated and superseded for delivery: although token revocation succeeded, its `revokeToken` branch only pretty-printed the response and did not clear the one-time MCP client configuration, leaving the credential visible and copy-enabled. Build99 and all earlier candidates, artifacts and acceptance counts are historical and do not count for build100. The lead directed packaging to freeze build100 from current canonical source after the cleanup fix.
> Against the frozen build99 source snapshot, packaging measured **two changed existing files**: `src/web/v0/studio/app.js` (`f70ee1b51c7775c370b53d202646d83470b157116747cda93b7847af2936cb4e` → `b3045679738a22156f0b188e1b1b7ed6545775dd2cee86d76d750797e121f3bd`) and `tests/test_studio_account_tickets.py` (`27bf1c20d7a41dbe075e8c6b995addac5d82e54ec994dc15fe68b0e7d9762a71` → `d8b5a8284b314eb46487b4e1cfaf85b2548ad62a3c965886bebc2f0879f7fbf0`). The remaining snapshot differences are automatic `asset-fetch` scheduler rotations (four added, two removed), not product source or acceptance evidence. `app.py`, `status.py` and `studio/index.html` remain byte-identical to build99. See `docs/audit/1.0.0/BUILD100-MCP-REVOKE-CONFIG-CLEANUP-CANDIDATE-2026-12-18.md`.
> The build100 cleanup changed `revokeToken` to retain the command response as `document`, render it, and call `hideMcpClientConfig()` when `document.ok` is true **before** reloading the token list. This hides and clears the one-time configuration text and disables its copy control after a successful UI revocation; a failed command is not treated as success. The build99 host-truth status, copyable MCP client configuration, automatic Canvas slot pinning and collapsed Advanced JSON behavior otherwise remain in the source delta described below.
> **Lead-reported acceptance probe (not repeated by packaging):** after the patch, a live browser probe issued an MCP token, parsed the copyable config and verified its URL and Bearer value against the raw one-time key, then used the UI revoke control and accepted confirmation. Afterwards the config was hidden, its text was empty, copy was disabled and the revoked token row was gone. The lead reports all probe-issued tokens were revoked and no secrets were printed. Packaging did not restart the server, record or inspect video/SRT, or run live browser automation; these observations are attributed to the lead.
> Packaging independently measured the canonical focused gate **exit 0, FOCUSED: PASS — 322 passed, 2 skipped** (batches: 121 passed/1 warning in 36.59s; 105 passed/1 warning in 11.83s; 96 passed, 2 skipped/1 warning in 22.46s); its selected eight-file Studio/account/web suite **exit 0 — 91 passed, 1 warning in 60.35s**; and Windows Node v24.20.0 `--check` **exit 0** on canonical `src/web/v0/studio/app.js` (empty stdout/stderr). Static patch review rc 0 compared the four previously changed harness files with the immutable build99 archive: only `studio/app.js` differed, and the strengthened pytest source-contract test passes locally. Static source assertions and local tests are not a browser acceptance run. The previously known stale logout assertion is not waived; these focused checks are not whole-repository green status or release acceptance.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin and must not be described as such.
> Everything below this block is historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS — 2026-12-18 (Asia/Shanghai) — BUILD99 HOST-TRUTH, MCP CLIENT CONFIG AND CANVAS SLOT-UI CANDIDATE ONLY; NOT FINAL RELEASE ACCEPTANCE; NO FRESH BUILD99 V2 ACCEPTANCE CLIPS (0/58); ORIGINAL ALL-1079 UNMET.**
> The user's run-only remote policy m18398 and active goal rev18 remain governing. The lead reports that build98, including its provisional V2-50 acceptance, is superseded for delivery after this rebuild and directed packaging to freeze build99 from current canonical source. Build98 and all earlier candidates, artifacts and acceptance are historical and do not count for build99.
> Against the sealed build98 evidence snapshot, packaging measured four changed source files: `src/web/v0/app.py` (`363eca15289baede5f410e6c1751e250a8929eccf6237353edf1dc5903f64a38` → `f2be6358660e9e3c2ff128354db5069c2734bf3e96371abe5924ddaefad1fea8`), `src/web/v0/status.py` (`214a088182cd8f902948ee6fd72ed42f010d809bc809b69930aa2b255229aee0` → `6bd1caf9b4fb315439f1950a3577c76e41f6d35fc40f4292d6f6578a9423c0cd`), `src/web/v0/studio/app.js` (`e77c13b948ada02ced40b880244be22c30726e9641fddfede7b56d88b9a018d1` → `f70ee1b51c7775c370b53d202646d83470b157116747cda93b7847af2936cb4e`), and `src/web/v0/studio/index.html` (`55c1c0e8d496e132b241879fc9febf29daf6d5370c7ecb28d32d7141088ff869` → `265f367a97be1c79644d9b98f3e4d45a01e86849342e8c0ac79ef0731156e06e`). The remaining snapshot entries are automatic `asset-fetch` scheduler rotations, not product source or acceptance evidence. No other existing source or test changed. See `docs/audit/1.0.0/BUILD99-HOST-TRUTH-MCP-CLIENT-CANVAS-CANDIDATE-2026-12-18.md`.
> The running-host status document now reports the serving process, its PID and its start time as the host row when the host supplies them, rather than treating a missing separate host-status snapshot as a stopped host. After a successful Studio token issue, **My** (`我的`) shows a copyable Streamable HTTP `mcpServers.operon` client configuration with the raw bearer token returned by that issue; the token list does not display raw tokens. The Canvas no longer shows a slot chooser or slot version; when no saved node slot is present, the builder automatically pins from the operator runtime declaration or an installed binding. Saved graph-node slot fields are still accepted and honored by the build model. The Advanced JSON disclosure edits all parameters.
> Packaging independently measured the canonical focused gate **exit 0, FOCUSED: PASS — 322 passed, 2 skipped** (121 + 105 + 96, with two skips in the last batch); its selected eight-file Studio/account/web suite **exit 0 — 90 passed, 1 warning**; and Windows Node v24.20.0 `--check` **exit 0** on canonical `src/web/v0/studio/app.js`. The lead reports its focused pytest run as 52 passed and a live build99 browser smoke passing for host text, warnings, copyable token configuration and the collapsed/expanded Advanced JSON inspector. Packaging did not repeat that live browser smoke, restart the server, run browser automation, live remote E2E, recording or video validation, and did not inspect browser artifacts. The previously known stale logout assertion is not waived. These local focused checks are not whole-repository green status or release acceptance.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin and must not be described as such.
> Everything below this block is historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS — 2026-12-18 (Asia/Shanghai) — BUILD98 TICKET-GATE STUDIO CANDIDATE ONLY; NOT FINAL RELEASE ACCEPTANCE; NO FRESH BUILD98 V2 ACCEPTANCE CLIPS (0/58); ORIGINAL ALL-1079 UNMET.**
> The user's run-only remote policy m18398 and active goal rev18 remain governing. The lead reports that build97 was superseded for delivery and directed packaging to freeze build98 from canonical source after the Studio ticket flow was updated to use the existing shared one-shot elevation path. Build97 and all earlier artifacts and acceptance are historical/superseded for delivery and do not count for build98.
> Packaging measured exactly one changed existing source file against the sealed build97 evidence snapshot: `src/web/v0/studio/app.js` (`b904dc18b23d70565d3a5b34cd767f2c09668a8fc7640230076ac393cf3b9b34` → `e77c13b948ada02ced40b880244be22c30726e9641fddfede7b56d88b9a018d1`). It also measured one added test, `tests/test_studio_account_tickets.py` (`27bf1c20d7a41dbe075e8c6b995addac5d82e54ec994dc15fe68b0e7d9762a71`), plus two rotated automatic `asset-fetch` scheduler snapshots and one removed old scheduler snapshot; no other existing file changed. Account mutations and the generic command form now use the existing `withTicket`/`commandWithTicket` challenge, prompting on `ticket_required` and retrying the same command and arguments once with the one-shot ticket. The added tests inspect the Studio source contract and the six ticket-protected `account.*` declarations. See `docs/audit/1.0.0/BUILD98-TICKET-GATE-STUDIO-CANDIDATE-2026-12-18.md`.
> Packaging independently measured the canonical focused gate **exit 0, FOCUSED: PASS — 322 passed, 2 skipped**; its selected eight-file Studio/account/web suite **exit 0 — 90 passed, 1 warning**; and Windows Node v24.20.0 `--check` **exit 0** on canonical `src/web/v0/studio/app.js`. The lead reports a focused Studio run of 29 passing tests and a live pointer probe passing the full ticket lifecycle; packaging did not repeat that live probe. Packaging did not rerun the broader Studio glob, browser automation, a live-server restart, live remote E2E, or recording; these local checks are not acceptance evidence. Candidate artifacts/evidence are under `.release/build98-ticket-gate-studio-candidate/` and its `-evidence` sibling; the evidence README and manifests are authoritative for post-build checks.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin and must not be described as such.
> Everything below this block is historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS — build97 was superseded for delivery by the build98 ticket-gate Studio candidate after canonical Studio source changed post-freeze; it was not final release acceptance; no fresh build97 V2 acceptance clips (0/58); original ALL-1079 unmet.**
> The user's run-only remote policy m18398 and active goal rev18 remain governing. The lead reports that build96 was superseded and directed packaging to freeze build97 from canonical source after restoring the one-shot command-ticket gate for account mutations and aligning the model and catalog. Build96 and all earlier artifacts and acceptance are historical/superseded for delivery and do not count for build97.
> Packaging measured exactly five changed existing files against the sealed build96 evidence snapshot: `operon/builtin.json` (`eb60f420a2a6fab1ec79a9ca8f02fbe9d46a5aec50b69bc96288513094b0bd12`), `tests/test_web_v0.py` (`282b94ebf8fd0daae7de5e22a74d99d94ae02dba6c5743ef64af902f0f2cfef9`), `tests/test_catalog_drift.py` (`9a5dc656c350bd3715b163bddaf74c87589232f484a8527ca9c6972ef41223e0`), `docs/design/OPERON-MODEL-1.0.0.md` (`16a4d0e6141cd02ccc65e8ca5c80bf9a9da2c59d3f186d900e2626f0adb6c59b`), and `docs/design/COMMAND-CATALOG.md` (`f7619838064c994dad3ebc1d290399aa63ace06ce60b7b1424a86bc5bc37e3cb`). Six built-in account mutation commands now declare ticket `command` instead of `none`; the tests exercise ticketless denial with no receipt/state change, valid one-shot elevation, wrong-purpose-ticket refusal, and catalog/model agreement. The lead's later documentation-only correction updated the authoritative model wording; packaging re-snapshotted before freeze. See `docs/audit/1.0.0/BUILD97-TICKET-GATE-CANDIDATE-2026-12-18.md`.
> Packaging independently measured the canonical focused gate **exit 0, FOCUSED: PASS — 322 passed, 2 skipped**; its selected five-file ticket/catalog/account/authorization/module-CLI suite **exit 0 — 89 passed, 1 warning**; and Windows Node v24.20.0 `--check` **exit 0** on canonical `src/web/v0/studio/app.js`. The lead reported its pre-documentation five-suite run as 93 passed and a regenerated-catalog check as 8 passed. Packaging did not rerun the broader Studio glob, browser automation, a live-server restart, live remote E2E, or recording; these local checks are not acceptance evidence. Candidate artifacts/evidence are being produced under `.release/build97-ticket-gate-candidate/` and its `-evidence` sibling; the evidence README and manifests are authoritative for post-build checks.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin and must not be described as such.
> Everything below this block is historical, superseded status.


> **HISTORICAL SUPERSEDED STATUS — build96 task-progress receipt-scroll candidate was superseded for delivery by the build97 ticket-gate candidate; it was not final release acceptance; no fresh build96 V2 acceptance clips (0/58); original ALL-1079 unmet.**
> The user's run-only remote policy m18398 and active goal rev18 remain governing. The lead reports that build95 exposed a receipt-scroll defect during V2-38 and directed packaging to freeze the next candidate build96 from canonical source. Build95 and all earlier artifacts and acceptance are historical/superseded for delivery and do not count for build96.
> Packaging measured exactly two changed source/test files against the sealed build95 evidence snapshot: `src/web/v0/studio/app.js` (`b904dc18b23d70565d3a5b34cd767f2c09668a8fc7640230076ac393cf3b9b34`) and `tests/test_studio_task_progress.py` (`0d90562165326d1a166cffeffd918f760d65d8f526b277e297f0540e9825b253`). The receipt view now rechecks its requested receipt ID after the asynchronous refresh and, when the rendered detail is visible, scrolls that detail into view (`block: "start"`). The progress test extracts the real `showReceipt` function and asserts the refresh/reveal order, stale-response guard, rendered-detail target, and removal of button-container scrolling. See `docs/audit/1.0.0/BUILD96-TASK-PROGRESS-RECEIPT-SCROLL-CANDIDATE-2026-12-18.md`.
> The lead reports a real probe measured `scrollY` moving from 8714 to 13640 with the receipt visible, 12 targeted tests passing, and a 74-pass/one-known-logout-failure broader run. Packaging independently measured the focused gate **exit 0, FOCUSED: PASS — 321 passed, 2 skipped**; the targeted seven-file task-progress/Studio/account suite **exit 0 — 58 passed, 1 warning**; and Windows Node v24.20.0 `--check` **exit 0** on canonical and delivered JavaScript. Packaging's broader Studio glob **exit 1 — 94 passed, 2 failed**: the known stale logout assertion (`tests/test_web_v0_studio_logout.py`, missing `capsulePoolFilter.root = "all";`) and an additional `tests/test_studio_import_root.py` failure at `/api/jobs` (`422`, frozen-capsule path containment). The latter also failed when rerun alone (**1 failed, 4 passed**) and has not been fully triaged or waived; the test and path-containment code are unchanged by this two-file delta. Packaging did not perform browser automation, a live server restart, live remote E2E, or recording; these local checks are not acceptance evidence. Candidate artifacts/evidence are being produced under `.release/build96-task-progress-receipt-scroll-candidate/` and its `-evidence` sibling; the evidence README and manifests are authoritative for post-build checks.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin and must not be described as such.
> Everything below this block is historical, superseded status.


> **HISTORICAL SUPERSEDED STATUS — build95 was invalidated for final delivery after the reported V2-38 receipt-scroll defect and superseded by the build96 task-progress receipt-scroll candidate; it was not final release acceptance; no fresh build95 V2 acceptance clips (0/58); original ALL-1079 unmet.**
> The user's run-only remote policy m18398 and active goal rev18 remain governing. The lead reports build94 exposed further product defects and directed packaging to freeze the next candidate build95 from canonical source. Build94 and all earlier artifacts and acceptance are historical/superseded for delivery and do not count for build95.
> Measured changes from the sealed build94 payload are four modified source/test files and one added test: `operon/capsules/build.py`, `operon/root_modules.py`, `src/web/v0/studio/app.js`, `tests/test_capsules_v0.py`, and new `tests/test_studio_task_progress.py`. The changes isolate unreadable stored capsule records from healthy siblings in list/verify handling, report missing installed capability context as not verified rather than a pass, surface invalid visible records in Studio, and refresh task progress before the slower receipt join with post-join reconciliation. The account-lock status hoist from build94 remains present. See `docs/audit/1.0.0/BUILD95-CAPSULE-ISOLATION-TASK-PROGRESS-CANDIDATE-2026-12-18.md`.
> Packaging measured pre-documentation snapshot `4d723fb67429d1b344ad50495cb8fa069329b2d6c0d11c47b2cde2e7daec7ede` (4,264,096 bytes), unchanged after tests; its delta from the build94 evidence snapshot is those source/test changes plus automatic asset-fetch scheduler snapshot rotation, not product source. Canonical focused gate: **exit 0, FOCUSED: PASS — 321 passed, 2 skipped** (120, 105, and 96 passed with 2 skipped). Packaging's targeted seven-file capsule/slot/task-progress suite: **exit 0 — 53 passed in 2.25s**. Windows Node v24.20.0 `--check` on delivered app.js: **exit 0**. A named stale logout assertion, `tests/test_web_v0_studio_logout.py`, remains **exit 1 — 1 failed, 2 passed**; the packaged build94 app.js also lacks its expected `capsulePoolFilter.root = "all";` token, so it is not introduced by these changes, is not waived, and no whole-repository green claim is made. These are local source/text tests and a syntax check only; packaging did not run browser automation, a live server restart, live remote E2E, or recording. Candidate artifacts/evidence are being sealed under `.release/build95-capsule-invalid-records-task-progress-candidate/` and its `-evidence` sibling; the evidence README and manifests are authoritative for post-build checks.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin and must not be described as such.
> Everything below this block is historical, superseded status.


> **HISTORICAL SUPERSEDED STATUS — build94 was followed by further exposed fixes and superseded for delivery by the build95 capsule-record isolation/task-progress candidate; it was not final release acceptance; no fresh build94 V2 acceptance clips (0/58); original ALL-1079 unmet.**
> The user's run-only remote policy m18398 and active goal rev18 remain governing. The lead invalidated build93 after the live V2-05 owner Accounts check crashed with `displayState is not defined`: the earlier lock-label variables were scoped inside the manager-only branch but used by the status cell for every account row. Build92 and build93 artifacts and acceptance are invalid/superseded for delivery.
> The lead patched only `src/web/v0/studio/app.js` (`ee6d15da9e15fd7a38cb5fafc56e181a9cbfe30531e87672d9574439a5ce2459`), moving row-local `stateName` and `displayState` before the manager/action branch so locked status is computed for read-only rows too; enable/disable remain suppressed while locked and Unlock remains available. The lead strengthened `tests/test_studio_account_lock_status.py` (`2e78d252129cde80fd511b97b97992cd1023244bdb001393c5a1f52b5c0f6cb6`), whose source extraction now asserts those variables occur before `if (manager) {`.
> Packaging measured snapshot `9c4f8e521494875ce5bcd7f6f368bea0a98886441ed52911ccf3eeb53ffaab85` (pre-doc, 4,260,267 bytes), whose only delta from the build93 evidence snapshot is those two files. Packaging ran the canonical focused gate: **exit 0, FOCUSED: PASS — 319 passed, 2 skipped**. Targeted five-file account/Studio/UI suite: **exit 0 — 48 passed, 1 warning**. Windows Node v24.20.0 `--check` on canonical app.js: exit 0 (WSL has no `node`; that attempt is recorded as rc127, not a pass). An isolated Node Function-scope harness executed the extracted delivered renderer: **exit 0 — 5 scenarios, 35 checks passed** for manager/read-only and active/disabled/locked rows; it is not a browser, DOM/CSS, live-server, live remote E2E, or recording result. See `docs/audit/1.0.0/BUILD94-ACCOUNT-LOCK-STATUS-RECOVERY-CANDIDATE-2026-12-18.md`.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin and must not be described as such.
> Build93 was invalidated for final acceptance by the reported live V2-05 `ReferenceError`; all earlier builds are likewise historical for delivery and their clips/evidence do not count for build94. Everything below this block is historical, superseded status.


> **HISTORICAL SUPERSEDED STATUS — build93 was invalidated for final acceptance after the reported live V2-05 owner Accounts crash (`displayState is not defined`); this withdrawn account-lock candidate was not final release acceptance; no fresh build93 V2 acceptance clips (0/58); original ALL-1079 unmet.**
> The user's run-only remote policy m18398 and active goal rev18 remain governing. Launch/acceptance of build92 was invalidated because its Studio account list displayed transiently locked rows with their persistent `active` status and could offer the enable/disable action while locked. The lead patched only `src/web/v0/studio/app.js` (`ca77d1f157bc2a14ccdeec8dd4f5a8df3bfba84ee2f8ba351d5998dcbf284b67`): the row's effective display state is `locked` when `row.locked` is true, and enable/disable row actions are suppressed while locked; unlock remains available. The lead added `tests/test_studio_account_lock_status.py` (`f3e887d9cd4047fa4f94c30857b3ee2c00ebe252bd77677b5daa50719dbee0b4`) with two source-assertion tests. Those assertions inspect the delivered JavaScript text; they are not browser automation or proof of runtime rendering.
> Packaging independently reviewed the unchanged-to-frozen build92 versus build93 `app.js` difference and ran the canonical focused gate: **exit 0, FOCUSED: PASS — 319 passed, 2 skipped** (120 passed; 105 passed; 94 passed, 2 skipped). Packaging also ran `python3 -m pytest -q -p no:cacheprovider tests/test_studio_account_lock_status.py tests/test_accounts.py tests/test_web_v0.py`: **exit 0 — 51 passed, 1 warning**. These are local tests only; packaging did not perform browser automation, a live server restart, live remote E2E, or recording/video validation for build93.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin and must not be described as such.
> Build92 artifacts and all earlier build history are invalidated/superseded for delivery and retained only as historical records; do not use build92 as a release candidate and do not treat its prior evidence as build93 acceptance. See `docs/audit/1.0.0/BUILD93-ACCOUNT-LOCK-STATUS-CANDIDATE-2026-12-18.md`. Everything below this block is historical, superseded status.


> **HISTORICAL SUPERSEDED STATUS — build92 was invalidated for final acceptance by a real Studio account-lock UI defect; this withdrawn run-only remote cross-root candidate was not final release acceptance; no fresh build92 V2 acceptance clips (0/58); original ALL-1079 unmet.**
> The user run-only remote policy m18398 and active goal rev18 supersede build91. Cross-root is execution-only: each root is managed only by its own local account; a remote root is only a compute target; management data (slots, operator libraries, assets, plans, graphs, capsule pools, files and receipts beyond the returned run record) is not exposed across roots. The lead reports the backend and UI rewrite integrated and its lead gate passing 130 checks. Packaging did not perform browser, live remote E2E or video checks.
> Before final freeze, an independent audit identified a provenance-binding defect: `run.start` did not check that a caller-supplied operation log's `capsule_id` matched the requested capsule. The lead reports patching exactly three frozen canonical files: `operon/root_cli.py` (`de1ee0bf367a33695a322e23712a86005d853d4a0dd2ad5e895831de982c2660`), `src/web/v0/app.py` (`363eca15289baede5f410e6c1751e250a8929eccf6237353edf1dc5903f64a38`), and `tests/test_operation_log.py` (`853c539c2c593418392f05e5d03b6ff980ea29e3723af2dbb91dc04e271cbdb6`); the lead reports the affected gate passing 56 tests. Packaging independently verified these hashes and, on the frozen tree, measured focused gate **319 passed, 2 skipped, exit 0** (120 passed; 105 passed; 94 passed, 2 skipped), `tests/test_operation_log.py` **8 passed, exit 0**, the named capsule-binding regression **1 passed, exit 0**, and `tests/test_root_remote.py` **27 passed, 1 warning, exit 0**. These are local test results, not evidence of a successful independent live remote E2E.
> **Provenance trust caveat:** `operation_log.origin_root_id` is a caller-flow context bound to the account and capsule. A remote receiver cannot independently authenticate an arbitrary origin root ID; it is not cryptographic proof of origin and must not be described as such.
> Build91 artifacts and all earlier build history are obsolete for delivery and retained only as historical records; prior clips are not accepted for build92. Packaging has not started recording. See `docs/audit/1.0.0/BUILD92-RUN-ONLY-REMOTE-CANDIDATE-2026-12-17.md`. Everything below this block is historical, superseded status.


> **HISTORICAL SUPERSEDED STATUS — build91 canonical-capsule creator-detail candidate, obsolete under the build92 run-only policy; CANONICAL-CAPSULE CREATOR-DETAIL REGRESSION-TEST CANDIDATE ONLY; NOT FINAL RELEASE ACCEPTANCE; FRESH BUILD91 V2 ACCEPTANCE 0/58.**
> The lead reports that build90 is invalidated for final acceptance and superseded by build91: task-audit found its new regression test used handcrafted capsule/1 documents that were not valid and proved only the creator-detail branch, not canonical builder/list-detail parity. The lead reports the test was strengthened in `tests/test_web_v0.py` only to build REAL capsule/1 documents through `operon.capsules.build.build_capsule` (native `created_by` account/root_id and legacy username), check capsule.list visibility parity, `/api/capsules` detail and `capsule.verify`, and retain the canonical `created_by` shape. `src/web/v0/app.py` is unchanged at `bb52e7f4e1b2cf8c0bc41795eb67e3613c15162f4945fb046624cb63ee366962`. Packaging independently measured exactly one changed existing source file from the build90 frozen tree (the strengthened test), reran the canonical focused gate and the relevant web/node checks, and is producing build91. These packaging-run checks are not browser, live API, remote E2E, recording, or video acceptance and are not a final release declaration. Build90 and earlier builds are invalidated/historical; all build89 clips are withdrawn (one had been recorded, V2-49). Fresh build91 V2 acceptance is 0/58 and original ALL-1079 deployment acceptance remains unmet. See `docs/audit/1.0.0/BUILD91-CANONICAL-CAPSULE-DETAIL-REGRESSION-TEST-CANDIDATE-2026-12-17.md`.
> Packaging-run evidence on this candidate: canonical focused gate `/mnt/d/tmp/build91-focused-gate.log` exit 0, `FOCUSED: PASS`, batches 105 passed; 105 passed; 94 passed, 2 skipped = **304 passed, 2 skipped**. The lead-named focused web suite `/mnt/d/tmp/build91-focused-web-suite.log` exit 0, **64 passed, 1 warning**; the strengthened `test_capsule_detail_accepts_native_creator_identity` node `/mnt/d/tmp/build91-creator-identity-test.log` exit 0, **1 passed, 1 warning**. Candidate artifacts are under `/home/gavin/Operon/.release/build91-canonical-capsule-creator-auth-candidate/`; post-build hashes, archive checks, isolated smoke and sealed evidence are authoritative only after independent verification in `/home/gavin/Operon/.release/build91-canonical-capsule-creator-auth-candidate-evidence/`. Everything below is retained as historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS (build90 capsule-detail creator-authorization candidate; invalid for final acceptance after task-audit found its regression used invalid handcrafted capsule/1 documents and did not prove canonical builder/list-detail parity; superseded by build91 real-builder regression) - 2026-12-17T12:46:35+0800 (Asia/Shanghai) - POST-BUILD89 CAPSULE-DETAIL CREATOR-AUTHORIZATION HOTFIX CANDIDATE build90 ONLY; NOT FINAL RELEASE ACCEPTANCE; FRESH BUILD90 V2 ACCEPTANCE 0/58.**
> The lead reports a post-build89 product P0: ordinary agent access to its own capsule detail returned 404, while owner bypass worked. The lead reports the root cause was that canonical capsule `created_by` is `{account, root_id}`, while the detail route compared only `.username`; the lead reports it changed `src/web/v0/app.py` to prefer `.account` with legacy `.username` fallback, added the regression test, observed the named focused web suite passing, and verified the live API after the lead's own restart. The lead directed build89 invalidated for final acceptance, all build89 clips withdrawn (currently 1/58 recorded V2-49), and no recording started. Packaging independently measured canonical hashes and the frozen-tree delta, reran the canonical focused gate and relevant web tests, and produced build90. These packaging-run checks are not browser, live API, remote E2E, recording, or video acceptance and are not a final release declaration. Build89 is invalidated and retained only as historical material; earlier builds remain historical. Fresh build90 V2 acceptance is 0/58 and original ALL-1079 deployment acceptance remains unmet. See `docs/audit/1.0.0/BUILD90-CAPSULE-DETAIL-CREATOR-AUTHORIZATION-CANDIDATE-2026-12-17.md`.
> Packaging-run evidence on this candidate: canonical focused gate `/mnt/d/tmp/build90-focused-gate.log` exit 0, `FOCUSED: PASS`, batches 105 passed; 105 passed; 94 passed, 2 skipped = **304 passed, 2 skipped**. The lead-named focused web suite `/mnt/d/tmp/build90-focused-web-suite.log` exit 0, **64 passed, 1 warning**; the new `test_capsule_detail_accepts_native_creator_identity` node `/mnt/d/tmp/build90-creator-identity-test.log` exit 0, **1 passed, 1 warning**. Candidate artifacts are under `/home/gavin/Operon/.release/build90-capsule-detail-creator-auth-candidate/`; post-build hashes, archive checks, isolated smoke and sealed evidence are authoritative only after independent verification in `/home/gavin/Operon/.release/build90-capsule-detail-creator-auth-candidate-evidence/`. Everything below is retained as historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS (build89 task-audit agent remote-role candidate; invalid for final acceptance after the post-build89 capsule_detail creator-authorization P0 and build90 remediation) - 2026-12-17T11:21:20+0800 (Asia/Shanghai) - POST-BUILD88 TASK-AUDIT AGENT REMOTE-ROLE HOTFIX CANDIDATE build89 ONLY; NOT FINAL RELEASE ACCEPTANCE; FRESH BUILD89 V2 ACCEPTANCE 0/58.**
> The lead reports that a post-build88 task-audit P0 showed that ordinary agents could build/run remote capsules but were missing from the catalog roles for `remote.login` and `remote.use`. The lead reports the fix adds `agent` to those two roles in `operon/builtin.json`, updates the command/model docs and adds a regression test; the lead also reports focused gate passed and the new root_remote test passed, and that no more writers are active. Packaging independently confirmed the two role changes by comparing the frozen build88 package with the canonical tree, measured the snapshot delta, reran tests on the frozen build89 candidate tree, and packaged build89. Those packaging-run checks are not browser, live UI, remote E2E or video acceptance, and are not a final release declaration. Build88 is invalidated for final acceptance by this product P0 and is retained only as historical material; earlier invalid builds remain historical. All earlier recordings remain withdrawn; fresh build89 V2 acceptance is 0/58 and original ALL-1079 deployment acceptance remains unmet. See `docs/audit/1.0.0/BUILD89-TASK-AUDIT-AGENT-REMOTE-ROLES-CANDIDATE-2026-12-17.md`.
> Packaging-run evidence on this candidate: canonical focused gate `/mnt/d/tmp/build89-focused-gate.log` exit 0, `FOCUSED: PASS`, batches 105 passed; 104 passed; 94 passed, 2 skipped = **303 passed, 2 skipped**. `tests/test_root_remote.py` whole file `/mnt/d/tmp/build89-root-remote-tests.log` exit 0, **17 passed, 1 warning**; the new `test_agent_can_sign_in_and_use_remote_without_admin_privileges` alone `/mnt/d/tmp/build89-agent-remote-test.log` exit 0, **1 passed**. Candidate artifacts are under `/home/gavin/Operon/.release/build89-task-audit-agent-remote-candidate/`; post-build hashes, archive checks, isolated smoke and sealed evidence are authoritative only after independent verification in `/home/gavin/Operon/.release/build89-task-audit-agent-remote-candidate-evidence/`. Everything below is retained as historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS (build88 Round9 root-aware UI candidate; invalid for final acceptance after the post-build88 task-audit agent remote-role P0 and build89 remediation) - 2026-12-17T09:41:48+0800 (Asia/Shanghai) - ROUND-9 ROOT-AWARE GRAPH/CAPSULE UI CANDIDATE build88 ONLY; NOT FINAL RELEASE ACCEPTANCE; FRESH BUILD88 V2 ACCEPTANCE 0/58.**
> The lead reopened build87 after a new UI/product defect during the build87 acceptance attempt: V2-49 lacked a real local graph picker and V2-50 did not provide the selected-root capsule inventory, account filtering and honest remote-summary detail. The lead reports that UI-owner/lead remediation now provides a root-aware searchable local graph picker and selected-root capsule list/account filter/remote detail, and declared the canonical/staged build88 source ready for freeze with no other writers active. Those live and behavioral claims are attributed to the lead/UI owner; packaging independently measured the frozen source hashes, ran the gates below, and did not run browser automation or video acceptance. Build87 is invalid for delivery and retained only as historical material; its 0/58 fresh clips/acceptance state is not final. The lead-reported 12/58 clips accepted on build86 were already historical after later source changes. All earlier recordings remain withdrawn; fresh build88 V2 acceptance is 0/58 and original ALL-1079 deployment acceptance remains unmet. See `docs/audit/1.0.0/BUILD88-ROUND9-ROOT-AWARE-UI-CANDIDATE-2026-12-17.md`.
> Packaging-run gates on this frozen tree: canonical focused **302 passed, 2 skipped, exit 0** (`/mnt/d/tmp/build88-focused-gate.log`); new `tests/test_studio_capsule_pool.py` **6 passed, exit 0** (`/mnt/d/tmp/build88-capsule-pool-tests.log`); four explicit module/UI/bilingual files **23 passed, exit 0** (`/mnt/d/tmp/build88-module-ui-tests.log`); seven retained+module regression files **45 passed, 1 warning, exit 0** (`/mnt/d/tmp/build88-retained-and-module-tests.log`); Windows Node v24.20.0 `node --check` on canonical `app.js` exit 0 (`/mnt/d/tmp/build88-node-check.log`). A broader legacy file `tests/test_v3_studio_integration.py` still has **2 failed, 1 passed, 1 warning, exit 1** on the current tree; the same two tests fail, 1 passes on an isolated build87 packaged install (`/mnt/d/tmp/build87-broad-baseline-for88.log`), and the measured build87-to-build88 source delta does not change that file, the session runtime, operator library or fixtures. This is a measured pre-existing baseline failure, is not waived, and means no all-repository green claim. Candidate artifacts are being rebuilt at `/home/gavin/Operon/.release/build88-round9-root-aware-ui-candidate/`; post-build hashes, archive checks, smoke outcomes and evidence are authoritative only after independent verification in `/home/gavin/Operon/.release/build88-round9-root-aware-ui-candidate-evidence/`. Everything below is retained as historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS (build87 Round9 module/UI hotfix candidate; invalid for delivery after build88 root-aware UI remediation) - 2026-12-17T06:47:27+0800 (Asia/Shanghai) - ROUND-9 MODULE/UI HOTFIX CANDIDATE build87 ONLY; NOT FINAL RELEASE ACCEPTANCE; V2 ACCEPTANCE AT THAT TIME 0/58.**
> The lead reopened build86 after a confirmed product defect during fresh build86 V2-16: the built-in capsule `ui/1` manifest action passed `args.capsule_id` while `capsule.verify` requires `id`, and the modules page lacked required metadata labels/pending state. The lead reports that `pools-ui-frontend` and lead fixes now make the manifest use `id`, expose the required module metadata and honest pending state, and show real in-page results/error codes. Lead explicitly declared READY at 2026-12-17T06:42:46+08:00 after reporting independent canonical/staged checks and 17 focused tests passed. Packaging has frozen the stated canonical source identities before this documentation update. Build86 artifacts/evidence are invalid for delivery and retained as historical only; its reported 12/58 accepted clips are historical, must be retaken on the final frozen build, and were not reviewed or accepted by packaging. All older recordings remain withdrawn; fresh final-build V2 acceptance is 0/58 and original ALL-1079 deployment acceptance remains unmet. See `docs/audit/1.0.0/BUILD87-ROUND9-MODULE-UI-HOTFIX-CANDIDATE-2026-12-17.md`.
> Packaging-run gates on this tree: canonical focused **302 passed, 2 skipped, exit 0** (`/mnt/d/tmp/build87-focused-gate.log`); three explicit module/UI/bilingual files **17 passed, exit 0** (`/mnt/d/tmp/build87-module-ui-tests.log`); six retained+module files **39 passed, exit 0** (`/mnt/d/tmp/build87-retained-and-module-tests.log`); Windows Node v24.20.0 `node --check` exit 0 (`/mnt/d/tmp/build87-node-check.log`). A broader legacy file `tests/test_v3_studio_integration.py` has **2 failed, 1 passed** on the current tree and the same two failures reproduce when run against isolated build86 packaged code: this is not an all-repository green claim. Candidate artifacts are being rebuilt at `/home/gavin/Operon/.release/build87-round9-module-ui-hotfix-candidate/`; post-build hashes, archive checks, smoke outcomes and evidence are authoritative only after verification in the corresponding evidence directory. Everything below is retained as historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS (build86 release-hold notice issued 2026-12-17T06:28:43+08:00; superseded by the build87 Round-9 module/UI hotfix candidate) - build86 is not eligible for delivery; the hold directive applied only before the lead sent explicit READY for build87 at 2026-12-17T06:42:46+08:00.**
> The lead reopened release work after a confirmed build86 product defect during fresh V2-16: the built-in `ui/1` capsule manifest action sends `args.capsule_id`, while `capsule.verify` requires `id`, producing `invalid_argument unknown capsule_id`; the modules page also lacks required module metadata labels and pending state. The lead reports that `pools-ui-frontend` is fixing the manifest, UI and regression tests. At the time of that hold, packaging had not yet verified those fixes, run tests on the repaired tree, or built a successor. **That earlier directive was superseded by the lead explicitly sending READY for build87 at 2026-12-17T06:42:46+08:00.**
> Build86 artifacts and its sealed evidence are retained unchanged as a historical candidate record, not final-release proof. The lead reports **12 of 58** fresh build86 clips had been accepted at the time of this hold; that acceptance applies to build86 only, is not final acceptance for the repaired build, and upon source changes those clips become historical and must be retaken on the final frozen build. Packaging has not reviewed or accepted any clip. Fresh final-build acceptance is not established, all older recordings remain withdrawn, and original ALL-1079 deployment acceptance remains unmet. Everything below is retained as historical/superseded status; see `docs/audit/1.0.0/BUILD86-RELEASE-HOLD-2026-12-17.md`.

> **HISTORICAL SUPERSEDED STATUS (build86 pre-hold candidate, before the confirmed ui/1 manifest and modules-page P0 defects) - 2026-12-17T04:27:11+0800 (Asia/Shanghai) - ROUND-9 LOGIN-PATH P0 HOTFIX CANDIDATE build86 ONLY; NOT FINAL RELEASE ACCEPTANCE; CURRENT V2 ACCEPTANCE 0/58.**
> Build85 Round9 is invalid for delivery and superseded: during the first real owner login it could remain on a blank app with no route because `enterApp` awaited `loadRootTargets()` alongside the essentials. Lead reports a saved unreachable remote `lima80` made `root.targets` take 15.674 s and held `task_execute_lock`. Lead patched only `src/web/v0/studio/app.js` (`a1d3d4f91fee9a761e026a3d164ef2c7e156f4c2da5fe6decb989151d94d1209`, 416,711 B) and `tests/test_web_v0_studio_logout.py` (`dcda5e0f524c0bf3f346c12791ad1c1a03ae7b19aac8c87f1fb84cc6022c4ba1`, 2,439 B); `src/web/v0/app.py` remains `1477cef56043d965a525644138fb9fe9559e9d025d65a17734678448804b821d` and `tests/test_web_tasks.py` remains `fd5a29ed6fc7fd39fd4219596d5b6653eab30801fd0f615092f6fd54a75df41c`. Packaging source inspection confirms `enterApp` now awaits only `Promise.all([refreshStatus(), refreshCatalog(), refreshReceipts()])` and then calls `route()`; pages needing root targets retain on-demand `loadRootTargets()`. The updated timeout-dependent guard passes. Lead reports the signed-in overview now populates within normal wait and pointer navigation works; packaging did not independently run browser automation or measure that live timing.
> Packaging ran the canonical focused gate on this frozen tree after the login fix: **302 passed, 2 skipped, exit 0** (batches 104, 104, 94; log `/mnt/d/tmp/build86-focused-gate.log`). It also ran four relevant files explicitly (`tests/test_web_tasks.py`, `tests/test_web_v0_studio_logout.py`, `tests/test_studio_bilingual.py`, `tests/test_web_v0_visible_build.py`): **26 passed, exit 0** (log `/mnt/d/tmp/build86-hotfix-regression-tests.log`). `tests/test_web_v0_studio_logout.py` alone: **3 passed, exit 0** (`/mnt/d/tmp/build86-logout-only.log`). Windows Node **v24.20.0** `node --check` on the changed `app.js`: exit 0 (`/mnt/d/tmp/build86-node-check.log`, `/mnt/d/tmp/build86-node-check.rc`). This is not a whole-repository green claim: 23 pre-existing legacy collection errors from missing optional dependencies remain unwaived. Candidate artifacts are being rebuilt at `/home/gavin/Operon/.release/build86-round9-login-hotfix-candidate/`; authoritative post-build hashes, archive checks and smoke outcomes belong only in `/home/gavin/Operon/.release/build86-round9-login-hotfix-candidate-evidence/` README/manifests/SHA256SUMS after verification. **All old recordings remain withdrawn; current V2 acceptance is 0/58, and original ALL-1079 deployment acceptance is still NOT met.** Everything below is retained as historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS (build85 Round9 login-P0-invalid, before build86 login hotfix) - 2026-12-17T04:04:39+0800 (Asia/Shanghai) - ROUND-9 P0 HOTFIX CANDIDATE build85 ONLY; NOT FINAL RELEASE ACCEPTANCE; CURRENT V2 ACCEPTANCE 0/58.**
> Build84 Round10 is invalid for delivery and superseded: it predates two P0 hotfixes. Lead reports that stored terminal `remote_unreachable` receipts were still considered pending and `/api/receipts` awaited a 15 s-scale SSH poll before first paint, and that the task-audit route plus Studio state were corrected. The frozen source measured by packaging contains `src/web/v0/app.py` `1477cef56043d965a525644138fb9fe9559e9d025d65a17734678448804b821d` (62,305 B) and `tests/test_web_tasks.py` `fd5a29ed6fc7fd39fd4219596d5b6653eab30801fd0f615092f6fd54a75df41c`. Source inspection confirms non-pending terminal `remote_unreachable` snapshots return false, receipt-list reconciliation uses one in-process deduplicated background poll per task instead of awaiting SSH, and the restored `const OPERATOR_PAGE_SIZE = 40;` is present. Lead reports an in-process 50-receipt limit dropping from 30 s to 0.229 s; packaging did not independently time that live scenario and makes no live UI/video claim.
> Build85 also includes `src/web/v0/studio/app.js` `73985de33774e579ee0a9612670f7f5161a4c1f3836ddcf170865918b38dc1d3` (262,893 B) and the updated `tests/test_web_v0_studio_logout.py` `6b461021444e4ee7e6db9f48b93290c0c7d7e4c0c1a05b7ee2c3af79489bae89`. Packaging ran the canonical focused gate on this frozen tree after the hotfixes: **302 passed, 2 skipped, exit 0** (batches 104, 104, 94; log `/mnt/d/tmp/build85-focused-gate.log`). It also ran the hotfix-relevant files explicitly (`tests/test_web_tasks.py`, `tests/test_web_v0_studio_logout.py`, `tests/test_studio_bilingual.py`, `tests/test_web_v0_visible_build.py`): **25 passed, exit 0** (log `/mnt/d/tmp/build85-hotfix-regression-tests.log`). This is not a whole-repository green claim: 23 pre-existing legacy collection errors from missing optional dependencies remain unwaived. Candidate artifacts are being rebuilt at `/home/gavin/Operon/.release/build85-round9-hotfix-candidate/`; authoritative post-build hashes, archive checks and smoke results belong only in `/home/gavin/Operon/.release/build85-round9-hotfix-candidate-evidence/` README/manifests/SHA256SUMS after verification. **All old recordings remain withdrawn; current V2 acceptance is 0/58, and original ALL-1079 deployment acceptance is still NOT met.** Everything below is retained as historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS (build84 Round10, before build85 hotfix) - 2026-12-17T02:47:33+0800 (Asia/Shanghai) - ROUND-10 CANDIDATE build84 ONLY; NOT FINAL RELEASE ACCEPTANCE; CURRENT V2 ACCEPTANCE 0/58.**
> The aborted Round-9 build83 candidate contained a defective `src/web/v0/studio/app.js` (`daa2ee2a...`): a zh to en runtime switch left static navigation Chinese, so English did not actually work and that candidate is discarded. The lead restored the canonical Round-8 bundle plus only the visible-build hunk and reports a real live Recorder pass: zh default to en gave English Overview/Root/Commands navigation and no non-palette CJK on the canvas; zh restored Chinese navigation; en again gave English navigation. The canonical hash measured by packaging is `src/web/v0/studio/app.js` `0e3508efc951272252ddc5117ce81f8cd588ee9de59f87eb4cae091e1c4890e7` (416,492 B), `style.css` `683b85e0bc4efce873f88e346c0f94a63d480e704d780d0061546202824084a4`, `index.html` `0fbd10f78089b23086b6319aff4a390bc9f64dd9a48d2c853792f4029e7c4edc`. Round-10 includes the bilingual regression `tests/test_studio_bilingual.py` (`f486eda90b537b9ec6a3e31e9a046ae99d285e4ca8bf32149fdaa599afa02ca5`) with `tests/studio_bilingual_runtime.mjs` (`4bd26b55287a91f18c56db528c387d9990da2449286c9df9c027ffd645c33d49`) and visible-build `tests/test_web_v0_visible_build.py` (`d73fe5ea8dd8d51f7be6bf472baed41ff7102d28178c786b62383322a314d26e`).
> Packaging ran the canonical focused gate on this frozen tree: **302 passed, 2 skipped, exit 0** (batches 104, 104, 94; log `/mnt/d/tmp/build84-focused-gate.log`). It also ran the bilingual and visible-build test files explicitly: **5 passed**. Packaging did not perform the live browser bilingual check, review recordings, or claim whole-repository green: 23 pre-existing legacy collection errors from missing optional dependencies are unwaived. Candidate artifacts are `/home/gavin/Operon/.release/build84-round10-candidate/`; authoritative post-build hashes and checks belong only in `/home/gavin/Operon/.release/build84-round10-candidate-evidence/` README/manifests/SHA256SUMS. **All old recordings remain withdrawn; current Round-10 V2 acceptance is 0/58, and original ALL-1079 deployment acceptance is still NOT met.** Everything below is retained as historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS (pre-build84) — 2026-12-17T02:33:45+0800 (Asia/Shanghai) — ROUND-9 CANDIDATE build83 ONLY; NOT FINAL RELEASE ACCEPTANCE; CURRENT V2 ACCEPTANCE 0/58.**
> Round-9 found that the build82 Studio topbar rendered only `Operon 1.0.0` and did not make the running build integer visible. The lead reports patching only `src/web/v0/studio/app.js` so `refreshStatus` renders `.brand strong .muted` from the real `/api/status` (`1.0.0 · 构建 82` / `build 82`), adding `tests/test_web_v0_visible_build.py`, passing its node check and an isolated 16-page smoke, and restarting the live port-18220 process with `OPERON_BUILD=82`. Packaging did not edit UI/product source, restart the server, rerun browser UI checks or accept a video. The new source hash measured by packaging is `src/web/v0/studio/app.js` `daa2ee2a7c826b678aa81d8dc36da8d92bef97800e3908bf252ccc997f98d082` (377,584 B); `tests/test_web_v0_visible_build.py` is `d73fe5ea8dd8d51f7be6bf472baed41ff7102d28178c786b62383322a314d26e` (1,247 B). `style.css` remains `683b85e0bc4efce873f88e346c0f94a63d480e704d780d0061546202824084a4`; `index.html` remains `0fbd10f78089b23086b6319aff4a390bc9f64dd9a48d2c853792f4029e7c4edc`; `operon/assets/fetch.py` remains `4900e451f53a4081130c17bcb2da537a63fbb011a56e95af30cc9eed4848779a`; `tests/test_assets_fetch_chunks.py` remains `12c06b273dfcf205a30ae16804a7651a56e294f7ea951fa608d9a512cbbe30de`.
> Packaging ran the canonical focused gate on this frozen tree: **302 passed, 2 skipped, exit 0** (batches 104 + 104 + 94, run 02:32–02:34 +08; log `/mnt/d/tmp/build83-focused-gate.log`). It also ran the new regression explicitly: `python3 -m pytest -q tests/test_web_v0_visible_build.py` -> **1 passed**. This is not a whole-repository green claim: the 23 pre-existing legacy collection errors from missing optional dependencies remain unfixed and unwaived. build83 is the next monotonic candidate because the immutable build82 archives predate this visible-build UI change; build82 artifacts/evidence and all older acceptance are historical only.
> Candidate artifacts are `/home/gavin/Operon/.release/build83-round9-candidate/`; post-build verification results and artifact SHA-256 values are only authoritative in `/home/gavin/Operon/.release/build83-round9-candidate-evidence/README.md`, `DELIVERY-MANIFEST.json`, `EVIDENCE-MANIFEST.json` and `SHA256SUMS`. This source-tree status is a candidate packaging statement, not final release acceptance. **All old recordings remain withdrawn for Round-9: current V2 acceptance is 0/58 on build83; original ALL-1079 deployment acceptance is still NOT met.** Round-8 remediation gates R8-01–R8-05 and R8-G0–G7 and the new visible-build requirement remain in force. See `docs/audit/1.0.0/BUILD83-ROUND9-CANDIDATE-2026-12-17.md`. Everything below is retained as historical, superseded status.

> **HISTORICAL SUPERSEDED STATUS (pre-build83) — 2026-12-17T02:11:29+0800 (Asia/Shanghai) — ROUND-8 CANDIDATE build82 ONLY; NOT FINAL RELEASE ACCEPTANCE; CURRENT V2 ACCEPTANCE 0/58.**
> The lead reopened Round-8 after a real Canvas-collapse defect and reported the UI source re-frozen at these SHA-256 values: `src/web/v0/studio/app.js` `d0f7045013b6923fc086cacef887a9ea09727d3b07967d53ae5647cb0459f579` (6,860 lines / 416,190 B); `style.css` `683b85e0bc4efce873f88e346c0f94a63d480e704d780d0061546202824084a4` (1,491 / 89,503 B); `index.html` `0fbd10f78089b23086b6319aff4a390bc9f64dd9a48d2c853792f4029e7c4edc` (unchanged). The backend files remain `operon/assets/fetch.py` `4900e451f53a4081130c17bcb2da537a63fbb011a56e95af30cc9eed4848779a` and `tests/test_assets_fetch_chunks.py` `12c06b273dfcf205a30ae16804a7651a56e294f7ea951fa608d9a512cbbe30de`.
> Lead-reported final UI retest on live port 18220 at 1920x1080 (not a packaging-run claim and not video acceptance): Canvas remained visible at 100→115% zoom, EN overview after 5 s had no CJK, structured root refresh and audit owner actor passed, command localization/search passed, and EN→ZH→EN roundtrip restored layout heights.
> Packaging independently ran the canonical focused gate on this frozen tree at 02:08–02:09 +08: **302 passed, 2 skipped, exit 0** (batch 1: 104 passed; batch 2: 104 passed; batch 3: 94 passed, 2 skipped). This is not a whole-repository green claim: the previously observed 23 legacy collection errors from missing optional dependencies are not fixed or waived by this candidate. Lead/task-audit still own final regression and video acceptance; packaging did not record or accept any clip and makes no UI-E2E pass claim of its own.
> All previous build80/build81 acceptance and all old videos are historical/withdrawn for Round-8. **Current fresh-build acceptance is 0/58; no new Round-8 clips are accepted here.** R8-01–R8-05 and R8-G0–G7 remain in force; original ALL-1079 deployment acceptance is still NOT met. Candidate artifacts are `/home/gavin/Operon/.release/build82-round8-candidate/`; post-build verification and artifact hashes will be in `/home/gavin/Operon/.release/build82-round8-candidate-evidence/`. This is a candidate packaging and evidence index, not final video/release acceptance. See `docs/audit/1.0.0/BUILD82-ROUND8-CANDIDATE-2026-12-17.md` and the retained Round-8 register.

> **HISTORICAL SUPERSEDED STATUS (build81, before Round-8) — 2026-12-17T01:16:53+08:00 (Asia/Shanghai) — BUILD81 RELEASE ARTIFACT BASIS; FRESH VIDEO ACCEPTANCE 0/58; NOT FINAL VIDEO ACCEPTANCE.** The lead gave explicit RELEASE GO for build81 at 2026-12-17T01:15:42+08 after the UI final tests, a test-only correction of one stale pre-isolation assertion, and a full canonical focused gate pass. A fresh frozen-source build81 artifact set is authorized at `/home/gavin/Operon/.release/build81-all58-final/`, with evidence in `/home/gavin/Operon/.release/build81-all58-evidence-final/`. **All historical recordings and previous build80 acceptance are superseded by the latest directive: every video must be recorded fresh on the new frozen build; final accepted for build81 = 0/58.** No historical recording is current acceptance evidence. Build80 artifacts/evidence are retained unchanged only as history. Original all-1079 deployment requirement remains NOT completed. Lead-verified canonical focused gate: 301 passed, 2 skipped (batch1 104 + batch2 103 + batch3 94; batch3 skips 2). A naive whole-repository pytest collection is not a valid gate: 23 pre-existing legacy missing-dependency collection errors remain (~sklearn/rdkit/torch/create_server); no all-repository green claim is made. Details: [BUILD81-ALL58-FINAL-PACKAGING-2026-12-17.md](BUILD81-ALL58-FINAL-PACKAGING-2026-12-17.md). Everything below is retained as historical, superseded status.

**FINAL RELEASE STATUS — build 80 pools-v2 accepted candidate 3 — 2026-12-16T22:16:37+08:00 (Asia/Shanghai).** The lead froze and video-gate accepted candidate 3 product code and authorized promotion to `/home/gavin/Operon/.release/build80-poolsv2-final/`. Packaging rebuilt from the lead-frozen candidate 3 product source; the actual stable full-source snapshot of this final rebuild is recorded in the final evidence manifest. The rebuilt artifacts are in that final directory. **Final artifact hashes, build/verification results and evidence entrypoints are in `/home/gavin/Operon/.release/build80-evidence-poolsv2-final/README.md` and its delivery manifest.** Lead accepted exactly three new final V2 recordings — V2-25 asset-plan pool, V2-55 receipt-type tabs, V2-56 receipts pagination — so **3 of the 58-video V2 plan are complete; the other 55 remain pending**. All other new recordings, if any, are not accepted. Lead-reported tests remain focused **79 passed, 1 skipped** and broad **292 passed, 1 skipped, 7 pre-existing unrelated assets CLI failures**; packaging did not rerun pytest/E2E, install Setup or launch Linux tar. No fresh candidate-3 remote E2E is claimed. **Original storyboard slot 09 remains NOT completed.** Details and limitations: `docs/audit/1.0.0/POOLS-V2-FINAL-RELEASE-2026-12-16.md` and `ACCEPTANCE-TRACE-1.0.0.md`. The retained candidate-stage statements below are historical and were superseded by the lead acceptance and this fresh rebuild.

> **HISTORICAL SUPERSEDED STATUS (not current) — this was the latest provisional packaging status for pools-v2 candidate 3 at 2026-12-16T21:58:35+08:00 (Asia/Shanghai): PROVISIONAL candidate pending the lead's video gate and acceptance; not a final release.** A fresh artifact set is in `/home/gavin/Operon/.release/build80-poolsv2-candidate3/` (the eight listed candidate artifacts plus SHA256SUMS). Packaging: exit 0, stable source snapshot `a3e1ec494e67ade333fcb673ced2fd13ccb3460a975d3d358e99f36a55bab95a`, independent verifier **58 passed, 0 failed**, `SHA256SUMS` SHA-256 `7636cad432d8c1d34d9ba5bca25fabd5129fc3423ad97e48a51afaef366fbcd3`. This candidate supersedes candidate 2, which is stale because it predates the logout/account-editor clearing and stable task-audit identity fixes. Lead-reported tests for this candidate: **focused 79 passed, 1 skipped**; **broad 292 passed, 1 skipped, 7 pre-existing unrelated assets CLI failures**. Packaging did not rerun pytest, install the Setup executable, or launch the Linux tar. There is **no new candidate-3 remote E2E or recording acceptance claim** here: the earlier new-build remote build+run evidence belongs to candidate 2's source and the video gate is still in progress. **Original storyboard slot 09 remains NOT completed.** Earlier status sections below are historical.

## Historical candidate 3 provisional packaging record (2026-12-16T21:58:35+08:00) — superseded by the lead video-gate acceptance and fresh final rebuild

- **Artifact set:** `/home/gavin/Operon/.release/build80-poolsv2-candidate3/`; built 2026-12-16 21:50:26–21:54:41 +08 with exit 0 from stable snapshot `a3e1ec494e67ade333fcb673ced2fd13ccb3460a975d3d358e99f36a55bab95a` (HEAD `584ac57cbbbba0ad087bb201f1a0d56c57324ea2`). Independent packaging verification: **58 passed, 0 failed** at 21:55:52 +08. Checksum/archive/version/payload checks only. Full artifact table, contained-file checks and commands: `docs/audit/1.0.0/POOLS-V2-CANDIDATE3-RELEASE-2026-12-16.md`; evidence index: `docs/audit/1.0.0/ACCEPTANCE-TRACE-1.0.0.md`.
- **Supersedes candidate 2; packaged delta:** exactly eight packaged files changed, none added or removed — `operon/assets/install.py`, `operon/assets/plan.py`, `operon/assets/resolver.py`, `operon/root_cli.py`, `operon/run_service.py`, `release.json`, `src/web/v0/app.py`, `src/web/v0/studio/app.js`. Source worktree also contains the new `tests/test_web_v0_studio_logout.py` regression and changed resolver/plan ownership tests; tests are not in the root ZIP.
- **Lead-reported fixes after candidate 2:** (1) logout/login now clears the previous account's Studio asset editor and account-derived fields in `src/web/v0/studio/app.js`; the lead reports a live no-reload probe passed. The packaged `app.js` SHA-256 is `a6a711079be94d823b80b389427bde8d6748c3a9648d860d767c8e9b230c6d85`. (2) task-audit now preserves stable `plan_id`, `author` and `created_at` for resolver `asp1` edits with a separately validated `content_sha256`. The lead reports the focused and broad suites above. These are attributed reports; packaging did not inspect the live probe or rerun tests.
- **Evidence boundary:** candidate 2 had lead-reported real new-build remote build+run on release80/lima80 and 58/58 packaging checks; those facts remain attached to candidate 2's old snapshot and do not prove this changed candidate 3. No candidate-3 remote run is claimed here. At that provisional stage, in-progress recordings were not accepted evidence; the later lead acceptance of V2-25, V2-55 and V2-56 is recorded in the FINAL banner above. Thirteen earlier lead-accepted delivery files remain earlier-code evidence only; original slot 09 remains **NOT completed** (small file-browser/link → remote-deploy flow only; all-1079 plan was not deployed).
- **Preserved records:** `.release/build80`, `build80-freeze2`, `build80-freeze3`, `build80-evidence-final`, `build80-poolsv2-candidate`, both candidate-2 directories, and old docs backups were not edited/overwritten. Candidate-3 evidence package is `/home/gavin/Operon/.release/build80-evidence-poolsv2-candidate3/`.

### Historical Freeze 3 record (18:07 +08) — superseded by the pools-v2 candidate above

**Freeze 3 status:** packaging verified 58/58. The original storyboard slot 09 requirement is NOT completed. The recorded real success is only the small file-browser/link → remote-deploy flow; the all-1079 plan (~452 GB sources, missing cached resources, no usable resume, task result null) was not deployed. Thirteen delivery files remain lead-accepted as media evidence (14 media files, 214,936,675 bytes); captions remain partial (slot 01 only).

- **Correction source and scope.** After the Freeze-2 rebuild, the lead's round-2 audit found that video 09 is only the small real file-browser/link → remote-deploy flow. The all-1079 plan (~452 GB of sources, missing cached resources, no usable resume, task result null) was NOT deployed, and the original slot 09 requirement is NOT completed. This corrects prior narrative wording only: video 09's actual file, stored validator (`valid:true`, 16/16 checks), timeline and structural metrics are unchanged. The earlier statement that the plan/huge download was a successful deployment was wrong.
- **Evidence coverage.** Thirteen delivery files remain lead-accepted as media evidence: 14 media files, 214,936,675 bytes, canonical order `01 → 02 → 03 → 04 → 05 → 06 → 07 → 08 → 09 → 12A → 10 → 11 → 12B`. Acceptance of these delivery files does not establish completion of all original storyboard requirements; in particular, the original slot 09 requirement is NOT completed. Captions remain partial: only slot 01 has an SRT (43 cues), last scanned 2026-12-16T17:31:21+08:00; no VTT and no other captions were found.
- **Why rebuilt.** The lead authorized a fresh final freeze at 2026-12-16T17:49:57+08:00 after backend/UI source changed following the prior artifact set (including `src/web/v0/studio/app.js` at `696ac550…` with verified capsule-detail and remote-uninstall controls, `root_cli.py` at `8a82e830…`, `builtin.json` at `86319970…`, and the command catalog at 97 commands), then gave the go-ahead at 2026-12-16T17:52:54+08:00 with source unchanged. This task did not alter product source or frontend files and did not restart the server.
- **Freeze-3 build and verification.** `cd /home/gavin/Operon && bash scripts/build80_release.sh .release/build80-freeze3 /mnt/d/tmp/build80-freeze3-logs` ran 2026-12-16T17:53:06+08:00 → 2026-12-16T17:57:16+08:00 +08, exit 0. Before/after source snapshots are byte-identical: 4,239,209 B, SHA-256 `b449290bfcd2681c4c9bd5583daaba285c9765f7e1ce05843fbf4df0808bf46f`. Independent verification `verification/verify80_freeze3_report.json` completed 2026-12-16 17:58:13 +08:00 with 58 checks passed, 0 failed: checksum entries, archive CRC/listing, version/build markers, nested payloads, setup metadata/payload and stable source snapshot. All seven payload entries in `SHA256SUMS` (699 B, SHA-256 `881386bb930a36ad76479b1657200e3ef60401cf65299bc5a926800daaa8c1c8`) match. `studio-80.json` (542 B) and `SHA256SUMS` are auxiliary entries listed below.
- **Artifacts (absolute directory `/home/gavin/Operon/.release/build80-freeze3/`).**

| Artifact (under `/home/gavin/Operon/.release/build80-freeze3/`) | Bytes | SHA-256 |
|---|---:|---|
| `operon-1.0.0-80.zip` | 1,889,992 | `02267fb8d87cdef0daa255797b9e74f31b14695b846fb8054f96ad1a6dc38531` |
| `studio-1.0.0-80.zip` | 108,761 | `e2723a7d2b476fb69ab5bcb993f7ddf1f9fe33f589faa4e417c0069292948938` |
| `studio-80.json` | 542 | `54c4ca51d02ebbe93c55c57aabd9c549e7756df5189520ca38c382e0b974a20d` |
| `operon-1.0.0-80-windows-x86_64.zip` | 1,859,218 | `e374a05f6af9c1b02b68a920025b86a2e905a7fef3ae845b16e533edb74a14d7` |
| `operon-1.0.0-80-linux-x86_64.tar.gz` | 153,256,949 | `d809e633b48d218f2e9b0a210ea2f5332b688cd89d23f0023d7f7d93588bedd2` |
| `operon-1.0.0-80-windows-x64-setup.exe` | 116,043,776 | `882189c45fd6477674119d7b3c42c1062e0c14f1c824ce98b01564db1f2b92d6` |
| `packages/operon_library-operon-seed-1.0.0-py3-none-any.whl` | 13,650,404 | `f79228973a4276598a1f5aa52008d8c1302fbccdd5580b39883c2aa8e862fee0` |
| `packages/python-1.0.0.opslot` | 7,558 | `9fdfa63fcdbe485b1c4edd48f8fec8332957fa1a67c20988802f7abfb2f0971f` |
| `SHA256SUMS` | 699 | `881386bb930a36ad76479b1657200e3ef60401cf65299bc5a926800daaa8c1c8` |

- **Verification limits.** Packaging verification is checksum/archive/metadata/payload verification and was not a fresh installer launch, Linux tar launch, video replay, validator rerun or new functional E2E run. Lead separately reported post-restart real Studio UI remote uninstall checks passed (slot `ui-wh-slot1.0.0` removed, receipt `rcp1_2f8377a7c7534f76b5b3e4c11bfd68a5`; library `ui-wh-lib1.0.0` removed, receipt `rcp1_8cd7ae66f0f14e9ab09d884fdc3ababd`, `deleted=true`/`verified_absent=true`); packaging records the report and did not rerun that UI check. Screenshot references were reported at `D:\tmp\b80probe\ui-uninstall-*.png`. Round-2 task-audit is reported finished. The original 09 requirement remains explicitly not satisfied.
- **History.** `.release/build80-freeze2`, `.release/build80-freeze2-attempt1-source-drift`, `.release/build80` and the earlier accepted video files remain untouched as historical or invalidated outputs. At Freeze 3 time the verified artifact directory was `.release/build80-freeze3`; it is now historical and superseded by the pools-v2 candidate above. Prior Freeze-2 sections below are superseded wherever they call all requirements accepted/final without the slot-09 qualification. This packaging pass did not modify accepted video files or their raw event manifests.


## Historical first-freeze record (14:51 +08) — superseded by the final rebuild

> **Historical only.** The tables below describe the first 14:51 freeze. After the post-final hotfix those bytes were stale; they were left untouched. They are not the verified final release.

This is the historical packaging record for the first freeze of build 80. Packaging was performed from
the frozen WSL working tree in `/home/gavin/Operon`; the packaging work did not
change product source or frontend files. The directory `.release/build80/` is retained only as historical first-freeze evidence. The verified release is `.release/build80-freeze2/`. The earlier
`.release/candidates/build80-candidate-20261216-1339/` remains a clearly
non-final checkpoint and its hashes are not release hashes.

### Final artifacts

All names below are relative to `/home/gavin/Operon/.release/build80/`.
`SHA256SUMS` lists the seven payload files; `sha256sum -c SHA256SUMS` returned
`OK` for all seven. `studio-80.json` is the Studio content manifest and is not
itself listed in `SHA256SUMS`.

| file | bytes | SHA-256 |
|---|---:|---|
| `operon-1.0.0-80.zip` | 1,886,552 | `c62dc0cb3324d1da7c0d2b61ce195df9034adc1c8e3943e6c420a610eae1d459` |
| `studio-1.0.0-80.zip` | 106,260 | `00ab05aeb6a3ac569433b5023249ed6d75b55cbd8e201cc512bf6c60d8584676` |
| `operon-1.0.0-80-windows-x86_64.zip` | 1,855,801 | `4dd98fe3a8a32298faadaf1299fa7f8a4c31bfcf3a2fb45b84fac254befc2ae7` |
| `operon-1.0.0-80-linux-x86_64.tar.gz` | 153,247,512 | `6da909c7ee5522fe4818d3f99fb043dde712e2d26cc9ee1ab519aeb1b9d391b5` |
| `operon-1.0.0-80-windows-x64-setup.exe` | 116,038,144 | `5032138c54bd4cac2e2f0526b07303124fc8b3c566ea578dbd64be2539c8aaec` |
| `packages/operon_library-operon-seed-1.0.0-py3-none-any.whl` | 13,650,404 | `f79228973a4276598a1f5aa52008d8c1302fbccdd5580b39883c2aa8e862fee0` |
| `packages/python-1.0.0.opslot` | 7,558 | `9fdfa63fcdbe485b1c4edd48f8fec8332957fa1a67c20988802f7abfb2f0971f` |
| `SHA256SUMS` (manifest; not self-listed) | 699 | `d6458c78ba219482f0afb8e45b578322baa6674a3bbea1f252aa016483386b9b` |
| `studio-80.json` (Studio manifest; not in `SHA256SUMS`) | 542 | `85ae7d16bc3b2db43ca7493bd91a5e36b4c8ad00c089df5a7d06f48f2ee9753b` |

### What is in the final set

- **Root application** — `operon-1.0.0-80.zip` reports version `1.0.0` and
  build `80` in `release.json` and generated `operon/__build__.py` /
  `operon/_version.txt`. It has 466 ZIP entries and passes the ZIP CRC test
  (`testzip()` returned `None`). Of its 465 manifest files, 463 match the
  frozen worktree byte-for-byte and two (`operon/__build__.py`,
  `operon/_version.txt`) are generated at package time; the verifier found no
  differing files. The zip's top-level groups are `operon`, `operon_sdk`,
  `scripts`, `src`, and `release.json`.
- **Studio** — `studio-1.0.0-80.zip` has three entries (`app.js`,
  `index.html`, `style.css`) and a clean ZIP CRC test. Its manifest
  `studio-80.json` reports product `studio`, schema `studio-release/1`,
  version `1.0.0`, build `80`, entry `index.html`, fixed
  `built_at=1970-01-01T00:00:00Z`. The manifest and zip member hashes match:
  `app.js` `d5c971d222be97fd1366ed93d4c7b4bb727764edafa9b94641d493c96d793bea`,
  `index.html` `bfd1a267fb53e50886dbc792f5e237fd8eb355faca4020d47ea062b61f295735`,
  `style.css` `863e0eab6bdd2af6fbecfa473608352f21bfa8223636fc5a06e3bd97b52e36ac`.
  Relative to the 13:39 checkpoint, the frozen source adds the final security
  and Studio UI work in `operon/builtin.json`, `operon/capsules/build.py`,
  `operon/root_cli.py`, `operon/root_inventory.py`, `operon/root_remote.py`,
  `src/web/v0/app.py`, `src/web/v0/receipts.py`, and the three Studio shell
  files listed above.
- **Platform packages** — the Windows wrapper zip has four entries: the root
  zip, `install.cmd`, `install.py`, `README-WINDOWS.txt`; its nested root zip
  equals the standalone root-zip hash. The Linux `tar.gz` has 10,237 members
  under an `operon-80` tree, includes `install.sh` / `uninstall.sh` and the
  two user docs, and embeds root and Studio zips equal to their standalone
  files.
- **Windows setup** — `operon-1.0.0-80-windows-x64-setup.exe` is a PE image
  built by `scripts/build_windows_setup.py` → `scripts/windows_setup/Setup.cs`
  (the legacy csc builder used for build80), with Windows Python 3.12 via WSL
  interop. Its embedded `payload.zip` is 115,970,435 bytes, SHA-256
  `26817fe5bd509f14eaac8cda772ac0faa6df9dfb8c808efb66b90d1cbb9e4541`,
  CRC-clean with 6,229 entries. It carries root and Studio zips equal to the
  standalone hashes above, and its `python-runtime` tree (6,223 members) and
  `desktop\Operon Studio.exe` equal the build inputs
  (`python.exe` `4d6f5f81a4bca11191c4c7c6b43632694d0a4ce74e068619d8fdc161d469859a`;
  `Operon Studio.exe` `95dbeeca3b2e90372ab8b4d4f81a531f19e09478092ae1fb3f58d5d0877c94f6`).
  It also contains `Operon-uninstall.exe` (57,856 bytes) and the two user
  docs. UTF-16 strings in the exe include the administrator-account setup
  panel (`管理员账号（安装已完成，请设置登录密码）`, `创建管理员并完成`);
  the corresponding source `scripts/windows_setup/Setup.cs` has SHA-256
  `f6fdd711449b40a7e843ffc9ce10ab6194170b67647b71ba7bff483e6ac0a4f4`.
  Packaging verified the archive contents only; it did not install the exe.
- **Independent seed products** — the seed library wheel
  (`operon-seed`, version `1.0.0`) and reference Python slot (`python`,
  version `1.0.0`, protocol `1`, stdio entry `python -m slot_main`) are
  unchanged from build79's copies and were rebuilt from `library/seed` and
  `slots/python` during the final build with matching hashes. The slot is a
  separate product and remains only under `packages/` in the canonical layout.

### Frozen source and reproducible build

- The lead gave the explicit code freeze at **2026-12-16 14:51:11 +08**. The
  build ran **14:51:54 → 14:56:17 +08** from
  `/home/gavin/Operon` at `HEAD 584ac57cbbbba0ad087bb201f1a0d56c57324ea2`
  with 188 `git status` entries (the frozen source was a working tree, not a
  clean commit). `SOURCE_DATE_EPOCH=0` was used. Packaging did not restart the
  server or change product source/frontend files.
- The source snapshot recorded immediately before the build
  (`snapshot_before_at=2026-12-16T14:51:54+08:00`) and immediately after it
  (`snapshot_after_at=2026-12-16T14:55:51+08:00`) are byte-identical:
  4,237,308 bytes, SHA-256
  `b6009c52b72dbeee2051958abe5af6c9c6ccec5c8a6862c5114f4ff5af25f167`.
  The build log ends with `SOURCE_SNAPSHOT_STABLE` followed by that hash.
  The snapshot records `git status --porcelain=v1 -uall`, the binary diff
  hashes, SHA-256 of every tracked and untracked non-ignored file, and SHA-256
  of the ignored build inputs under `build/python-runtime`,
  `build/python-runtime-linux`, and `build/desktop`.
- Command actually used from the WSL checkout:

  ```bash
  cd /home/gavin/Operon
  bash scripts/build80_release.sh .release/build80 /mnt/d/tmp/build80-final-logs
  ( cd .release/build80 && sha256sum -c SHA256SUMS )
  ```

  `scripts/build80_release.sh` (5,481 bytes, SHA-256
  `93563c53758acdf870c392e4034e82b7128a34fb7da9b9655d06c32685ef64eb`;
  untracked packaging script) takes a new/empty output directory inside the
  checkout and an optional log directory. It invokes `package_release.py`
  (`--build 80`, then `--check`), `package_studio.py`, `build_platform_packages.py`
  with `build/python-runtime-linux` and `docs/user`, builds the seed wheel and
  Python slot via their package modules, runs Windows Python
  `scripts/build_windows_setup.py` through WSL interop with relative paths,
  removes duplicate top-level package copies, writes and checks
  `SHA256SUMS`, and compares before/after snapshots. The builder packages the
  existing prebuilt runtimes, desktop executable, and Studio `dist`; it does
  not rebuild them. Build logs, checksum output, and all three snapshot files
  are preserved in `.release/build80-evidence-final/logs/` and their source
  `/mnt/d/tmp/build80-final-logs/`.
- The frozen source is the working tree documented by the snapshot, not the
  `HEAD` commit alone. Packaging later rewrote this file and the audit files;
  those documentation paths are not inside the root zip or `SHA256SUMS`, and
  the archived before/after snapshot remains the record of the artifact
  source. A fresh run of the snapshot gate over the current checkout after
  documentation edits is therefore not expected to report stable. Reproducing
  the byte-exact set requires the frozen tree (the snapshot is its integrity
  record) and the same prebuilt ignored inputs. No post-release rerun was
  performed.

### Verification performed

- Packaging's independent verifier
  (`.release/build80-evidence-final/verification/verify80_final.py`)
  completed at **2026-12-16 14:58:12 +08** with **58 checks passed, 0 failed**;
  its full machine-readable report and stdout are preserved beside it. It
  confirmed the seven checksum entries, archive CRC tests, manifest/version
  build80 markers, worktree-to-root-zip equality (463 files plus two generated
  files), Studio manifest member hashes, nested root/Studio zip equality in
  the Windows wrapper, Linux tar, and setup payload, setup payload CRC and
  metadata, embedded Python runtime/executables equal to build inputs, and
  the legacy Setup.cs account-panel labels. `sha256sum -c` was run separately
  again after the build (7/7 `OK`).
- `sha256sum -c SHA256SUMS` also returned OK for all seven entries of the
  preserved non-final candidate checkpoint (its `SHA256SUMS` SHA-256 remains
  `ea92227a…e1d74`) and for all seven retained build79 entries on
  `D:\OperonTrials\build-79` (`SHA256SUMS` SHA-256
  `52d9ea2623bcad634207d433762447098222e25be0c5f6f65b2f643cd7db62ef`).
  Neither earlier set was modified by the final build.
- **Scope limit:** packaging verified archives, manifests, embedded inputs,
  and the build's source snapshot. It did **not** install the final setup
  exe, launch the Linux archive, or independently rerun a fresh-install trial,
  video validator, or browser acceptance suite. Validators cited below are
  stored reports from the evidence owners. A claim of full end-to-end
  acceptance for every storyboard flow is not made here.

### Evidence snapshot at 15:01 +08 (not a complete storyboard claim)

- In-repo evidence `docs/audit/1.0.0/e2e-evidence/build80/chain10/` is a
  focused public-API/Studio chain verification: graph `g80_chain10` rev 1
  (10 nodes, 9 edges, graph SHA-256 `5cfcd57e…1067a9c`), library
  `build80-pipeline` 1.0.0 with wheel SHA-256 `03341aaa…4c25923`, build task
  `task1_f81a5443352e4522` exit 0 / receipt `rcp1_fe20b055…` / capsule
  `cap1_3e8141c7…`, and run task `task1_ba19c0234cc94e2f` / receipt
  `rcp1_36ad4f3e…` / run `run1_c3e2ae05…`. Its ten run values were 1, 3, 6,
  10, 15, 21, 28, 36, 45, 55. This is evidence, not the full acceptance matrix
  or a video delivery.
- Stored validator reports present in the evidence package's `records/`
  cover actual 4K media (3840×2160, 30 fps): `02-accounts-roles-isolation-4k.mp4`
  (6,872,707 B, SHA-256 `71f4304c786cf78fc7697dd229d2709860a895b4172e407d458e01d6e0dcad05`,
  2,802 frames / 93.400 s; 13 checks true), `04-remote-root-4k.mp4`
  (4,407,883 B, `83457e40189600eceaab9952ac88d27f7bb74b326085f84c08c3bae585877782`,
  1,190 frames / 39.667 s; 13/13), `07-catalogs-4k.mp4` (6,594,707 B,
  `02d642cbca7adef8f7b9bfec736a36ba5ab79ee52c9cb2f2472e03f64a0d2b1f`,
  1,208 frames / 40.267 s; 10/10), `10-build-4k.mp4` (9,219,913 B,
  `9bbb6cac667a93f194f8d63bc001011752182bbaa6985ec744c03cbbf0b2afbd`,
  1,484 frames / 49.467 s; 13/13), `10-run-4k.mp4` (18,651,532 B,
  `905d712f2ea091e0f128c69b3fe538d7f611b0fb176e414954a821924f37720a`,
  1,993 frames / 66.433 s; 18/18), evidence-only `proof-build80-4k.mp4`
  (5,300,402 B, `b8a499df…0fd3a5b`, 664 frames / 22.133 s; 10/10), and
  evidence-only `chain80-10steps-4k.mp4` (7,238,790 B,
  `0174cab54791b5a785aab1552810b50492e0e6fed6d8ee48402765918aa74269`,
  749 frames / 24.967 s; 10/10). `video05-mcp-real-client-4k.mp4`
  (5,893,742 B, `570e59a09e14698ad8cd00cf0eea5e2cdceab46232c42ff790f4ba093eb71d55`,
  17.522 s) has a custom real-MCP validator recording Idle → Connected,
  4/4 steps, `operon 1.0.0`, protocol `2025-11-25`, 54 tools and a successful
  `account__list` call. `partial-overview-root-4k.mp4` (2,176,616 B,
  `7e6e3b18cd906d6042df8aa34b789216b4415a834a495442a0d759f3e319611a`,
  475 frames / 15.833 s; 12/12) is explicitly a partial overview.
- At the 15:01 evidence snapshot, `D:\operon-edit\video-03-06` also contained
  in-progress recordings without a validator report: `03-linux-root-4k.mp4`
  (growing; 13,242,600 B at 15:00:20) and `06-remote-root-4k.mp4`
  (20,549,727 B at 14:44:59). `D:\operon-edit\video01-record\final-build80`
  was actively capturing a fresh install of the final setup (several
  screenshots in its `evidence/` directory), not yet a completed final
  video/validator. No SRT/VTT caption file was found under `D:\operon-edit`
  at this snapshot, and no final video manifest/list has been accepted.
  These are open evidence gaps, not passed items; the detailed per-file
  inventory and limits are in
  `docs/audit/1.0.0/e2e-evidence/build80/README.md` and
  `docs/audit/1.0.0/E2E-TRIALS.md`.


### Interim video acceptance update at 2026-12-16 15:59 +08 (not a complete storyboard claim)

The lead's accepted-final list at 15:31:55 +08 includes 01, 02, 03, 04, 05, 06 and
10. At 15:55:28 +08 the lead asked packaging to verify the 08 final candidate and
accept it if valid; packaging verified the actual file against its stored validator
(`valid: true`, 14/14 checks) and manifest timeline and accepted 08. Packaging
rehashed these nine accepted raw media files against their stored validator or
validation reports at this cut; it did not rerun video validators or judge semantic
contents. Full paths, evidence-copy paths and hashes are in
`.release/build80-evidence-final/DELIVERY-MANIFEST.json` (interim proposed
canonical delivery manifest). The fixed handover order is `01 -> 02 -> 03 -> 04 ->
05 -> 06 -> 07 -> 08 -> 09 -> 12A -> 10 -> 11 -> 12B`.

- **01 final fresh install:** `video01-record/01-clean-install-chinese-nav-4k.mp4`,
  63,427,045 B, SHA-256 `55bba8c7285e30957eadd2cd9a912dddaade7c4655bd51b9221683ac40898a15`,
  6,510 frames / 217.000 s, validator `valid: true`. Its manifest reports 43 Chinese
  caption cues burned in. The sidecar
  `01-clean-install-chinese-nav-4k.srt` (5,162 B, SHA-256 `e7412a75796f5e6ce7616fb4b3eee53549f7b513240ee90bf57c745abd81d9f9`) was
  parsed: 43 ordered cues from 0.0 s to 217.0 s. This is the only `.srt`/`.vtt`
  found under `D:\operon-edit` at this cut.
- **03 + 06 final takes:** the stored `video-03-06/VALIDATION.md` reports
  03 = 13,242,600 B, SHA-256 `592ae3e123da3d52c4e98226e07dd8ce224bdf843c283cb85a701311eef7b72d`,
  2,544 frames / 84.800 s; 06 = 20,549,727 B, SHA-256
  `7a913e3d5aeccf637bd48b1a6e6ea534d8b49d4e264d5c86ad6d32d260d3c292`, 4,815 frames / 160.500 s, both
  H.264 High 3840x2160 yuv420p 30 fps with `nb_read_frames == nb_frames`; both
  hashes were independently rehashed and match the copied `03.sha256` / `06.sha256`.
- **05 accepted final:** `record80/05-mcp-service-single-take-4k.mp4`, 11,461,179 B,
  SHA-256 `b40f6077d69aed6838964a9159d6d65e992e2808d4e32fe9211e260b7813ce28`, 1,179 frames /
  39.300 s, `valid: true`, 20/20 checks. It supersedes the earlier
  `mcp-video05-demo` clip in this note's 15:01 snapshot, which is evidence only.
- **08 accepted final:** `record80/08-asset-plan-scope-4k.mp4`, 12,432,517 B,
  SHA-256 `58d4141327bf5512f1e0859816bfe11e78eb00f6b33458b033fc5fe6b3b07b93`, 1,311 frames / 43.700 s,
  stored validator `valid: true`, 14/14 checks, manifest timeline 1,311 frames /
  43.7 s (28 recorded input actions). Accepted on the lead's 15:55:28 +08 request
  after packaging matched the actual bytes/hash to the stored report.
- **02 + 04** remain the accepted valid records (`valid: true`, 13/13 checks each).
  **10** build + run remain accepted (`valid: true`; 13/13 and 18/18 checks).
- **Pending / not accepted at this cut:** 07 (existing pre-freeze take pending
  retake), 09, 12A, 11, 12B. No caption file was found for any other clip.
  These gaps are not failures or passes and are not included in the accepted totals.
- The 15:01 snapshot's "still growing / in progress" 03/06 statements and open
  caption/final-01 statements were accurate at that cut and are now historical.
  The accepted file and evidence details are in
  `.release/build80-evidence-final/README.md` §8 and
  `docs/audit/1.0.0/E2E-TRIALS.md`'s interim video acceptance update.
- **Source-freeze audit at 15:56 +08:** HEAD
  `584ac57cbbbba0ad087bb201f1a0d56c57324ea2` unchanged since the final build
  snapshot; index diff empty; no non-doc tracked/untracked path or ignored build
  input changed. Only docs/evidence paths changed; final artifacts were not rebuilt.
  See `DELIVERY-MANIFEST.json` → `source_freeze_audit`.

### Post-video acceptance update at 2026-12-16 16:31 +08 (interim; not complete)

The lead's 16:23:43 +08 notice reports **09 FINAL VALIDATED** and asked packaging to ingest it
into the accepted evidence manifest. Packaging rehashed the actual raw file and read the stored
validator/report; it did not rerun the validator, play the video or independently judge
semantic content.

- **09 accepted final:** `record80/09-asset-plan-editor-4k.mp4`, 20,643,733 B, SHA-256
  `2cff7e701464f08214b25132043d0ccb7685c56fcee2997a29c1be4dd988e391`, 2,366 frames / 78.867 s, 30 fps. The stored `09-validation.json` reports
  `valid: true`, 16/16 checks true. Stored OpenCV/ffmpeg fields report 3840x2160, H.264 High,
  yuv420p(tv, bt709, progressive), 30 fps, 2,366 decoded frames, no near-black frames and
  full-decode exit 0. The stored manifest reports 679 captured frames (607 distinct), 39 input
  actions (18 move, 17 click, 1 typeText, 3 scroll) and 18 validator samples.
- **Content description — lead round-2 audit correction (authoritative):** the recorded success is only the small real file-browser/link → remote-deploy flow. The all-1079 plan (~452 GB of sources; missing cached resources; no usable resume; task result null) was NOT deployed. Earlier wording above describing that plan/download as a successful deployment was wrong. The original slot 09 requirement is NOT completed. The video bytes and stored validator structural metrics above are unchanged.
- **Updated accepted totals:** `01, 02, 03, 04, 05, 06, 08, 09, 10` — 10 files,
  **180,908,836 B**, superseding the nine-file interim totals above. Lead-reported pending:
  `07` (retake), `12A`, `11`, `12B`. Existing caption inventory remains only `01`; no new
  captions accompanied this notice.
- **Source-freeze audit at 2026-12-16 16:26 +08:** HEAD
  `584ac57cbbbba0ad087bb201f1a0d56c57324ea2` unchanged since final build; only docs/evidence
  paths differ from the freeze snapshot; no non-doc path or ignored build input changed. Final
  artifacts were not rebuilt. See `DELIVERY-MANIFEST.json` → `source_freeze_audit`.

The supporting evidence copies and manifest details are in
`.release/build80-evidence-final/README.md` §9 and
`docs/audit/1.0.0/E2E-TRIALS.md`'s latest interim update.

### Post-video acceptance update at 2026-12-16 16:52 +08 (interim; not complete)

The lead's 16:41:47 +08 notice reports **11 ACCEPTED FINAL** and asks packaging to ingest it into the accepted
evidence manifest. Packaging rehashed the actual raw file and read the stored validator/report; it did not
rerun the validator, play the video or independently judge semantic content.

- **11 accepted final:** `record80\11-capsule-portable-run-4k.mp4`, 12,591,554 B, SHA-256
  `8cc8664287943da94fc61501d2ec9211e738d6e2dda40dd4f3ba4ca481e4ba9e`, 1,540 frames / 51.333 s, 30 fps. The stored `11-validation.json` reports `valid: true`,
  14/14 checks true. Stored OpenCV/ffmpeg fields report 3840x2160, H.264 High, yuv420p(tv, bt709,
  progressive), 30 fps, 1,540 decoded frames, no near-black frames and full-decode exit 0. The stored
  manifest reports 392 captured frames (338 distinct), 374 unique source frames, 1,166 held output frames
  (max hold run 106, median 1), 19 input actions (8 move, 7 click, 4 scroll) and 10 validator samples.
- **Lead's content description:** shows a 10-step verified detailed capsule, local run task
  `task1_0cf06f15e5124a17` (15/15) and remote lima80 run `task1_381d7acba58840cf` (16/16, receipt
  `rcp1_db4a…`). That description is attributed to the lead's notice; packaging checked the file bytes
  and stored validator/manifest fields only.
- **Evidence copies added:** `.release/build80-evidence-final/records/11-validation.json`,
  `11-manifest.json` and `11-timeline.csv`, copied byte-for-byte from the raw `record80` files.
- **Updated accepted totals:** `01, 02, 03, 04, 05, 06, 08, 09, 10, 11` — 11 files, **193,500,390 B**.
  Lead-reported pending: `07` (retake), `12A`, `12B`. Existing caption inventory remains only `01`;
  no new captions accompanied this notice.
- **Source-freeze audit at 2026-12-16T16:51:39+08:00 +08:** HEAD `584ac57cbbbba0ad087bb201f1a0d56c57324ea2` is unchanged since the final build;
  index diff empty; the same four post-final hotfix source paths are the only non-doc differences from
  the final-build snapshot; all 16,188 ignored build-input entries are unchanged. All seven existing
  artifact checksums still match, but the packages were not rebuilt and remain **stale** relative to
  this tree. Do not rebuild until the lead explicitly freezes again after slots `07`, `12A` and `12B`
  are accepted. See `DELIVERY-MANIFEST.json` → `source_freeze_audit`.

The supporting evidence copies and manifest details are in
`.release/build80-evidence-final/README.md` §11 and
`docs/audit/1.0.0/E2E-TRIALS.md`'s latest interim update.

### Post-video acceptance update at 2026-12-16 17:00 +08 (interim; not complete)

The lead's 16:56:37 +08 notice reports **12B ACCEPTED FINAL** and asks packaging to ingest it into the accepted
evidence manifest. Packaging rehashed the actual raw file and read the stored validator/report; it did not
rerun the validator, play the video or independently judge semantic content.

- **12B accepted final:** `record80\12b-capsule-receipts-4k.mp4`, 6,219,443 B, SHA-256
  `42d090de87ac77b35cef5020ec8ca7c54e22536c94fdd994c1dadc798446153e`, 920 frames / 30.667 s, 30 fps. The stored `12b-validation.json` reports `valid: true`,
  14/14 checks true. Stored OpenCV/ffmpeg fields report 3840x2160, H.264 High, yuv420p(tv, bt709,
  progressive), 30 fps, 920 decoded frames, mean luma 203.0–247.28, 61 frames with visible change,
  no near-black frames and full-decode exit 0. The stored manifest reports 221 captured frames
  (185 distinct), 213 unique source frames, 707 held output frames (max hold run 87, median 1),
  9 input actions (4 move, 5 click) and 17 validator samples.
- **Lead's content description:** local and remote receipt consoles plus real persisted result JSON.
  That description is attributed to the lead's notice; packaging checked the file bytes and stored
  validator/manifest fields only.
- **Evidence copies added:** `.release/build80-evidence-final/records/12b-validation.json`,
  `12b-manifest.json` and `12b-timeline.csv`, copied byte-for-byte from the raw `record80` files.
- **Updated accepted totals:** `01, 02, 03, 04, 05, 06, 08, 09, 10, 11, 12B` — 12 files, **199,719,833 B**.
  Lead-reported pending: `07` (retake), `12A`. Existing caption inventory remains only `01`;
  no new captions accompanied this notice.
- **Source-freeze audit at 2026-12-16T16:57:41+08:00 +08:** HEAD `584ac57cbbbba0ad087bb201f1a0d56c57324ea2` is unchanged since the final build;
  index diff empty; the same four post-final hotfix source paths are the only non-doc differences from
  the final-build snapshot; all 16,188 ignored build-input entries are unchanged. All seven existing
  artifact checksums still match, but the packages were not rebuilt and remain **stale** relative to
  this tree. Do not rebuild until the lead explicitly freezes again after slots `07` and `12A`
  are both accepted. See `DELIVERY-MANIFEST.json` → `source_freeze_audit`.

The supporting evidence copies and manifest details are in
`.release/build80-evidence-final/README.md` §12 and
`docs/audit/1.0.0/E2E-TRIALS.md`'s latest interim update.

### Post-video acceptance update at 2026-12-16 17:12 +08 (interim; not complete)

The lead's 17:07:42 +08 notice reports **12A ACCEPTED FINAL** and asks packaging to ingest it into the accepted
evidence manifest. Packaging rehashed the actual raw file and read the stored validator/report; it did not
rerun the validator, play the video or independently judge semantic content.

- **12A accepted final:** `record80\12a-asset-receipts-4k.mp4`, 7,967,960 B, SHA-256
  `6b1126959f6ef90ce4a4a79ea89af44339e053a4a74e343855891b9cdca33e1b`, 1127 frames / 37.567 s, 30 fps. The stored `12a-validation.json` reports `valid: true`,
  16/16 checks true. Stored OpenCV/ffmpeg fields report 3840x2160, H.264 High, yuv420p(tv, bt709,
  progressive), 30 fps, 1127 decoded frames, mean luma 201.94–247.5, 54 frames with visible change,
  no near-black frames and full-decode exit 0. The stored manifest reports 262 captured frames
  (223 distinct), 239 unique source frames, 888 held output frames (max hold run 128, median 1),
  12 input actions (6 move, 5 click, 1 scroll) and 12 validator samples.
- **Lead's content description:** local and remote receipt consoles plus real persisted result JSON.
  That description is attributed to the lead's notice; packaging checked the file bytes and stored
  validator/manifest fields only.
- **Evidence copies added:** `.release/build80-evidence-final/records/12a-validation.json`,
  `12a-manifest.json` and `12a-timeline.csv`, copied byte-for-byte from the raw `record80` files.
- **Updated accepted totals:** `01, 02, 03, 04, 05, 06, 08, 09, 10, 11, 12A, 12B` — 13 files, **207,687,793 B**.
  Lead-reported pending: `07` (retake) only. Existing caption inventory remains only `01`;
  no new captions accompanied this notice.
- **Source-freeze audit at 2026-12-16T17:08:19+08:00 +08:** HEAD `584ac57cbbbba0ad087bb201f1a0d56c57324ea2` is unchanged since the final build;
  index diff empty; the same four post-final hotfix source paths are the only non-doc differences from
  the final-build snapshot; all 16,188 ignored build-input entries are unchanged. All seven existing
  artifact checksums still match, but the packages were not rebuilt and remain **stale** relative to
  this tree. Do not rebuild until the lead explicitly freezes again after slot `07` is accepted.
  See `DELIVERY-MANIFEST.json` → `source_freeze_audit`.

The supporting evidence copies and manifest details are in
`.release/build80-evidence-final/README.md` §13 and
`docs/audit/1.0.0/E2E-TRIALS.md`'s latest interim update.

## Build 79 — completed release notes, retained

## What ships in build 79

- **Studio 1.0.0 control-centre rework.** The Accounts page is visible to an
  owner immediately after login; regular accounts lose the Accounts, Slots,
  Libraries and Root pages and get the same refusal from direct URLs and
  APIs.  Permission is evaluated per target root: a signed-in remote-root
  administrator can act on that root, while a regular local account cannot
  manage asset plans.
- **Per-root Slots and Libraries.** Both pages follow a target-root selector
  and validate the selected root's administrator password; bundled packages
  are installed into the selected root.  Slots table headers match the
  rendered capability/uninstall columns.
- **Assets workflow.** Three sections replace the old one-size plan form:
  extract from this root's libraries (local only), extract from this root's
  capsules (local only), and view, edit and run saved plans for a selected
  target root.  The file browser follows that root.  The standalone Plans
  page is removed.  Asset-plan saves recompute the final 64-hex plan id.
- **Capsules, ownership and receipts.** Capsules keep local preview, pack and
  run, and can pack/run on a remote root.  Graphs and capsules record their
  creator (regular accounts see only their own; administrators see all).
  Receipts are filterable by account and a task queue records submitted,
  running, succeeded and failed states, the target root, timestamps and
  errors; remote tasks leave a local receipt and report progress from the
  remote root.
- **MCP service and profile.** MCP service can use an existing token with one
  click, and tokens may be issued with permanent (`never`) expiry.  “我的” is
  the single home for profile, password, theme, language, sign-out and MCP
  tokens.
- **Reliability.** `accounts.verify` retries transient Windows sharing errors
  when reading/replacing `sessions.json` and throttles last-seen writes.  This
  fixes `AccountsError: cannot read sessions.json: [Errno 13] Permission
  denied` seen during the final Studio browser pass.
- **Verified (build 79).** Focused pytest: 161 passed, 1 warning in 33.91 s;
  browser smoke UI79_SMOKE_OK and UI79_ASSETS_FLOW_OK; clean Linux remote root
  at `/public/home/lihj/Operon79` built a capsule and ran it across roots;
  fresh elevated Windows setup to `D:\Operon79final` exited 0 and reports
  build 79.  Full change list, limitations and hashes:
  `docs/audit/1.0.0/e2e-evidence/build79-studio-rework/README.md`.
- **Known limit.** The seed library's legacy 6.0 operators import `src.core`,
  which the python reference slot does not provide; the cross-root run proof
  uses a small plain-Python demo library.
- **Final 4K desktop tour.** A continuous physical-Windows-desktop recording
  (mss, 3840×2160, 3 fps, 514 frames, 171.33 s, 40,467,543 bytes, sha256
  `5db20b4cc007c96942606d517ac8139df905ee08b1d30359eadd8f8f5e2ab401`) starts
  at a clean desktop and shows the build-79 setup wizard, fresh install to
  `D:\OperonTour79`, owner password creation, Studio login, Accounts, the
  bundled seed wheel and python slot install, 1079 operators, Assets, capsule
  build from `srv79-power` on both local and `srv79` roots, the receipt task
  queue, and a successful remote `srv79` capsule run.  Captions were burned
  in post-production; the manifest and SRT are in
  `docs/audit/1.0.0/e2e-evidence/build79-studio-rework/` and
  `D:\OperonTrials\tutorials-build79\`.  The earlier headless-Edge clip was
  not a desktop recording and is superseded.
- **Artifacts:** `D:\OperonTrials\build-79\` with SHA256SUMS (7 entries).
  Setup sha256 `ab88878d1eb68634804001d25c502501f439353b0b01fec02b09fec1842c72a5`;
  root zip `a118929333cba5481dd4c38c161a0f537a1f144aa182d5d665d60193aef283e9`;
  studio zip `00fe30879bc2d3e1678316b9255d11b6d4267cb86707d03c2835799520e6ba88`;
  windows zip `38429ed8eeb4d57193e6430244db7580a4bfa22d5ae41cc345a3ed4f35e54e02`;
  linux tar `fb9c033fe6fe2759e970c3fa72c41108731daba32260b5df2cd290da3339534b`.

## What ships in build 78

- **Explicit `--root` now wins over installed defaults.** `scripts/host_entry.py`
  only injects the installation's `OPERON_ROOT` / `OPERON_DATA` /
  `OPERON_SECRETS` when argv has no `--root` / `--root=...`. Previously a
  launcher from another root (for example the old build-66 launcher picked up
  by `bash -lc 'operon ...'`) redirected account access to its own data store,
  so a login aimed at the configured root returned `invalid_credentials` and
  incremented the old root's failure counter. The new root's account was not
  affected.
- **SSH remote control runs the configured root's own launcher.**
  `operon/root_remote.py::_ssh_remote_command` now executes
  `<remote_root>/bin/operon --root <remote_root> __remote-exec` when a profile
  has a `remote_root`; the bare `operon` fallback remains for profiles without
  one.
- **Studio remote page shows the connection tree.** Root connections and each
  signed-in account are rendered as branches/leaves, with active badge and
  per-account Use / Login buttons; Connect, Login and Remove stay on the root.
- **Verified (build 78).** `tests/test_host_entry.py` (new),
  `tests/test_root_remote.py` and `tests/test_web_v0.py`: 46 passed. Windows
  Setup build 78 ran elevated and silent: exit 0, installed root reports
  build 78, docs updated, only `.cmd` launchers, owner account present.
  Details: `docs/audit/1.0.0/e2e-evidence/build78-remote-root/`.
- **Artifacts:** `D:\OperonTrials\build-78\` with SHA256SUMS (7 entries).
  Setup sha256 `5ebc7f287a76f411701b9104d283768da54bafca7cca6d8698d245d36810468d`;
  root zip `65dbe37bb8cabdd1a36d20ab12661f326e3f58b1f93d3e144ab2ebfda8cfbcf4`;
  studio zip `8d770628aab4046423c38382074615ba04dd21efeaf3472e16da6523d7d25804`;
  windows zip `8dc3530002870f63f3de5d22f0c9426fcc62aded8b74c8e7667f5328f4a15238`;
  linux tar `32fd14e6a5f491f17fce4719c1ac527b629520a8fcb50846cb51551c25baeaac`.

## What ships in build 77

- **Linux runtime now requires glibc 2.17, not 2.38.** The Ubuntu-built
  CPython runtime was replaced with Python 3.12.16 from
  python-build-standalone (x86_64-unknown-linux-gnu), with manylinux2014
  wheels in `python/lib/python3.12/site-packages`. An audit of the 144 ELF
  files that reference GLIBC symbols shows `GLIBC_2.17` is the highest
  requirement. Verified on CentOS Linux 7.5 (glibc 2.17): terminal install,
  bundled imports, `bin/operon version` -> build 77, owner creation and
  uninstall with the owner password all succeeded. Build 76's Linux tar
  failed on that host with `GLIBC_2.38 not found`.
- **Clean tar timestamps.** `scripts/build_platform_packages.py` writes tar
  member mtimes 315532800 (1980-01-01 UTC) instead of 0, eliminating GNU
  tar's "implausibly old time stamp 1970-01-01" warnings. The install-server
  test asserts this.
- **Verified (build 77).** Focused tests 24 passed. On srv `master`
  (CentOS 7.5.1804) the extracted `/tmp/operon-77` installed to
  `/public/home/lihj/.operon-build77-test`; `uninstall.sh` removed the
  program and kept `data/`. Windows Setup build 77 ran elevated and silent:
  exit 0, `bin/operon.cmd version` reports build 77, no `.sh` files, docs
  updated. Details: `docs/audit/1.0.0/e2e-evidence/build77-centos7-runtime/`.
- **Artifacts:** `D:\OperonTrials\build-77\` with SHA256SUMS (7 entries).
  Setup sha256 `14bf299d5ff4a15e9484d93f68cabe282d9143de007245a59c0d2d5285a1e8e6`;
  root zip `bd2c514f841799e2ce2d6bca9ec10e2bc1b575ae42f723bac5b699bdb0f269de`;
  studio zip `77d8b05413c420eede0f10613639714fecac0f7e1f66ec31a3f292cc65cef8a6`;
  windows zip `eba98f261bf1222a2439ff589824e2c06155f6126e2f90f297bd38141bc4a43a`;
  linux tar `e11a806da83fb88a5e14b4b8143fcebe9e03f38068cdea03eea23801f1ded29e`.

## What ships in build 76

- **Platform-native launchers only.** Windows installs write `.cmd` launchers
  and drop stale POSIX launchers (`bin/operon`, `bin/operon-host`,
  `uninstall.sh`). Linux installs write only `bin/operon`, `bin/operon-host`
  and `uninstall.sh`, and drop `.cmd` launchers. `bin/operon.cmd` and
  `bin/operon-host.cmd` prefer the bundled `..\python\python.exe` (fallback
  `python`); POSIX launchers prefer `<root>/python/bin/python3` (fallback
  `python3`). `bin/install_server.py` is copied from the current release.
- **Linux tarball is self-contained.** `operon-<build>/` now carries the
  CPython 3.12 runtime (`python/`), Studio zip, `docs/user/` (five documents),
  the release zip, `install.sh`, and `uninstall.sh`. `install.sh` works with
  no system `python3` on `PATH`; a terminal install asks for the first
  administrator account. Studio and the installed root layout now match
  Windows: `bin/`, `data/`, `docs/`, `python/`, `releases/`, `studio/`,
  `studio.json`, `current.json`, `installation.json`.
- **Verified (build 76).** Focused tests 24 passed. The Linux tar installed
  without any system python3; bundled Python imported numpy 2.5.5 and pandas
  3.1.2; `bin/operon version` reports build 76; terminal install created the
  owner and uninstall succeeded with the right admin password. The Windows
  zip has 4 entries, no `.sh`; elevated silent Setup exit 0, installs
  `.cmd` launchers only, version 76, updated docs. Details:
  `docs/audit/1.0.0/e2e-evidence/build76-platform-parity/`.
- **Artifacts:** `D:\OperonTrials\build-76\` with SHA256SUMS (7 entries).
  Setup sha256 `18931f160d4a95369f80431ecb029863dbd8c592f0e3b5be23c436a5c5c1fe9d`;
  root zip `d806364f25017ea1be828f926f7ac3791eed5789576d8d855fadfb963e64fa87`;
  studio zip `77d8b05413c420eede0f10613639714fecac0f7e1f66ec31a3f292cc65cef8a6`;
  windows zip `8fd217c84bfd2af225255f189c632034d91a717b0049b3cc58c477def04a860d`;
  linux tar `cbf555ea4d1851e529c57fb10748d67b60d60483b77d5f18749703a233f2f10c`.

## What ships in build 75

- **Linux installation permissions follow who starts the install.** If
  `install_server.py` runs with real UID 0 (typically via `sudo`), the program
  tree (`releases/`, `bin/`, launchers, `current.json`) is root-owned and
  read-only (`0555` directories, `0444`/`0555` files). `data/` and `secrets/`
  remain owned by the invoking account (SUDO_UID/SUDO_GID, `0700`), so the
  installed host keeps working. When an ordinary user runs the installer,
  nothing is hardened: files stay owned by that user and can be managed
  directly. The scripts never invoke sudo themselves.
- **Re-hardening after owner setup.** The same conditional pass runs after
  install → `create-admin`, standalone `create-admin`, update and rollback, so
  administrator accounts created later do not leave root-owned state behind.
- **Clear refusal for non-root uninstall of an admin root.** Before asking for
  an Operon root-admin password, `uninstall.sh`/`install_server.py uninstall`
  check write access to the installed root when the program tree is protected
  and exit 2 with `administrator_required … rerun uninstall with sudo`.
- **Verified (build 75).** Fresh Linux tar as UID 1000, no sudo: install 0,
  `install.sh` has no sudo reference, root/releases owned by gavin and writable;
  wrong root-admin password exit 10 (releases kept), correct password exit 0.
  Fresh tar as root with SUDO_UID/SUDO_GID=1000: root/releases/bin `555
  root:root`, data/secrets `700 gavin:gavin`; UID 1000 cannot write root files
  or remove releases but can write/remove data; non-root uninstall exits 2 with
  the administrator_required message; root uninstall exits 0. Installer tests:
  21 passed. See
  `docs/audit/1.0.0/e2e-evidence/build75-conditional-posix-hardening/`.
- **Artifacts:** `D:\OperonTrials\build-75\` with SHA256SUMS (7 entries).
  Setup sha256 `66154c442ab4c79d552020c637944fd53422431cf85c6c360c3fa6e12310ea0d`;
  root zip `049203d6c2f269bb7a81ffce42dc83b50f7fd3b0eaa4a3c3a3a3ca0cfd48f6c2`;
  studio zip `77d8b05413c420eede0f10613639714fecac0f7e1f66ec31a3f292cc65cef8a6`;
  windows zip `525079f2d71c6360d85d7530e6a10b780ed6fa563857c85edbcebe933c3e2985`;
  linux tar `d45c8ac3cfd88dcfd779796127e892bc44ac9228c9f178479916ca7265bc2471`.



Operon 1.0.0 is the rewrite epoch that replaces the 4.x / 6.0.0 line. Every
product reports version `1.0.0` plus a monotonic build integer; protocols are
namespaced and start at 1 (`operator-sdk/1`, `slot-manifest/1`,
`slot-interpreter/1`, `capsule/1`, `asset-plan/1`, `envelope/1`, `receipt/1`,
`remote-handshake/1`, `mcp-token/1`, `ui/1`, `module/1`, ...).


## What ships in build 74

- **Linux install/uninstall is back to ordinary user permissions.** Following
  the user's clarification, the build-73 sudo self-elevation and root-owned
  read-only program tree were withdrawn. `install.sh` and
  `<ROOT>/uninstall.sh` no longer invoke sudo; a normal Linux account can
  install and uninstall a root it owns.
- **The root-administrator password gate remains.** `uninstall.sh` still asks
  for an Operon root `owner`/`admin` username and password; a wrong password
  aborts with exit 10 and leaves the root intact. OS administrator access is
  no longer part of the normal install or uninstall path.
- **Verified (build 74).** Fresh Linux tar install as UID 1000 gavin with no
  sudo: install exit 0, files owned by gavin (0755 directories, 0700 data);
  wrong root-admin password exit 10, correct password exit 0 and only
  `data/` remains. Installer tests: 21 passed.
  See `docs/audit/1.0.0/e2e-evidence/build74-posix-install-unprivileged/`.
- **Artifacts:** `D:\OperonTrials\build-74\` with SHA256SUMS (7 entries).


## What ships in build 73

- **Linux filesystem permissions now match the Windows boundary.** After
  installation via sudo, the program tree (`releases/`, `bin/`,
  `current.json`, launchers) is root-owned and read-only (directories `0555`,
  files `0444`/`0555`). `data/` and `secrets/` remain owned by the installing
  account (directories `0700`, files `0600`/`0700`), so the running Operon
  host and the UI/CLI/MCP surfaces keep working. Hardening runs after install,
  update, rollback and `create-admin`.
- **The Linux installers request sudo themselves.** Top-level `install.sh`
  re-executes under sudo when not root. Generated `<ROOT>/uninstall.sh` does
  the same and then still requires a root-administrator username/password
  before removal. A non-root user can no longer delete the root directly.
- **Verified (build 73).** Fresh build-73 Linux tar install to
  `/tmp/operon73final` (SUDO_UID/SUDO_GID=1000): program tree root-owned with
  no group/other write bits; data/secrets owned by UID 1000. As UID 1000,
  `rm -rf releases` and writing a root file fail with Permission denied, while
  writing/removing a data probe succeeds; owner CLI login works after the
  patched `create-admin`. Installer tests: 21 passed. See
  `docs/audit/1.0.0/e2e-evidence/build73-linux-permissions/`.
- **Artifacts:** `D:\OperonTrials\build-73\` with SHA256SUMS (7 entries).
  Setup sha256 `f3e56c870eed0108f2f02ffbdcc087ef4ad51694013b0e4b34c421ecb3c84ad4`;
  root zip `fdad1615c58ebb4a508d761d4b66523e37067881a57716bfe50e0fd7b953913e`;
  linux tar `395ed56b8eef466003b42db5f6eb3eee9d3b93c1c603f945cf61cc57b1861ff3`;
  windows zip `bf941116e1050cb45d354847c468274f6addd446305632bf553fef95612b384f`.


## What ships in build 72

- **Linux uninstall requires a root administrator login.** The Linux tarball
  gains a top-level `uninstall.sh`; install also writes an executable
  `<ROOT>/uninstall.sh`. Both verify an Operon `owner`/`admin` username and
  password before removing anything (`--username NAME --password-stdin` is the
  non-interactive form). Missing credentials exit 2; a wrong password exits
  10; agents and disabled/locked accounts are rejected. `install_server.py
  uninstall` enforces the same check, so calling the installer directly can no
  longer bypass it. On success the program tree, `bin/`, and both uninstaller
  copies are removed and `data/` is kept.
- **Windows uninstaller handoff.** `Operon-uninstall.exe` continues to require
  the root administrator login before confirmation and passes the verified
  password to the shared helper over stdin as well.
- **Verified (build 72).** Installer tests: 19 passed. Real Linux pty install
  of the tarball; uninstall without credentials exited 2 (root kept), wrong
  password exited 10 (root kept), correct root-admin login exited 0 and left
  only `data/`. Windows build 72 setup exited 0; silent uninstall with no
  credentials exited 8, wrong password exited 10, and the correct root-admin
  password exited 0; afterwards the uninstaller and releases were gone and
  `data/` remained. See
  `docs/audit/1.0.0/e2e-evidence/build72-uninstall-auth/`.
- **Artifacts:** `D:\OperonTrials\build-72\` with SHA256SUMS (7 entries).
  Setup sha256 `5669e9bfa07eb08a7162d30b95f38291b3af7869d0639c8ae150d7a62572892e`;
  root zip `957fdb773f84e23b4a1d19f4b4f0b4e8d9cc321a95c8317d4e7ff98ffd247de9`;
  linux tar `77b5352ff4f96ce7e2b123467a38146f786cb29589de9445e6e5847bc90888b2`.

## What ships in build 71

- **Operator-declared slots only.** Studio no longer shows a per-operator slot
  picker. Capsule build uses each operator's declared `runtime.slot` (the
  existing `--slot` fallback remains for operators without a declaration), and
  matching roots must provide the library and a slot that supports the
  declared protocol. Removed the obsolete slot-bindings input.
- **Remote management.** One remote profile can hold several peer accounts:
  the remote page lists the signed-in accounts, marks the active one, and can
  switch accounts. `remote login` asks for the peer username and password
  instead of silently reusing the profile's single account. Adding a remote no
  longer asks for an account, and the remote page no longer exposes asset
  deployment controls.
- **Capsules form cleanup.** Removed the optional environment-lock file field
  and the old slot-binding text.
- **Verified:** focused `tests/test_capsules_v0.py tests/test_web_v0.py
  tests/test_root_cli.py` — 61 passed; `node --check` on the Studio app OK.
  See `docs/audit/1.0.0/e2e-evidence/build71-slots-remote/`.
- **Artifacts:** `D:\OperonTrials\build-71\` with SHA256SUMS (7 entries).
  Setup sha256 `95afec1111314a2f94eb33dfc962ee921836e722f0359d26ef9992f4984e826d`.

## What ships in build 70

- **Linux installer: interactive administrator setup.** Running
  `install.sh <ROOT>` in a terminal now asks for the administrator id (default
  `admin`) and asks twice for a password (minimum 8 characters) before the
  install. It creates that `owner` account and consumes the one-time bootstrap
  token, like the Windows Setup wizard. Non-interactive installs (no TTY) keep
  the bootstrap-token flow. `install_server.py install` also accepts
  `--admin-user` with `--admin-password-stdin`, or `--interactive-admin` for a
  terminal prompt.
- **Verified:** build 70 Linux archive extracted and `install.sh
  /tmp/operon70-root` run through a real pty: prompts appeared, account
  `opsadmin` (owner) was created, token removed, CLI login succeeded. New
  `tests/test_installer.py` admin tests: 3 passed.
- **Artifacts:** `D:\OperonTrials\build-70\` with SHA256SUMS (7 entries).
  Setup sha256 `363c2cddf174aba99ef29ed306ef215dbd3f4860e471baab0a0dccfce2ee8e53`.

## What ships in build 69

- **Root-administrator gate before uninstall.** Besides requiring a Windows
  administrator token, `Operon-uninstall.exe` now asks for an Operon root
  administrator (`owner`/`admin`) account and verifies its password against the
  installed root before showing the uninstall confirmation. A wrong password
  shows a failure dialog and returns to the login dialog; an `agent` account is
  rejected as not a root administrator. Cancelling leaves the root untouched.
  After a successful uninstall the final dialog keeps `data/` and removes the
  program tree; the executable removes itself when the dialog is dismissed.
- **Silent uninstall:** `Operon-uninstall.exe --silent --username NAME
  --password-stdin` reads the password from stdin (exit 8 when credentials are
  missing, 10 for a wrong password, 13 for a non-owner/admin account). Only after
  successful root-admin verification does the uninstall proceed.
- **Verified on Windows (build 69):** GUI flow on `D:\OperonTrial69test`:
  wrong password -> `Operon 卸载 — 身份验证失败` / `用户名或密码错误。`;
  correct `admin` -> confirm dialog -> program files removed; after dismissing
  the success dialog only `data/` (with accounts) remained. Silent no-credential
  exit 8, wrong-password exit 10 and agent-role exit 13 all left the root
  unchanged. A medium-integrity Windows user still cannot delete or rewrite
  program files, and the non-admin uninstaller exits 5.
- **Artifacts:** `D:\OperonTrials\build-69\` with `SHA256SUMS` (7 entries
  including the external library and slot packages). Setup sha256
  `c4def6746112be800205fdac80016eed7ee481e46c14f99e0022873989d51bdd`.

## What ships in build 68

- **ACL correction for build 67:** build 67 made the install-root boundary too
  strict: `secrets/` was read-only to the normal installing-user token and
  `data/` denied directory deletion. UI, CLI, MCP and HTTP run under that normal
  token and must stay exempt for application state. Build 68 hardens only the
  installed program tree (administrator-owned, Users read/execute). Both
  `data/` and `secrets/` get `(OI)(CI)F` for the installing user and have no
  DELETE deny; the installer creates `secrets/` before hardening.
- **Verified on Windows as a medium-integrity user:** writing and deleting a
  probe in `data/` and `secrets/` succeed; writing the install root or
  `releases/` and deleting `releases/` are blocked; the non-admin uninstaller
  exits 5 and leaves the root intact. An administrator `--silent` uninstall
  exits 0 (the data directory is retained by design). Host login after install
  creates `secrets/session.key` successfully.
- **Artifacts:** `D:\OperonTrials\build-68\` with `SHA256SUMS`; the build-68
  setup sha256 is `ec59ff916262d2d5715750e7d2e89fbc76557882ad42456f87c11e94ab3d1cc4`.

## What ships in build 67

- **Studio root-targeted workflows:** Slots and Libraries pages can install a local
  package or send the install to a logged-in administrator root (local + remote
  root selector). `root.targets` reports local and remote libraries, slots,
  capsules, compute-node scores and login/admin state.
- **Capsules and runs:** Capsule build matches every root that has the graph's
  operators/libraries (or a directly specified root) and builds on all of them;
  the Capsules page has a flow legend and a Run form that picks the best root
  from the existing node-readiness score, or lets the user choose a root and
  compute node. `run.run`/`remote.run` support `--compute-node`; `asset_plan`
  is optional.
- **Simplified Assets page:** select an operator library, tick operators, generate
  the library asset plan, then choose the target root (local or admin remote)
  and deploy the plan there. Dry-run/mode/store/budget fields are gone from the
  page; remote deployment uses `remote.deploy-plan`, which runs on the target
  root and returns its installed/skipped result.
- **Security boundary:** `Operon-uninstall.exe` now requires a Windows
  administrator token and relaunches through UAC otherwise. The installer
  hardens the install root with ACLs so non-admin users cannot delete or rewrite
  program files; only runtime data (e.g. `data/`) stays user-writable as before.
  Verified by medium-integrity tests on Windows (access denied for delete, exit
  code 5 for silent uninstall) and an administrator uninstall that removed the
  root.
- **Command catalogue:** six new remote/root commands (93 total), including
  `root.targets`, `remote.inventory`, `remote.install`, `remote.build-capsule`,
  `remote.run`, `remote.deploy-plan`; catalog regenerated.
- **Tutorial:** a new real-desktop continuous 4K build-67 tutorial replaces the
  old slideshow-style build-66 videos. It covers fresh GUI install, admin
  creation, slots, libraries (local and srv), capsule build, auto node run,
  simplified asset plan/deploy and receipts. Files are under
  `D:\OperonTrials\tutorials-build67\`.

## What ships in build 61–66

Builds 61–66 are the Studio/trial delivery line on top of the 1.0.0 engine;
protocol numbers and the data schema did not change.

- **Studio pages:** operator parameters now expose `params_schema`; the canvas
  separates 111 readers from 1079 operators and lets each node select its own
  slot. Graph editing stays on Canvas while Capsules builds and runs capsules
  (the obsolete Graphs tab is gone). Page titles, vertical scrolling, the
  theme selector (auto/light/dark), Chinese/English switching, Profile (with
  password change) and non-owner visibility of Accounts were fixed.
- **Packages are external:** an installed root no longer embeds packages.
  The build directory carries `packages/python-1.0.0.opslot` (reference
  wide-capability Python slot) and
  `packages/operon_library-operon-seed-1.0.0-py3-none-any.whl`. Slots and
  Libraries pages install them from a path (with a Windows file picker) and
  the staged upload keeps the original filename for validation.
- **Accounts and secrets:** account create/reset no longer need tickets;
  `account password` works from Profile and accepts stdin; `<data>/secrets`
  is hidden on Windows; the uninstaller deletes everything except `data/`.
  Desktop shell: remembered window size, tray icon and full-quit menu,
  Operon icons, English `Operon-uninstall.exe`.
- **Assets:** the Assets page separates capsule extraction from the library
  operator picker (filter, select, merge, count), adds a **Fetched dir**
  field, and accepts a max-bytes cap so a local root installs only the 18
  small seed assets (≤5 GB each). `deploy-assets` now installs an entry as a
  complete file set rather than one URL; `--fetched-dir` links existing
  files, hashes are streamed, and readiness replay is filtered by the cap.
- **Remote operation:** the Remotes page supports Add (name, channel, SSH host,
  SSH user, account, remote root, exec), Connect, Login, Remove, and the new
  「部署资产」 button. Backend: `remote.deploy-assets` command (ticket purpose
  `library-installer.deploy-assets`, one-hour transport timeout) → remote
  `library.deploy_assets` after session verification. A fresh 1.0.0 root was
  installed on srv alongside the untouched old 6.0.0 root; local build 66
  connected and deployed 20/20 entries (18 tree-hash verified, 2 huge linked
  entries accepted with empty sha via `--allow-unverified`).
- **Delivery evidence:** `docs/audit/1.0.0/e2e-evidence/build66-delivery/`
  holds state snapshots, driver code, two 4K frames and `pytest.log` (134
  passed). 4K tutorials with Chinese subtitles are delivered in
  `D:\OperonTrials\tutorials-build66\`; see its `README.md` for hashes.

## What ships in build 56

- **`library-installer fetch-assets`**: download *every file* a library asset
  plan declares (library plans list files, not mirrors), with `.part` resume,
  a restartable state file (`<dest>/.fetch-state.json`), per-file digests,
  source rotation on failure and a disk guard. `--dry-run` reports the pending
  file count and bytes; `--concurrency` defaults to 8.
- **Seed plan carried through**: the shipped wheel now materialises the
  refreshed sources-only plan (`b22d53fb…`): 20 entries, 425 GiB of declared
  files; `deploy-assets` (mirror semantics) and `fetch-assets` (file
  semantics) are documented side by side in the model.
- **Verified on an installed build**: fresh root from the Windows package,
  library installed from the wheel, `fetch-assets --dry-run` → 14 files
  pending, then a sustained background fetch with progress in the state file
  and evidence under `docs/audit/1.0.0/e2e-evidence/asset-fetch/`.

## What ships in build 57

- **`library-installer fetch-assets`**: materialise a library's full asset plan
  into a destination directory with resumable state (`<dest>/.fetch-state.json`),
  per-file `.part` continuation, source rotation across mirrors, disk-space
  guard, and a JSON result (`files_total`, `files_pending`, `bytes_pending`,
  `fetched`, `failed`, `entries`). `--dry-run` reports the pending inventory.
- **Chunked parallel downloads** for large files (≥64 MiB): 16 ranged chunks per
  file inside one worker, assembled and digest-checked before the atomic rename;
  `OPERON_FETCH_CHUNK_MIN` overrides the threshold. Measured: Google-hosted
  objects reach ~1.6 MB/s aggregate vs 0.16 MB/s single-stream; IP-rate-limited
  hosts (EBI, MMseqs, GWDG) are bound by the guest's international egress.
- **Incremental fetch state**: the state file is rewritten after every file, so a
  killed run resumes from exact progress instead of restarting the plan.

## What ships in build 59

- **`library-installer deploy-assets --fetched-dir DIR`**: materialise assets
  from files already fetched into `DIR` (offline; plan sources are replaced with
  local files and digests are still recorded in the store). Together with
  `fetch-assets` (full download, resumable chunked transfers) and
  `verify-assets` (offline integrity report), an operator can pull a large plan
  in the background, check it, then install from disk.
- **`library-installer search`**: read-only lookup over configured asset
  registries (`<data>/asset-registries.json`, `asset-registries/1`); returns
  `url/size_bytes/sha256` per artifact, tolerates unreachable registries, and is
  documented in the trial guide §6.3.
- **Studio Assets page**: `Fetch status` and `Verify files` buttons with a
  fetched-files directory input (read-only queries), so progress and integrity
  are visible in the UI.
- **Seed library**: `asset-plan.json` cleaned (one unverifiable `sha256` removed
  after `verify-assets` found a mismatch); wheel rebuilt.
- Focused suites: `libraries`, `catalog drift`, `web` — 74 passed.

## What ships in build 58

- **`library-installer fetch-status`** — offline summary of a fetch loop from
  `<dest>/.fetch-state.json`: files done/partial/failed, bytes on disk, plan-declared
  total and remaining bytes (query, no receipt, no ticket).
- **`library-installer verify-assets`** — offline coverage check of fetched files
  (`ok`/`missing`/`size_mismatch`/`digest_mismatch`/`no_source`) with an optional
  `--digest-limit`; used to produce the asset-fetch evidence snapshots.
- **Studio Assets page** shows "Fetched files": *Fetch status* and *Verify files*
  buttons for the two commands above.
- **Seed plan digest fix**: the unverifiable `antismash/mite_1.3.tar.xz` digest was
  removed (publisher serves `2a3e4567…`, the plan claimed `4a83153d…`); library
  wheel rebuilt (`sha256 3b393cd0…`). Verification now reports 15 ok / 5 missing /
  0 mismatch on the in-progress fetch.
- **Evidence**: `docs/audit/1.0.0/e2e-evidence/asset-fetch/` (README, verify-pass2,
  status-pass2, snapshots/) and the RUN-REAL chain in `e2e-evidence/run-real/`.

## What ships in build 60

- **`library-installer fetch-status` reports throughput and an ETA**: every
  completed file (and every loop start) appends a `{t, bytes}` sample to the
  durable state file, and the status query returns `bytes_per_second` and
  `eta_seconds` once two samples at least 60 seconds apart exist.
- **Seed-library full fetch is running against real sources**: the 456.6 GB
  plan is being pulled to `D:\OperonAssets` with chunked parallel downloads,
  cross-connection resume and a durable state file; live status is documented
  in `docs/audit/1.0.0/e2e-evidence/asset-fetch/README.md`.
- **Windows installer**: `operon-1.0.0-60-windows-x64-setup.exe`
  (49,539,584 B, sha256 `c7d16c6b…`) bundles the CPython runtime, both products,
  the trial guide and the seed library wheel.

## What ships in build 55

- **Self-contained Windows installer**: `operon-1.0.0-55-windows-x64-setup.exe`
  bundles the CPython 3.12 runtime (no system Python required), both products,
  the trial guide and the seed library wheel, and updates in place
  (`install_server.py` builds, `data/1` marker, rollback kept).
- **`operon --version`** prints the product, build, data schema and protocol
  count without a root; `operon version --json` remains the machine-readable
  form.
- **Seed library wheel rebuilt** with the refreshed, sources-only asset plan
  (`asset-plan/1` plan_id `b22d53fb…`, wheel sha256 `d0f4335b…`). Source sizes
  were refreshed from the live audit and two verified S3 mirrors were added for
  `colabfold_msa` (`docs/audit/1.0.0/asset-sources.md`).
- **`library-installer deploy-assets` proven against a live https source**: a
  plan carrying only a download source (no `sha256`, no declared size) streams
  the payload, records the observed digest and materialises the store entry.
  Evidence: `docs/audit/1.0.0/e2e-evidence/asset-deploy-real/`.
- **Downloader proxy fallback**: when the ambient proxy variables are malformed
  for httpx (`Invalid port: ':1]'`), the transport retries with
  `trust_env=False` instead of failing the plan.
- **Gateway walkthrough in 4K** on the installed build: one `operon host serve`
  process serving `/health`, the Studio shell and `/mcp`, then the graph canvas
  (palette, nodes, edges, auto-layout, undo, save) and the Assets page —
  `docs/audit/1.0.0/e2e-evidence/gateway-4k/`.

## What ships in build 53

- **Graph canvas**: node positions persist in the graph document (`layout`),
  undo/redo (Ctrl+Z / Ctrl+Shift+Z), and one-click auto-layout.
- **One process**: `operon host serve` now serves the Studio UI, the HTTP API
  and the MCP Streamable HTTP endpoint (`/mcp`, Bearer token) from a single
  process; `python -m operon.mcp_server` remains available for stdio clients.
- **Seed asset plan refreshed** from the live source audit: 17 stale source
  sizes corrected, two verified S3 mirrors added for `colabfold_msa`, and the
  plan re-sealed (`asset-plan/1`). See `docs/audit/1.0.0/asset-sources.md`.

## What ships in build 52

- **Canvas node editor** in Studio (`#/canvas`): palette of installed operators,
  drag/click node creation, port-to-port edges, JSON parameter inspector,
  ticket-gated **Save revision** (`graph.save`) and **Open saved** (`graph.show`).
- **Assets page** in Studio (`#/assets`): deploy an installed library's asset
  plan from the UI; ticket prompt, mode/budget/limit fields, dry run.
- Web bridge passes root-CLI positionals (`account disable NAME`) and explicit
  catalog flags for `operator.show` / `remote.add`.

## What ships in build 50

- The Windows Setup executable bundles its own CPython runtime: the installer
  copies `python/` into the install folder and the launchers prefer
  `<install>\python\python.exe`, so no system Python is required.
- Studio graph editor: a node canvas over `graph/1` — the operator library is
  searchable, nodes are dragged into place, outputs connect to inputs, JSON
  parameters are editable, and revisions are saved through `graph.save`.

## What ships in build 48

- Asset plans may carry download sources only: `sha256` and `size` are optional.
  Several sources per entry are probed, the reachable/fastest one is used, and
  dead mirrors are skipped. The installer records the observed digest
  (`recorded_sha256`) and marks such entries `unverified: true`; `src/web/v0`
  and the CLI payload expose it (PHASE-E, `deploy-sources-48`).
- Undeclared sizes stream under the `--max-bytes` budget instead of being
  rejected; declared sizes are still enforced when present.
- Windows `.exe` installer (`operon-1.0.0-48-windows-x64-setup.exe`): double-click
  guided install, silent mode `--silent --install-root DIR`, embedded Studio
  product, trial guide in `docs/`.
- Focused suites at this build: `tests/test_assets_download.py`,
  `tests/test_assets_probe.py`, `tests/test_libraries_v0.py`,
  `tests/test_catalog_drift.py` — 63 passed together.

## What ships in build 47

- **Sources-only asset plans.** `asset-plan/1` entries may now declare only one
  or more download sources: `sha256` and `size` are optional (when present they
  still win). `library-installer deploy-assets` probes every declared source,
  downloads from the first reachable one (fastest first) and falls back to the
  others, recording the digest actually received per entry. `--allow-unverified`
  remains accepted for compatibility.
- **Windows .exe installer** `operon-1.0.0-47-windows-x64-setup.exe`: self-elevating
  WinForms setup produced by `scripts/windows_setup/Setup.cs` +
  `scripts/build_windows_setup.py`; embeds the root zip, the Studio bundle and
  the trial guide; `--silent --install-root <dir>` for smoke runs.
- Tests: legacy CLI cases in `tests/test_assets_probe.py` moved to the API
  surface (install_plan / probe_plan); the no-digest test checks the recorded
  digest through the materialised tree; `tests/test_libraries_v0.py` expects
  deploy-assets to succeed without a digest. 51 passed.

## What ships in build 46

- **Unverified remote assets are explicit**: `library-installer deploy-assets
  --allow-unverified` installs `http` sources that declare no `sha256`; the
  download is still digested (`recorded_sha256`, payload `unverified: true`)
  and the flag is off by default — without it the same plan fails
  `asset_plan_unverifiable` before any bytes are fetched. Evidence:
  `docs/audit/1.0.0/e2e-evidence/deploy-unverified-46/` (blocked run rc 4,
  accepted run rc 0, 1 MiB served from local HTTPS, store digest recorded).
- **Product artifacts**: root `.release/operon-1.0.0-46.zip` (458 files,
  sha256 `343384d4...`), Studio `d0e2b731...`, Windows platform package
  `e1f7fd75...`, Linux `31b15c8e...`, seed library wheel `e4511a1e...`.

## What shipped in build 45

Operon 1.0.0 is the rewrite epoch that replaces the 4.x / 6.0.0 line. Every
product reports version `1.0.0` plus a monotonic build integer; protocols are
namespaced and start at 1 (`operator-sdk/1`, `slot-manifest/1`,
`slot-interpreter/1`, `capsule/1`, `asset-plan/1`, `envelope/1`, `receipt/1`,
`remote-handshake/1`, `mcp-token/1`, `ui/1`, `module/1`, ...).

## What ships in build 45

- **Asset deployment verified end to end**: `library-installer deploy-assets`
  installs local plans into a store (`--store`, `--plan`, `--mode`,
  `--budget-bytes`); the payload now reports real `bytes_installed` and
  `bytes_skipped`, and the module CLI accepts the `library-deploy-assets` plan
  type. Build 43/44 fixed the installed-size accounting and the plan-type
  regression flagged by the gate.
- **Root** `.release/operon-1.0.0-45.zip` (458 files), platform packages
  windows/linux, Studio package unchanged.

## What shipped in build 42

- **Asset deployment (build 42)**: `library-installer deploy-assets` turns an
  installed library's `asset-plan/1` (or `--plan`) into a materialised asset
  store through the resolver's install pipeline. `--dry-run` reports
  `download/materialize/available` per entry with zero I/O; `--max-bytes` skips
  entries larger than the cap; `--budget-bytes` stops selecting once the
  declared size budget is spent (`skipped: asset_over_budget`); the payload now
  carries `bytes_installed`/`bytes_skipped`. Command is owner/admin with a
  one-shot `library-installer.install`-class ticket and appears in the catalog
  driven CLI/MCP/HTTP surfaces (80 commands).
- **Root** `.release/operon-1.0.0-42.zip` — 458 files; includes the new
  `operon/libraries/installer.py` deployment path, `operon/assets/install.py`
  `budget_bytes`, `tests/test_libraries_v0.py` budget test and regenerated
  `docs/design/COMMAND-CATALOG.md`. Studio package unchanged (same 3 files,
  deterministic hash `d0e2b731...`).
- Verification for this build: `test_catalog_drift` 7 passed, `test_libraries_v0`
  31 passed incl. the deploy-assets budget case; dry-run of the seed library's
  20 physical assets against a scratch root returns `plan_id
  0387accd56004ad1058aee3fec674b78702f87c3a5ce2228b7ae47eb1ec5c1fc` without
  materialising anything.

## What ships in build 41

- **Root** `.release/operon-1.0.0-41.zip` — 458 files, sha256
  `e416592013bd7c9a88e3adf2f5ae38a959c0b17a661455629dde848d8873ce44`;
  One command catalog (79 commands) drives CLI, MCP and HTTP; catalog-defined
  permissions, anonymous gate and one-shot tickets; every mutating command
  writes a `receipt/1` receipt; audit chain with `--verify`.
  `operon version --json` reports build, 18 protocol ids and the `data/1`
  schema; an unknown data schema is refused.
- **MCP adapter fix (build 41)**: the MCP server runs each tool by calling the
  same root CLI; a verbless family (`version.version`) is now invoked as
  `version` instead of `version version`, so the advertised
  `version__version` tool succeeds (`operon/mcp_server.py`, regression test
  `tests/test_mcp_v0.py::test_version_tool_reaches_a_verbless_family`).
- **Studio** `.release/studio-1.0.0-41.zip` — 3 members (`index.html`,
  `app.js`, `style.css`), 10872 bytes, deterministic, sha256
  `d0e2b7311bd8f9b8a6f4694151841b6163c5e9e7e27d1495dd83f19a389d5f6a`,
  metadata `studio-release/1` at `.release/studio-41.json` (build 41; the shell
  grew the step-up password dialog for dangerous commands, the API unwraps
  module results and Plans/Slots/Modules/Capsules pages are live). The Studio bundle is
  a standalone product (`scripts/package_studio.py`), and build 34 additionally
  ships it through the installer:
  `scripts/install_server.py install --source <root zip> --studio <studio zip>`
  extracts it to `<install>/studio/`, writes `studio.json` (`studio-install/1`)
  and reports it from `status`; the C# desktop setup under `installer/` is
  6.0-era and is not used by the 1.0.0 trial. The v0 static shell (status,
  catalog, Modules, Plans, Execute forms, Operators, Slots, Graphs, Capsules,
  receipts and audit) is served at `/` by the v0 API
  (`scripts/host_http.py`).
- **Installer** `install_server.py install ... --studio <studio zip>` installs
  the Studio bundle (`studio-install/1`, `<install>/studio`, `studio.json`);
  `update --studio` upgrades it and `uninstall` removes it.
- **Library** `.release/operon_library-operon-seed-1.0.0-py3-none-any.whl` —
  deterministic wheel, sha256
  `e4511a1ea72a0914e831e1f92abdaba372937ddf594f105e52196f222ba73738`,
  metadata `library-release/1` at `.release/library-33.json`; installing it and
  running `operator list` reports 1079 operators (verified).
- Slots and libraries are independently installed products:
  `slot-installer` / `slot-build`, `library-installer` / `library-build`,
  deterministic `.opslot` / wheel payloads, protocol-major pinning,
  `<data>/slots/<name>/<version>`, `<data>/libraries/<name>/<version>`.
- Graphs and capsules: `graph save/list/delete`, `capsule
  build/import/export/verify/list` (`graph/1`, `capsule/1`, content-addressed
  `cap1_<sha256>` documents).
- Assets (build 35): `asset resolve --requirements FILE [--capsule ID] [--save]`
  builds a deterministic `asset-plan/1` (`asp1_<32hex>`), resolving sha256 first
  in `<data>/assets/blobs` and then in the actor workspace; `path_hint` stays
  under `<data>/workspaces/<account>`; escape is `asset_path_denied`; duplicate
  mounts are `asset_mount_conflict`; unresolved required entries return exit 3
  with the plan saved for the UI.
- Step-up tickets (build 36): `POST /api/elevated` re-verifies the caller's
  password and returns one single-use 10-minute ticket (`ticket/1`), never
  persisted; Studio module actions with `ticket != "none"` open the password
  dialog and submit `/api/execute` with the ticket, and the API still refuses a
  dangerous command when no ticket is supplied.
- Credentials: one-shot bootstrap token, per-account sha256 recovery digest,
  roles `owner` / `admin` / `agent`, no plaintext fallback password.
- Remote roots: `remote add/login/connect` with revocable session tokens and a
  matching remote session required by `mailbox.put`.
- Operations: `root backup/restore/uninstall`, `root gc`, shared mounts, TLS
  pairing, `host run/service`, `mcp-token issue/revoke`, `elevated` tickets.
- Portability: `operon/paths.py` with `OPERON_ROOT` / `OPERON_DATA` /
  `OPERON_SECRETS`; no absolute home paths in shippable code.
- Installer: `scripts/install_server.py install|update|rollback|uninstall|
  status|list`; each build under `<install>/releases/<build>`, pointer in
  `<install>/current.json`, one data root per install (`data/1` marker plus
  `<data>/root_id`), launchers `<install>/bin/operon.cmd` (Windows) and
  `<install>/bin/operon` (needs `python3`).

## Fixes after build 8 (builds 9–36)

- Entry: the legacy routing fallback is gone — an unresolved command is
  `unknown_command` with exit code 4, and `mcp serve` fails closed without a
  token.
- Paths: slots/libraries/modules now live under `<data>/` (model §4.1) instead
  of the root top level; `paths.py`, installer tests and `tests/test_paths.py`
  agree.
- Studio Modules page: `module.pages` (`ui-pages/1`) exposes every installed
  module `ui/1` page with permission filtering, role filtering and validated
  command references; the shell renders tables, key-value panels and
  ticket-free actions. Graphs, Capsules, Slots and Libraries ship their pages
  in the module manifests.
- Capsule: the default operator resolver reads the installed library
  (`<data>/libraries`), so `capsule build --graph ... --slot NAME=PROTOCOL`
  works on an installed build.
- Command surface: `account create NAME` is positional, `login --user`, the
  operator family takes `--library/--operator`, `graph.show` exists, and
  `mailbox put --module/--version` is optional (derived from `plan_type`).
- Tickets: `root.backup/restore/uninstall`, `slot-installer` and
  `library-installer install|uninstall` consume one; `graph.save`,
  `capsule.build` and `mcp-token.issue` do not.
- Studio: `/api/plans` stores uploads under the workspace, the v0 shell renders
  Status/Catalog/Plans/Execute/Operators/Graphs/Receipts, and the packaged
  Studio artifact is the built shell (`scripts/package_studio.py`).

## Changes in build 29

- **Plans page.** Studio adds `#/plans` (nav "Plans"): lists the account's
  uploaded plans from `GET /api/plans`, views one with `GET /api/plans/{name}`
  (name, sha256, bytes, document) and deletes it with `DELETE /api/plans/{name}`
  (204). Plans remain files under `<data>/workspaces/<account>/plans/`, written
  by the existing `POST /api/plans`; the page makes the plan files reusable
  across Graphs, slot and capsule commands.
- No protocol or catalog change: the Plans page is a UI surface over the
  existing plan files.

## Changes in build 30

- **Slots page.** Studio adds `#/slots` (nav "Slots"): lists installed slots from
  `slot-installer.list` (name, version, protocol, sdk, path), builds a slot with
  `slot-build.build` (`source` required, `out` optional) and uninstalls with
  `slot-installer.uninstall` (`name`, optional `version`, one-shot `ticket`).
  The page is an editor over the existing commands; the slot product
  (`operon/slots/`) installs and lists the same tree the CLI uses.
- No protocol or catalog change.

## Verification performed

- Build 34 installed smoke on a fresh root (`install_server.py install --studio`,
  `/tmp/op-i34c`): version, bootstrap, login, account create with a ticket,
  slot build/install/list, graph save, capsule build, audit verify — all rc 0;
  the Studio bundle unpacked to `<install>/studio/` (`studio.json`, three assets).
- Focused suites green (21 files, run in three batches with
  `python scripts/run_focused_tests.py`): `test_root_cli.py`,
  `test_authorization.py`, `test_module_cli.py`, `test_host.py`,
  `test_receipts.py`, `test_root_remote.py`, `test_paths.py`,
  `test_catalog_drift.py`, `test_slots_v0.py`, `test_libraries_v0.py`,
  `test_mcp_v0.py`,
  `test_web_v0.py`, `test_graphs_v0.py`, `test_capsules_v0.py`,
  `test_packaging.py`, `test_installer.py`,
  `test_installation_maintenance.py`, `test_host_service.py`,
  `test_ui_auth.py`, `test_studio_package.py`, `test_seed_library.py`.
  `tests/test_parity_control_plane.py`, `test_mcp_adapter_gaps.py`,
  `test_mcp_agent_contracts.py` and `test_result_viewers.py` are 6.0-era
  tests of the removed MCP surface; they are not part of the 1.0.0 suite.
- Build 28 counts: 93 + 80 + 80 passed, 2 skipped; E2E rc 0.
- `scripts/e2e_0_0_0.py`: 55 checks over bootstrap, accounts, slots,
  libraries, graphs, mailbox, receipts, audit, backup/restore, two-root remote,
  MCP tokens, host, uninstall.
- Installed-build walkthrough (`TRIAL-GUIDE-1.0.0.md`, 29 steps) run against
  `/tmp/op-i26` built from build 26: bootstrap, login, profile, account
  list/create, elevated tickets, slot build/install/list/uninstall, graph
  save/list, capsule build, mailbox put/ls, receipt ls/show, audit verify,
  host status, backup verify, mcp-token issue/list — all pass. It found and
  fixed: library/slot/module roots outside `<data>`, the capsule default
  operator resolver, `operator list` / `library list` reading the root
  instead of `<data>`, `mailbox put --module` being mandatory, and a
  library uninstall while a capsule still references it.
- Library uninstall is refused with `library_in_use` while a capsule or
  run journal references the library (as required); delete the capsule or
  pass a force uninstall when it is genuinely stale.
- Library wheel end to end: installed into a scratch root,
  `operator list` -> 1079 operators, uninstall clean.

## Known gaps and accepted limits

- CLI parameter names/flags still drift from the catalog for some commands
  (documented in `docs/audit/1.0.0/CLI-RECHECK.md`, P2); commands are all
  reachable and the catalog remains the single source.
- A graph with no operator nodes builds a zero-step capsule (accepted model
  surface; it is a smoke test, not work).
- The desktop shell (`desktop/`, `install.ps1`) is not part of this build:
  Studio is a web bundle and the PowerShell installer has not been verified on
  a clean Windows machine.
- Accepted gaps are listed in `docs/audit/1.0.0/PHASE-D-GAPS.md`.
- The Chinese quickstart is `QUICKSTART.zh.md` with `README.zh.md`.
- `graph`/`capsule` module families return one JSON envelope; add `--json` and
  read `receipt.detail`.

## Artifacts

| file | bytes | sha256 |
| --- | --- | --- |
| `operon-1.0.0-26.zip` | 451 files | `16a59ac98cd2d51cddc5390123226898321dedb0c49eaa98dcf596119640249d` |
| `studio-1.0.0-26.zip` | 3 files | `0c0c4bde19a5651a154843751513209bdce2b757613ab7773808be992260580a` |
| `operon_library-operon-seed-1.0.0-py3-none-any.whl` | — | `e4511a1ea72a0914e831e1f92abdaba372937ddf594f105e52196f222ba73738` |

Checksums are also in `.release/SHA256SUMS`. Try it with
`docs/user/TRIAL-GUIDE-1.0.0.md`.

## Trial E2E (builds 38–41)

- **Plan-type registry fix (build 38)**: `mailbox.PLAN_TYPES` now accepts the
  `run-cancel` / `run-status` / `run-journal` plan kinds advertised by the run
  module manifest; `/api/plans` moved to `201`, module-family results are
  unwrapped for the HTTP bridge, and `capsule.verify`/`capsule.export` take
  `--id` on both the module manifest and the catalog.
- **Trial downloads (build 41)**: Studio serves `GET /api/downloads`,
  `GET /downloads` and `GET /downloads/<name>` for the two platform trial
  packages, filtered to the newest build. `scripts/build_platform_packages.py`
  produces `operon-1.0.0-41-windows-x86_64.zip`
  (`f61df9762709e38408deadeca4628a8b725221f823742ff2146da1cb0208677e`) and
  `operon-1.0.0-41-linux-x86_64.tar.gz`
  (`ffbababc28f991199492bfdd83a991eb7fdfa046be3ae46eb3cedfba7591f787`), each with
  a platform `install.cmd` / `install.sh` wrapper.
- **Recording tooling**: `scripts/record_screen.py` (frames + GIF + manifest)
  and `scripts/ui_e2e_cdp.py` (stdlib Edge DevTools client) drive the recorded
  trial round; `scripts/run_ui_e2e.py` orchestrates download → clean Windows
  install → SSH Linux install → Studio UI walkthrough. Round 1 evidence:
  `docs/audit/1.0.0/e2e-evidence/ui-round1/` (indexed in
  [E2E-TRIALS.md](audit/1.0.0/E2E-TRIALS.md)).

### Release-status correction — existing packages stale after post-final hotfix (2026-12-16 16:35 +08)

The lead notice received at 2026-12-16 16:32:13 +08 reports a post-final hotfix for the capsule detail read-only API and UI verification rendering. The four affected files in the working tree have mtime 2026-12-16 16:30:20 +08. Packaging took the after-accept-09 snapshot at 2026-12-16T16:32:12+08:00 and compared it with the final-build snapshot. HEAD is unchanged, the index diff is empty and all 16,188 ignored build inputs are unchanged, **but four non-doc source paths differ from what the frozen build was taken from**:

| changed source path | final-build snapshot SHA-256 | post-hotfix snapshot SHA-256 |
|---|---|---|
| `src/web/v0/app.py` | `1df34ae380a9983fce3a94e3c1064382f55c46a1941f9d8a3edbc42f2a05afdb` | `2ce13b82236ae395e9f65f64ef8ac8adf352b256e9ca06e3cc79c4f7b414515c` |
| `src/web/v0/studio/app.js` | `d5c971d222be97fd1366ed93d4c7b4bb727764edafa9b94641d493c96d793bea` | `6d18296a699a69c040faed82bac044ee635dda7d68d4eac788295f364bc38627` |
| `src/web/v0/studio/index.html` | `bfd1a267fb53e50886dbc792f5e237fd8eb355faca4020d47ea062b61f295735` | `f1afd089b942c11086efdd7ccbde69079617f95a290b69e804b878bac00e2085` |
| `src/web/v0/studio/style.css` | `863e0eab6bdd2af6fbecfa473608352f21bfa8223636fc5a06e3bd97b52e36ac` | `b21234e5e09c1124d18a0f730fee7fdf89e3889a91db049bbd55a41be94c80f8` |

`sha256sum -c SHA256SUMS` in `.release/build80` was rerun at 2026-12-16T16:35:42+08:00: all seven payload checksums still match, and the artifact mtimes are unchanged (14:52–14:55 +08). That confirms the old files are intact; it does **not** mean they contain the hotfix. **The existing `.release/build80` artifacts are STALE relative to the current working tree and are not a release of that tree. They were not rebuilt.** The earlier 16:26 audit saying that only docs/evidence had changed was true of its earlier snapshot, before these source edits; it is retained only as a superseded point-in-time history entry in `source_freeze_audit_history`.

The current audit snapshot is archived at `.release/build80-evidence-final/logs/source-snapshot-after-accept09-doc-update-20261216T163212+0800.txt` with SHA-256 `adb1e428c8f3d4bafb21c90eb898acb3e5c552155491fd130263de77f914657c`. See `DELIVERY-MANIFEST.json` → `source_freeze_audit`; the pre-hotfix audit is in `source_freeze_audit_history`.

A post-reconciliation check at 2026-12-16 16:36:15 +08 (snapshot SHA-256 `930a32f7957991ea754cc9a911a0e46e419d63e9eca8164e394e51732ccdfb35`; archived as `.release/build80-evidence-final/logs/source-snapshot-after-hotfix-doc-reconciliation-20261216T163615+0800.txt`) compared against the 16:32 snapshot found no additional non-doc changes: the same four hotfix source files remain the source differences, while five docs/evidence deliverables differ solely because of this correction. The existing artifacts were still not rebuilt.

**Prepared rebuild (not executed, and not authorized yet):** the lead instructed packaging not to rebuild until an explicit new freeze after `11`, `12B`, `12A` and `07` are all accepted. Once that explicit freeze arrives, the command is:

```bash
cd /home/gavin/Operon
bash scripts/build80_release.sh .release/build80-freeze2 /mnt/d/tmp/build80-freeze2-logs
```

The output directory must be new/empty; the script refuses a non-empty output and verifies the before/after source snapshot is stable. After it finishes, verify its `SHA256SUMS` and new snapshot before any promotion; do not overwrite the existing `.release/build80` set until the replacement is fully verified and the lead accepts it.

---

## HISTORICAL — superseded Freeze-2 rebuild (17:31 +08); does not record the round-2 slot-09 qualification

**Status: FINAL / verified.** The lead's final-freeze notice at 2026-12-16 17:13:26 +08 authorized the rebuild after all storyboard slots, including the 07 retake, were accepted. The lead reported 07 ACCEPTED FINAL after review. Packaging rebuilt into a new directory and verified it. This final section supersedes the stale/interim statuses above.

### Verified final artifacts

Release directory: `/home/gavin/Operon/.release/build80-freeze2/`. These 7 payload hashes are the complete `SHA256SUMS`: `sha256sum -c SHA256SUMS` is 7/7 OK. The last two rows are auxiliary files rather than payload-checksum entries.

| file | bytes | SHA-256 |
|---|---:|---|
| `operon-1.0.0-80.zip` | 1,888,915 | `a1ecf5448dd875ad6811fe0d86da71c6051fb72cbc60b950419f1f115fb44758` |
| `studio-1.0.0-80.zip` | 108,384 | `7da99d003755d033d2d041925ddaf972fea52134be654858363511086011e687` |
| `studio-80.json` | 542 | `af29a2350225a6f7369c2ca946712626183100251dd53f36892749cc6e9d8744` |
| `operon-1.0.0-80-windows-x86_64.zip` | 1,858,087 | `f7392903dadbf4a14c3c79390692cc339696a494234a908e305839771ae1bbf5` |
| `operon-1.0.0-80-linux-x86_64.tar.gz` | 153,247,056 | `c5591eaeadfa367f377d1cbd67b407f565a1e4042c7facc006037dbfabed81fd` |
| `operon-1.0.0-80-windows-x64-setup.exe` | 116,042,240 | `e2157b9dbca8a680ba5a7a5fddb1d9f74e4b4e529728fa21de45068abb6d3d8d` |
| `packages/operon_library-operon-seed-1.0.0-py3-none-any.whl` | 13,650,404 | `f79228973a4276598a1f5aa52008d8c1302fbccdd5580b39883c2aa8e862fee0` |
| `packages/python-1.0.0.opslot` | 7,558 | `9fdfa63fcdbe485b1c4edd48f8fec8332957fa1a67c20988802f7abfb2f0971f` |
| `SHA256SUMS` | 699 | `d0d7304b4166b0369f3b0e7adaba16434d6b7065865e6eb10e0161e1486015cd` |

`SHA256SUMS` SHA-256 is `d0d7304b4166b0369f3b0e7adaba16434d6b7065865e6eb10e0161e1486015cd`. `studio-80.json` reports product `studio`, version `1.0.0`, build `80` and the fixed timestamp `1970-01-01T00:00:00Z`; it is not itself listed inside `SHA256SUMS`.

### Build provenance and verification

- **Authorized final rebuild:** `cd /home/gavin/Operon && bash scripts/build80_release.sh .release/build80-freeze2 /mnt/d/tmp/build80-freeze2-logs`. The run started 17:21:16 and the script completed at 17:25:18 +08, exit 0.
- **Snapshot gate:** the source snapshot immediately before and after is byte-identical (4,238,841 B, SHA-256 `2dc5d3052d0da6f81cfd4ffb2b3717d98a990a505720cc4f0a1174d5808e1987`). The run log ends `SOURCE_SNAPSHOT_STABLE`. HEAD is `584ac57cbbbba0ad087bb201f1a0d56c57324ea2`; the release is the verified working tree, not the HEAD commit alone. Archived copies are under `.release/build80-evidence-final/logs/final-rebuild/`.
- **Invalidated attempt:** the first attempt during the same final freeze produced bytes but the gate failed with `SOURCE_SNAPSHOT_CHANGED during build: not a frozen snapshot`, because a scheduled asset-fetch evidence snapshot rotated during the build. It was not a source edit and no build script was changed. Those artifacts were preserved under `.release/build80-freeze2-attempt1-source-drift/` as **not release**. The GNU gzip Linux tar and compiled Windows setup differed bytewise between attempts; the root zip, Studio zip, Windows wrapper zip, seed wheel and Python slot were identical. Byte-for-byte reproduction of all outputs is therefore not claimed.
- **Independent packaging verification:** `verification/verify80_freeze2_report.json` records **58 checks passed, 0 failed** at 2026-12-16 17:25:51 +08. It verified the seven checksums, ZIP/tar CRC and member metadata, build80 version markers, root worktree equality, Studio members, nested root/Studio zips, setup payload and embedded runtime/executables, and Setup.cs labels. It did not install the exe or launch the Linux tar.
- **Final evidence hash pass:** packaging rehashed all 14 accepted-final media files against the manifest (all matched). The stored media validators/manifests/timelines were hash-bound and read, not rerun; packaging did not play videos or independently judge semantic content.

### Lead-accepted delivery-file coverage and Freeze-2 evidence update (historical; slot-09 qualification corrected by Freeze 3 section)

Canonical delivery order: `01 → 02 → 03 → 04 → 05 → 06 → 07 → 08 → 09 → 12A → 10 → 11 → 12B`. Thirteen delivery files were lead-accepted as media evidence (**14 media files, 214,936,675 bytes**). This is delivery-file acceptance only: the original slot 09 requirement is NOT completed; the all-1079 plan was not deployed.

- **07 accepted final:** `D:\operon-edit\record80\07-catalogs-4k.mp4`, 7,248,882 B, SHA-256 `74a54f762703c64524d17d3627be86df97737d30da7fe3bc10255548466c927a`; stored validator `valid:true`, 10/10 checks true; timeline 1166 frames at 30 fps / 38.867 s; captured 473 / distinct 421 frames, 464 unique source frames, 702 held output frames; actions move 13, click 11, typeText 2, key 2, wheel 7, scroll 2. Lead's content description: command catalog/filter/detail, operator library/paging/search/detail, modules catalog. This is attributed to the lead, not a packaging semantic verdict.
- Evidence copies added under `.release/build80-evidence-final/records/`: `07-validation.json` (5,496 B, `cac316820771b56efff798b99c88b8dcd2ab0daf8b8e4df731943644bdaf5827`), `07-manifest.json` (342,222 B, `98a2f4616c6dae888bf33862ab53f51baee45ec9fccb8489ea4bcdbd391e338c`), `07-timeline.csv` (28,978 B, `2c6da36bb8c1e21ac5ce7250a2ede00deb4c2155dd552f4aea7e4a17e62308fa`) and `07-record.log` (15,606 B, `42a6365f1139ee61bc3e4c3b4d16eec927fe60ad8c5daaab2e4a5bcc7620cf7c`). The earlier pre-freeze 07 validator was historical and was replaced after backup.
- Corrected raw video-pipeline index copies: `records/video-pipeline-README.md` (14,165 B, `71bfaf998c454b59bba20686ef9c983d7d24770733d78734943f0d1d56430ff9`) and `records/video-pipeline-FINAL-ARTIFACTS.json` (16,052 B, `3663c48050c8943abe66785de8e717dd9000397a86d7196f65ebff5eb2ea7411`). The authoritative wrong-hash warning remains: do not use informal 11/12B hashes; actual 11 is `8cc8664287943da94fc61501d2ec9211e738d6e2dda40dd4f3ba4ca481e4ba9e` and actual 12B is `42d090de87ac77b35cef5020ec8ca7c54e22536c94fdd994c1dadc798446153e`.
- **Captions remain partial:** final rescan at 2026-12-16T17:31:21+08:00 found only `D:\operon-edit\video01-record\01-clean-install-chinese-nav-4k.srt` (5,162 B, SHA-256 `e7412a75796f5e6ce7616fb4b3eee53549f7b513240ee90bf57c745abd81d9f9`, 43 cues). No VTT and no caption file for any other slot was found; no complete-caption claim is made.

| slot | title (manifest) | accepted media file(s) | bytes | evidence read |
|---:|---|---|---:|---|
| 01 | Fresh Windows install, full Chinese UI, navigation order | 01-clean-install-chinese-nav-4k.mp4 | 63,427,045 | stored validation evidence |
| 02 | Administrator and ordinary account: UI and permission differences | 02-accounts-roles-isolation-4k.mp4 | 6,872,707 | stored validator: 13/13 checks true |
| 03 | Fresh Linux command-line deployment in a real terminal | 03-linux-root-4k.mp4 | 13,242,600 | stored validation evidence |
| 04 | Remote root connection | 04-remote-root-4k.mp4 | 4,407,883 | stored validator: 13/13 checks true |
| 05 | MCP service: existing permanent token, real client Connected/initialize/tools/list/read-only call, refresh persistence | 05-mcp-service-single-take-4k.mp4 | 11,461,179 | stored validator: 20/20 checks true |
| 06 | Slot and operator-library management across local and remote roots | 06-remote-root-4k.mp4 | 20,549,727 | stored validation evidence |
| 07 | Commands, modules and operator catalogs | 07-catalogs-4k.mp4 | 7,248,882 | stored validator: 10/10 checks true |
| 08 | Asset plan scope and entry points | 08-asset-plan-scope-4k.mp4 | 12,432,517 | stored validator: 14/14 checks true |
| 09 | Asset full flow: operator-library extraction, remote-root asset plan search/edit, resource linking and deployment | 09-asset-plan-editor-4k.mp4 | 20,643,733 | stored validator: 16/16 checks true |
| 12A | Asset-plan receipts: progress, quantitative steps, live console log, automatic and cross-root refresh | 12a-asset-receipts-4k.mp4 | 7,967,960 | stored validator: 16/16 checks true |
| 10 | Canvas, graph and capsule packaging (10+ real operator steps; temporary capsules removed) | 10-build-4k.mp4, 10-run-4k.mp4 | 27,871,445 | stored validation evidence |
| 11 | Capsule run: same 10+ step graph on local and remote roots | 11-capsule-portable-run-4k.mp4 | 12,591,554 | stored validator: 14/14 checks true |
| 12B | Capsule-run receipts: real step status, logs and cross-root refresh | 12b-capsule-receipts-4k.mp4 | 6,219,443 | stored validator: 14/14 checks true |

### Evidence package and limitations

- The evidence package root is `/home/gavin/Operon/.release/build80-evidence-final/`; `DELIVERY-MANIFEST.json` is the machine-readable authority for evidence report hashes, validator metrics, lead-acceptance times and limitations. `final-artifacts.json` indexes the final release files. `EVIDENCE-SHA256SUMS` covers the evidence package (all files except itself); `documents/SHA256SUMS` covers its five synced copies.
- The prior interim manifest and documentation state were backed up outside the repository before the final update. Old `.release/build80` was not modified; it is historical. Old verification reports named `verify80_final*`, old build logs and `evidence-inventory.json` also remain historical; final verification is `verification/verify80_freeze2_report.json` and final logs are under `logs/final-rebuild/`.
- **Not claimed:** packaging did not rerun the video validators, play the videos, run a full functional/E2E/browser suite, install the Windows setup exe, or launch the Linux tar. Video/storyboard acceptance is the lead's recorded decision; stored validator facts are attributed to their reports. Compatibility with fresh platform installs is only as supported by existing cited E2E evidence. The release is verified byte-wise against the frozen working-tree snapshot and package checksums, not as a clean-commit reproducible build of every binary.

