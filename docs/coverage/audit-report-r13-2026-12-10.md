# Independent Audit r13 — `PRODUCT-TECH-REPORT-2026-12-10.md`

- **Audited commit:** `9cb6cd20d` ("Refresh the 2.5 freeze hashes after re-approval"), parent `5ed101f9f` ("Re-approve protocol revision 2.5 for the multi-tree architecture"), parent `f5765fb4b`.
- **Target:** `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md` at `9cb6cd20d` — 715 lines, 38 `##` sections (0, 1–35, revision note).
- **Scope:** operator library and the whole application: desktop shell, frontend, web API, engine, environments, sandbox/capsule protocol 2.5, remote/cluster, MCP, installer, tests, release.
- **Method:** clean export of the pinned commit (`git archive 9cb6cd20d | tar -x -C /tmp/op9cb`), so that no working-tree edit could contaminate a count or a behavioural check. Every number below was reproduced in that tree; every source line cited is from the export. The working tree contained unrelated uncommitted edits to `operon/scheduling.py` and `tests/test_scheduling.py` at audit time; they were deliberately excluded.
- **Verdict: REJECT.**

The report is strong on the operator library and on several engine/remote mechanisms, but its central 2.5 chapter describes an installer and a runtime that are not the ones committed at `9cb6cd20d`. Four P0 findings invalidate the "accurate at this commit" claim; the report cannot be accepted until they and the P1 findings are corrected and the changed sections are re-audited.

---

## 1. Verdict and summary

**REJECT.** Reasons, in order of severity:

1. **P0-1 — the report is pinned to the wrong reality.** It declares baseline `96b7ce6e` / protocol 2.4, says the 2.5 work is uncommitted, and names `5108218da` as the current commit. The audited commit is `9cb6cd20d`, the 2.5 design and approval commits are its ancestors, and `check_protocol_status.py` reports PASS for 2.5 at this commit.
2. **P0-2 — §20 and §10.1 misdescribe the committed installer lifecycle.** `installation.json` is not inside a version tree, the uninstaller is not tree-internal, no old tree is marked `retired`, no service writes `run/<tree_fp>.json`, uninstall does not delete the called tree or its registration, and `tree forget --delete` does not exist.
3. **P0-3 — the `operon tree` CLI is fabricated.** It is claimed in §30 and in the revision note; the committed CLI has 32 subcommands and none of them is `tree`.
4. **P0-4 — the 2.5 receipt/scoring/proxy flow is presented as live but is not wired.** The receipt module enforces the executor-only rule correctly, but nothing imports it outside tests; `env_score_query` does not exist; `environment_score`/`rank`/`choose_proxy` are only exercised by unit tests; `missing_requirement` exists only as an uncommitted working-tree change.

**P1:** 123 real routes vs "124" and a table that sums to 121; cluster "16 / 3,117" pairs a 16-file count with the 13-file top-level line count (17 files / 3,629 lines overall); operator category table's 264 vs the real 129 remainder (it would sum to 1,208 against a 1,073 total); per-profile single-instance mutex contradicts "no host-level mutex"; the 2.5 protocol area (capsule manifest, slot ABI, asset manifest, remote capsule) has no dedicated section despite being a required area; the C# and Python `trees.json` schemas diverge.

**P2:** frontend 116 vs 117; `src/web` 32 / 11,832 vs "33 / ~13,000"; docs verification 16 top-level vs 18 including `failure-analysis/` (scope); "13 C# files" vs 10 `.cs` + 3 build files; CLI list shows 30 names while claiming 32; engine module table counts an application-layer planner as an engine module; pool wording implies no dispatch while `MultiWorkspaceExecutor` dispatches to workspace JobService; `pool/logs` and `pool/state` have no implementation; the "106 native tests PASS" claim has no cited command/output and was not reproduced.

The report is **not** a doc mirror: it explains static v3 validation, sidecars, lazy registration, the engine state machine, admission, remote transfer planning, and honest gaps with real file/function references. That is the right genre. The failure is factual drift around 2.5 and a handful of unreproduced counts, not a lack of mechanism.

---

## 2. P0 findings

### P0-1 — Wrong baseline, wrong 2.5 status, wrong "current commit"

- **Location:** report L3 (header), L557 (§27), L713 (revision note).
- **Claim:** "协议基线 `c65d223...`（2.4 冻结/批准）· 代码基线 `96b7ce6e...`（r11 代码修复）"; "2.5 的多树命名/`trees.json`/回执验签/评分/`operon tree` CLI 在本工作树实现但**尚未提交**"; "当前提交 `5108218da` 的安装器仍是 2.4 删除语义".
- **Evidence at `9cb6cd20d`:**
  - `git log --oneline -3` → `9cb6cd20d Refresh the 2.5 freeze hashes after re-approval` / `5ed101f9f Re-approve protocol revision 2.5 for the multi-tree architecture` / `f5765fb4b Record`.
  - `python -X utf8 scripts/check_protocol_status.py` → `PASS protocol status 2.5`, approval commit `5ed101f9f94b`, design commit `f5765fb4b7ea`, all six hashes ok.
  - `python -X utf8 scripts/check_version_consistency.py --strict` → `version consistent 6.0.0 ... protocols consistent 2.5 (5 frozen)`.
  - `docs/design/sandbox-capsule.md:3` says "Status: revision 2.5 (2026-12-10)"; `docs/design/protocols/APPROVAL-2.5.json` and the five frozen protocol files exist in the commit.
  - The installer already contains 2.5 scaffolding: `installer/InstallEngine.cs:1614` `TreeFingerprint`, `:1636` `RegisterTree`, `:880` "2.5: keep every tree".
- **Why material:** every later statement about "what exists" is anchored to the wrong commit. A reader cannot tell whether §10.1/§20 describe code or a proposal, and §29 (which correctly reports 2.5 approval) contradicts the header and §27.
- **Exact fix:** set the header to the audited commit and the actual freeze: code `9cb6cd20d`, protocol 2.5 with the approval/design commits from `PROTOCOL-STATUS.md`. Delete the "not committed" sentence and the `5108218da` sentence from §27; replace them with a per-mechanism "committed / partial / design-only" table. If the intent was to audit `96b7ce6e`, then the whole report must be regenerated against that tree and this audit re-run; the present file cannot be both.

### P0-2 — §20 / §10.1 installer lifecycle does not match `installer/InstallEngine.cs`

- **Location:** report L260, L270, L274, L276, L482, L486; also the §10.1 layout table at L256–L266.
- **Claims:**
  1. L260: a version tree contains "代码、槽、私有解释器、`installation.json`、卸载器".
  2. L482: upgrade "旧树标 retired"; "服务启动时写 `run/<tree_fp>.json` 端点"; "同一固定根允许多棵树同时运行，无主机级互斥".
  3. L486: uninstall deletes "该树目录与注册项"; other trees are kept.
  4. L274/L276: `tree forget --delete <tree_fp>` is the only deletion path.
  5. L270: "解析器读 `installation.json`，不依赖目录名".
- **Evidence at the commit:**
  - `installer/InstallEngine.cs:106` `ReceiptPath(root) => Path.Combine(DataRoot(root), "installation.json")`; `:107` legacy root path; `:600` `InstallFiles.AtomicJson(ReceiptPath(root), receipt)`. The tree receives `.operon-install.json` (`:482`), not `installation.json`. The uninstaller is `Path.Combine(root, "Operon_Uninstall.exe")` (`:582`), i.e. fixed root, not tree-internal.
  - `:1636–1678` `RegisterTree` writes `trees.json` with `"schema": "operon-trees/1"`, then adds one entry with `"state": "active"` and fields `tree_fp/version/payload_sha256/install_uuid/app_root/installed_at/last_used_at/exposed_port/capabilities/node_ids`. It never reads the previous entry, never writes `retired` or `revoked`. The only `retired` in the file is a comment at `:607`; the only `tree forget --delete` strings are comments at `:608`, `:880`, `:913`, `:1399`.
  - `:1662` derives the tree fingerprint from the directory name (`name[(name.IndexOf('-') + 1)..]`), not from `installation.json`. `TreeFingerprint` at `:1614–1618` is `tf-` + first 32 hex of SHA-256(machine_id + install_uuid), which does match report L269, but the "parser reads installation.json" sentence does not.
  - `:815–897` `Uninstall`: removes pinned shortcuts/registration, deletes the root uninstaller and locator, and only if `purgeData` deletes `data/` (`:884–890`). It does not delete `versions/<...>` and does not remove the `trees.json` entry. It logs "用户档案、路线、数据和任务记录均已保留" (`:894`).
  - No service writes `run/<tree_fp>.json`: `grep -rn 'run/' --include='*.py' operon` finds only the docstring at `operon/tree_registry.py:4`. `TreeRegistry._publish_endpoint` is called at registration (`operon/tree_registry.py:89`), not at process start, and `grep -rn 'tree_registry' --include='*.py' operon src` finds no runtime importer (tests only).
  - There is a dead `RemoveVersionTrees` method (`:1681–1715`) that would delete stale trees, but `grep -n 'RemoveVersionTrees' installer/InstallEngine.cs` finds only its definition and comments — no call site. It should either be removed or wired; today it is dead code, not evidence for the report's "never delete" claim.
- **Why material:** this is the report's headline 2.5 mechanism. A reader would believe receipt and uninstaller are tree-local and that an old tree is retired and non-deletable. The opposite is true: receipt is root-local, old trees are left `active` with no retirement record, and uninstall/forget are not implemented as described. This is exactly the kind of "design written as implementation" the report says it avoids.
- **Exact fix:** rewrite §20's six steps and the §10.1 layout table to the committed behaviour:
  - receipt: `data/installation.json`; `.operon-install.json` inside the tree; uninstaller at fixed root;
  - registration: one new `active` entry; prior trees untouched (no `retired` writer);
  - endpoint: no service-written run file; `TreeRegistry` publishes at register and is unused;
  - uninstall: keeps every tree, its registration, and data unless `--purge-data`;
  - `tree forget --delete`: unavailable (see P0-3); either implement it or remove the promise.
  Then add a "2.5 design vs committed code" table with one row per mechanism and a status column.

### P0-3 — `operon tree` CLI does not exist

- **Location:** report L625 ("32 个 CLI 子命令（含 `tree`）"), L712 ("`operon tree` CLI 已补（32 个子命令）"), and the lifecycle promises at L274/L276.
- **Claim:** the CLI has 32 subcommands including `tree`; `tree forget --delete` is the only deletion path.
- **Evidence:**
  - `python -X utf8 -m operon --help` lists exactly 32 names: `help/guide, bootstrap, serve, service, migrate, registry, sessions, context, operators, workflow, environment, resources, engine, pool, script, graph, events, run, jobs, artifacts, viewers, servers, storage, plan, plugin, library, routes, schema, browse, mcp, capabilities, canvas`. No `tree`.
  - `grep -n 'add_parser' operon/cli.py | wc -l` → 32; `grep -n 'tree' operon/cli.py` finds only a URL query at `:746` (`'unit': args.unit or 'tree'`), unrelated.
  - `python -X utf8 -m operon tree --help` → exit 2, argparse usage/error.
- **Why material:** the report's only documented deletion path is a command that cannot be invoked; §30 and the revision note explicitly claim it was added. This is a fabricated capability, not an imprecise count.
- **Exact fix:** remove "含 `tree`" from L625 and the revision-note sentence at L712; remove the `tree forget` promise from §10.1/§20 until a parser and implementation exist. If the CLI is intended, add it in a separate commit and cite `operon tree --help` output in §31.

### P0-4 — 2.5 receipt, environment query, and proxy selection are described as runtime mechanisms but are not wired

- **Location:** report L273–L284 (§10.1 "回执与执行者" and "评分与选择").
- **Claims:** owner obtains `receipt_delta`+`slot_state` through the executor network manager, verifies the registered executor key, filters by origin, merges into its history; owner sends `env_score_query` to candidates and computes coverage; ranking is `env_score → compute_score → recent success`; the proxy must be a real task target.
- **Evidence:**
  - `operon/capsule/receipt.py:82` `read_executor_receipts(receipt_dir, tree_fp)` does reject a non-executor reader; `:113` `owner_merge` filters origin and verifies signatures. The executor-only rule is implemented **in that module**. But `grep -rn 'capsule.receipt\|read_executor_receipts\|owner_merge' --include='*.py' operon src` finds only the module itself — no service, engine, remote, or CLI importer outside tests. There is no owner-side network fetch of `receipt_delta`/`slot_state` in the committed runtime.
  - `grep -rn 'env_score_query' --include='*.py' operon src` → no match. `operon/scheduling.py:21` defines the pure `environment_score(executor, requirement)`; `:38–40` `rank` sorts by `(-environment_score, -compute_score, tree_fp)`; `:43–46` `choose_proxy` returns the first executor with `compute_score > 0`. `grep -rn 'choose_proxy' --include='*.py' operon src` finds only the definition — no caller.
  - `missing_requirement` (the "ask the pool, install, re-query" helper) is **not** in the committed `operon/scheduling.py`; it exists only as an uncommitted working-tree addition.
  - `compute_score = min(headroom)` is correct (`operon/scheduling.py:17–19`), so that one sub-claim is verified.
- **Why material:** §10.1 is the report's account of how 6.0.0 actually schedules and verifies work. In the commit, these are library functions with unit tests, not a connected flow. Presenting them in the active voice is the same error as §20: design stated as implementation.
- **Exact fix:** either (a) wire them (import `TreeRegistry` in the service, publish/consume `run/*.json`, add an owner merge path, add the `env_score_query` message and a caller for `choose_proxy`, add `missing_requirement`), or (b) rewrite §10.1 in the conditional/partial voice and add a "wiring gaps" table naming each missing caller. Until then, do not use "owner 通过…取…", "owner 发送 `env_score_query`", or "排序键为…最近成功" in the present tense.

---

## 3. P1 findings

### P1-1 — Route count and route table are both wrong

- **Location:** report L342 ("124 个路由装饰器"), L344–L357 (prefix table), L538 ("guard_api.py（124 路由）").
- **Claim:** 124 route decorators; the table enumerates the API.
- **Evidence:** `python -X utf8 scripts/guard_api.py` → `PASS guard_api (123 declared routes)`. A regex over `operon/control_api.py` for `@app.(get|post|put|patch|delete)` yields 123 routes; `@app.` including the `RequestValidationError` exception handler at `operon/control_api.py:126` yields 124. The table's own numbers sum to 121 (36+16+9+7+5+4+4+4+4+12+18+2). It omits `/capabilities` (1), `/environment` (1), `/openapi.json` (1), `/resources` (1), `/contracts` (1), and it gives `/openapi` 2 although the real key is the single `/openapi.json`. Actual prefixes: `/remotes` 36, `/jobs` 16, `/workflows` 9, `/large-resources` 7, `/workspace` 5, `/libraries` 4, `/routes` 4, `/plugins` 4, `/updates` 4, `/environments` 3, `/operators` 3, `/scripts` 3, `/settings` 2, `/guides` 2, `/engine` 2, `/preferences` 2, `/library` 2, `/route-collections` 2, `/graphs` 2, `/execution` 2, `/service` 2, and one each for `/capabilities`, `/environment`, `/tasks`, `/openapi.json`, `/resources`, `/version`, `/contracts` = 123.
- **Fix:** state 123; correct the table to the 28 prefixes above; change L538 to "123 路由".

### P1-2 — Cluster count mixes scopes

- **Location:** report L435.
- **Claim:** "`operon/cluster/` 16 个模块、约 3,117 行".
- **Evidence:** in the export, `find operon/cluster -maxdepth 1 -name '*.py' | wc -l` → **13** top-level files, **3,117** lines; recursive `find operon/cluster -name '*.py'` → **17** files, **3,629** lines; excluding both `__init__.py` → **15** files, **3,623** lines. The 3,117 is the top-level line count; a 16-file set (13 top-level incl. `__init__.py` + 3 executor modules) is **3,628** lines. The report pairs a 16-file count with the top-level line count.
- **Fix:** "13 个顶层模块 / 3,117 行；另有 `executors/` 4 个文件，全部 17 个 / 3,629 行" (or 15 non-init / 3,623). Do not write 16 / 3,117.

### P1-3 — Operator category remainder is impossible

- **Location:** report L43.
- **Claim:** top 15 categories plus "其余 28 类合计 264".
- **Evidence:** `operator_index.json` has 1,073 operators in 43 categories. The top 15 counts are exactly 944; the remaining 28 sum to **129** (1,073 − 944). The report's 264 would make 1,208. It even contradicts the same table's total of 1,073.
- **Fix:** replace 264 with 129, or drop the remainder row and state "top 15 shown; 28 categories account for the remaining 129".

### P1-4 — "No host-level mutex / multiple trees at once" contradicts the desktop mutex

- **Location:** report L482 and the §10.1 2.4→2.5 table ("单实例 | 机器级租约 | 无；仅 per-sandbox lease").
- **Claim:** several trees under one fixed root can run at once; no host-level mutex.
- **Evidence:** `desktop/Program.cs:70` acquires `new Mutex(true, @"Local\OperonStudio-" + sha256(profileDir.ToUpper())[..24], out var first)` and exits 0 / signals the existing instance when `first` is false. The process-level gate is per profile, and all trees under a fixed root share that profile, so two desktop trees cannot serve the same fixed root concurrently. The host-wide *lease* was removed, but a per-profile single-instance mutex remains. (Two `operon serve` processes with distinct ports were not tested and cannot be asserted.)
- **Fix:** qualify: "host-wide lease removed; desktop keeps a per-profile single-instance mutex (`desktop/Program.cs:70`), so concurrent trees in one fixed root require non-desktop `serve` processes and distinct ports (not verified)". Remove "无主机级互斥" or narrow it to "no machine-wide lease".

### P1-5 — Required 2.5 protocol area is missing

- **Location:** §10.1 (L250–L301), §26.3 (capsule runtime not wired), §29 (protocol freeze list).
- **Gap:** the requested outline includes "sandbox/capsule protocols 2.5". The report explains multi-tree install and a receipt flow, but there is no section explaining the five frozen companions: `CAPSULE-MANIFEST-v1`, `RECEIPT-STATE-v1`, `SLOT-ABI-v1`, `REMOTE-CAPSULE-v1`, `ASSET-MANIFEST-v1`; no slot ABI structure, capsule path validation, asset digests, or remote handoff. §26.3 says the runtime is not wired, but that is a one-line gap, not a technical account.
- **Fix:** add a section (or expand §10.1) with one subsection per protocol: purpose, key fields/state machine, code path that implements it (or "not implemented"), and evidence command. At minimum cover `docs/design/protocols/*.md` and the builders/verifiers in `operon/capsule/` and `operon/environment_store/`.

### P1-6 — `trees.json` has two incompatible schemas/parsers

- **Location:** report L257/L270/L482.
- **Claim:** `trees.json` schema `operon-trees/1`; parser reads `installation.json`, not the directory name.
- **Evidence:** the C# installer writes `"schema": "operon-trees/1"` and derives `tree_fp` from the directory name (`installer/InstallEngine.cs:1641`, `:1662`). The Python `TreeRegistry._load` defaults to `"schema": "trees/1"` (`operon/tree_registry.py:49–50`), computes a full 64-hex fingerprint with a different formula (`compute_tree_fp`, `:33–37`), and publishes at register (`:89`). Neither the installer nor the Python registry knows the other's schema. The report mentions only the C# side and the installation.json parser.
- **Why material:** if the service ever adopts `TreeRegistry`, it cannot read the installer's file. This should be a named gap, not hidden by a single-schema claim.
- **Fix:** state both schemas and formulas, name the adapter/unification as missing, and correct "解析器读 `installation.json`" to "installer derives the fingerprint from the directory name; `TreeRegistry` uses `trees/1`".

---

## 4. P2 findings

1. **Frontend count inconsistent.** L322 and L233 say 116 source files; `find frontend/src -name '*.ts' -o -name '*.tsx' | wc -l` → **117** (68 `.tsx` + 49 `.ts`); §30 L637 already says 117. Fix L322/L233 to 117 (and keep 46 tests — that count is correct under `frontend/src`).
2. **Verification docs scope.** L644 says `docs/verification/` 16; top-level has **16**, recursive **18** because `failure-analysis/` contains two. The number is right for a top-level count but the scope is unstated; say "16 top-level (18 including `failure-analysis/`)".
3. **"13 C# files" is wrong.** L304: `desktop/` has **13 files**, but only **10** are `.cs`; the other three are `OperonStudio.csproj`, `app.manifest`, `operon-desktop.json`. Fix the sentence; the table itself lists all 13 correctly.
4. **CLI list is short.** L457–L463 claims 32 but lists 30 names (missing `bootstrap` and `plan`; `help/guide` counts once). `operon --help` shows both. Add them.
5. **Engine table mixes layers.** L369–L383 says 24 modules but includes `planner (src/web/execution_plan.py)`, which is application code, and counts `__init__.py` in the 24 files. The engine has 23 substantive modules + `__init__.py`. Move `planner` to the application-layer paragraph.
6. **Pool wording overcorrects.** L284 says the pool "只做下载、准入、出池挑选与环境静态组装测试，平时不运行任务". `operon/pool_service.py:78` defines `MultiWorkspaceExecutor`; its docstring says jobs are "executed by that workspace's existing JobService worker contract", i.e. the pool dispatches. Say "does not execute operators itself; dispatches to workspace JobService workers" — the current wording can be read as "never dispatches".
7. **Pool paths are unsubstantiated.** L266 lists `pool/logs/` and `pool/state/` with "池服务写". `grep -rn 'pool/logs\|pool/state' --include='*.py' --include='*.cs' operon src installer desktop` finds no such constants or writers. Either cite the code that creates them or mark the paths as design-only.
8. **Native 106 PASS has no evidence.** L538 claims `tests/native_setup` 106 项 PASS, but no command, log, or output is cited. In this audit `dotnet` tests were not run; the C# files contain 0 `[Fact]`/`[Theory]` (they may use another harness). Treat as unverified until a command/output is attached.
9. **Line-count method differs.** §30 says `operon/` 57,899 lines; `cat | wc -l` over the export gives **57,909**. The report does not state the set or method (`wc -l` counts newlines; a `splitlines` count can differ for files without a trailing newline), so the 10-line gap cannot be reproduced. State the command/method.
10. **`python3` vs `python`.** The §28/§35 commands use `python3`; in this Windows/MSYS audit environment `python3` is absent and `python -X utf8` is required. This is a portability caveat for the evidence commands, not a factual error on Linux; note the interpreter used.
11. **`src/web` count.** L342 says 33 / ~13,000; §30 L637 says 32 / 11,832; actual **32 / 11,832**. Fix L342.

---

## 5. What is already excellent

These parts should survive the rewrite:

- **Operator library scale is exact.** `library/seed/operator_index.json` 1,073; readers 108; 43 categories; status 903 `generated` / 170 `authored`; top 15 categories exactly 277/255/93/60/54/43/25/24/19/17/17/16/16/15/13. The 20 active Python environments are correct once the non-environment `plugins` entry is excluded from the 21-key `environments` map.
- **Operator anatomy is genuinely code-grounded.** §2–§7 explain the v3 static chain, literal declaration + parameter JSON + adjacent Markdown sidecars, lazy registration, reader contract, route templates, and the difference between index and source-directory counts. This is the strongest part of the report and reads like an engineer wrote it, not like a docs scrape.
- **Engine and remote explanations are accurate and specific.** `operon/engine/` really has 24 `.py`; `state.py` 1,979, `coordinator.py` 873, `supervisor.py` 750; `operon/remote/` 11 modules / 4,561 lines; `provision.py` symbols `Shell`, `locate`, `provision`, `_retire_old_servers` exist. The state-machine, lease/fencing, recovery/resume, admission, and transfer-plan explanations are useful.
- **Some numbers were reproduced exactly:** 28 passed for the six named suites (`test_tree_registry`, `test_receipt_chain`, `test_scheduling`, `test_pool_runtime`, `test_plan_contract`, `test_version_consistency`) at the pinned commit; 5,792 `def test_`; 1,070 top-level `tests/test_*.py`; `docs/` 1,379 md; `docs/ops-sop` 52; `docs/releases` 32; `docs/frontend` 9; desktop spec 123 cases (`TC-DSK-010..338`, 123 unique); sandbox spec 107 unique `SBX-` IDs (`SBX-001..125` with gaps).
- **Honest-gap list is a real asset.** §26 correctly says real E2E was not run, capsule runtime is not wired, logs are incomplete, protocol approval is owner attestation not a cryptographic signature, and account-scale numbers were removed. §24 explicitly refuses capacity promises. This is the tone the whole report should keep.
- **Governance section is concrete.** §29 names the gate scripts, the approval/design split, D15/D19/D20, and the version-consistency check; `check_protocol_status.py` and `check_version_consistency.py --strict` really do pass at this commit.

---

## 6. Completeness against the requested outline

| Requested area | Where covered | Verdict |
| --- | --- | --- |
| Operator anatomy | §2–§6 | Good; keep. |
| Graph → plan → execution path | §4, §14 | Good mechanism description; engine table needs layer fix. |
| State / events / artifacts | §15, §23 | Good. |
| Environments / system | §8, §10 | Good; 20 active env correct. |
| Sandbox / capsule protocols 2.5 | §10.1, §26.3, §29 | **Incomplete** (P1-5): only install/tree/receipt fragments; no capsule/slot/asset/remote protocol account. |
| Remote / cluster | §16–§17 | Remote good; cluster count mixes scopes (P1-2). |
| MCP | §18 | Present; 151-tool claim not independently re-run here. |
| Install / upgrade / uninstall | §20 | **Wrong** (P0-2): receipt/uninstaller location, retire, endpoint, uninstall semantics, forget. |
| Config | §21 | Adequate. |
| Capacity | §24 | Honest but thin; no measured capacity data (the report says so). |
| Security / limits | §22, §26 | Good, especially attestation and untested attack surface. |
| Tests | §25, §31 | Mostly good; 28/5,792/1,070/123/107 verified; native 106 unverified. |
| Evidence | §28, §31, §35 | Present; `python3` portability caveat; some claims lack command/output. |
| Roadmap | §27 | **Wrong** (P0-1): 2.5 is committed; 510/96b are not current. |
| Decisions / risks | §29, §32 | Good structure; D15/D19/D20 narrative is coherent, subject to P0-1 baseline. |

---

## 7. Reproduced numbers

All from the clean export of `9cb6cd20d`.

| Item | Report | Measured | Result |
| --- | ---: | ---: | --- |
| operator index entries | 1,073 | 1,073 | OK |
| reader index entries | 108 | 108 | OK |
| operator categories | 43 | 43 | OK |
| status generated/authored | 903 / 170 | 903 / 170 | OK |
| remaining 28 category total | 264 | 129 | **FAIL (P1-3)** |
| active Python environments | 20 | 20 (21 map keys incl. `plugins`) | OK with definition |
| `operon/` Python files | 237 | 237 | OK |
| `operon/` lines | 57,899 | 57,909 (`wc -l`) | method note |
| cluster files/lines | 16 / 3,117 | 13 top-level / 3,117; 17 all / 3,629; 15 non-init / 3,623 | **MIXED (P1-2)** |
| `src/web` files/lines | 33 / ~13,000 | 32 / 11,832 | **FAIL (P2)** |
| frontend source files | 116 | 117 | **FAIL (P2-1)**; §30 correct |
| frontend tests | 46 | 46 | OK |
| `/api/v1` routes | 124 | 123 | **FAIL (P1-1)** |
| CLI subcommands | 32 incl. `tree` | 32, no `tree` | **FAIL (P0-3)** |
| desktop C# files | 13 | 10 `.cs` / 13 files | **FAIL (P2-3)** |
| docs md total | 1,379 | 1,379 | OK |
| docs/verification | 16 | 16 top-level / 18 recursive | **SCOPE (P2-2)** |
| `tests/` top-level files | 1,070 | 1,070 | OK |
| `def test_` | 5,792 | 5,792 | OK |
| six-suite pytest | 28 passed | 28 passed | OK |
| desktop spec cases | 123 | 123 | OK |
| sandbox spec cases | 107 | 107 | OK |

---

## 8. Commands run (exact)

```bash
# clean committed tree
rm -rf /tmp/op9cb && mkdir -p /tmp/op9cb
git archive 9cb6cd20d | tar -x -C /tmp/op9cb

# gates
python -X utf8 scripts/check_protocol_status.py          # PASS protocol status 2.5
python -X utf8 scripts/check_version_consistency.py --strict
                                                         # version 6.0.0 / protocols 2.5
python -X utf8 scripts/guard_api.py                      # PASS guard_api (123 declared routes)

# tests at the commit
python -X utf8 -m pytest tests/test_tree_registry.py tests/test_receipt_chain.py \
  tests/test_scheduling.py tests/test_pool_runtime.py \
  tests/test_plan_contract.py tests/test_version_consistency.py -q
                                                         # 28 passed

# CLI
python -X utf8 -m operon --help                          # 32 subcommands, no tree
python -X utf8 -m operon tree --help                     # exit 2

# counts
find operon -name '*.py' | wc -l                         # 237
find operon -name '*.py' -print0 | xargs -0 cat | wc -l  # 57909
find operon/cluster -maxdepth 1 -name '*.py' | wc -l     # 13
find operon/cluster -maxdepth 1 -name '*.py' -print0 | xargs -0 cat | wc -l  # 3117
find operon/cluster -name '*.py' | wc -l                 # 17
find operon/cluster -name '*.py' -print0 | xargs -0 cat | wc -l  # 3629
find src/web -maxdepth 1 -name '*.py' | wc -l            # 32
find frontend/src -name '*.ts' -o -name '*.tsx' | wc -l   # 117
find docs/verification -maxdepth 1 -name '*.md' | wc -l  # 16
find docs/verification -name '*.md' | wc -l              # 18 (incl. failure-analysis/)
find tests -maxdepth 1 -name 'test_*.py' | wc -l         # 1070
grep -rhE '^\s*def test_' tests | wc -l                  # 5792

# JSON counts
python -X utf8 - <<'PY'
import json, collections
d=json.load(open('library/seed/operator_index.json'))
ops=d['operators']
print(len(ops), len(json.load(open('library/seed/reader_index.json'))))
c=collections.Counter(o.get('category') for o in ops)
print(len(c), c.most_common(15), sum(c.values())-sum(v for _,v in c.most_common(15)))
PY
```

Source inspection used `sed -n`/`grep -n` on `installer/InstallEngine.cs`, `desktop/Program.cs`, `operon/control_api.py`, `operon/cli.py`, `operon/tree_registry.py`, `operon/scheduling.py`, `operon/capsule/receipt.py`, `operon/pool_service.py`.

---

## 9. Limits of this audit

- **Native tests were not run.** `tests/native_setup` is C#/dotnet and has no `[Fact]`/`[Theory]` in the three files; the "106 项 PASS" claim remains unverified.
- **Full pytest was not run.** The report itself says it needs network dependencies; the six named suites were run instead and reproduced 28 passed.
- **E2E was not run.** The report already marks it `not_run`; this audit agrees that it is not evidence.
- **MCP 151 tools, `library/seed` source-file counts (1,079/1,079/1,238), and 79 route templates** were not re-derived in this pass; they are plausible and consistent with the operator-library sections, but the next audit should re-run them to close the "every number" requirement.
- **No source or report files were modified.** This audit file is the only deliverable; nothing was staged or committed.
- **Working-tree caveat:** `operon/scheduling.py` and `tests/test_scheduling.py` were modified in the checkout during the audit (uncommitted `missing_requirement` addition). All conclusions above are from `git archive 9cb6cd20d`, not from those edits.

---

## 10. Required changes before a PASS

1. Fix P0-1–P0-4: correct the baseline and 2.5 status; rewrite §10.1/§20 to committed installer/runtime behaviour or implement the missing pieces; remove `operon tree`; stop presenting unimported helpers as live flow.
2. Fix P1-1–P1-6: routes, cluster, category remainder, single-instance nuance, 2.5 protocol completeness, `trees.json` schema divergence.
3. Fix P2s, or mark each as an explicit, sourced limitation.
4. Re-run the counts and the six-suite/guard/protocol commands against the corrected commit and paste the outputs into §31.
5. Re-audit the changed sections; the operator-library chapters can be retained largely as-is.

A corrected report can pass. The present one cannot: its most consequential 2.5 section is a design description attached to a commit where key parts of that design are absent or different.
