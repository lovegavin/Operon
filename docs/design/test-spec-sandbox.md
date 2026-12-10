# Sandbox and Capsule Runtime Test Specification

> 派生来源：docs/OPERON_TECH_REPORT.md §4–§7（信道/胶囊/执行器/回执）。
> 规范优先级：协议 > 设计主体 > 本测试规范 > 技术报告。

| Field | Value |
| --- | --- |
| Status | Draft for design review; specification only, no results |
| Target | Operon 6.0.0 sandbox, capsule, asset store and remote handoff |
| Date | 2026-12-10 |
| Design input | `docs/design/sandbox-capsule.md` (revision 2.5, frozen; cite section titles, line counts drift) |
| Protocol inputs | `docs/design/protocols/CAPSULE-MANIFEST-v1.md`, `RECEIPT-STATE-v1.md`, `SLOT-ABI-v1.md`, `REMOTE-CAPSULE-v1.md`, `ASSET-MANIFEST-v1.md` |
| Review inputs | `docs/coverage/arch-review-{adversary,impl,protocol}-v21-2026-12-10.md` |

This document specifies how the sandbox and capsule runtime is tested. It does not
record a test run, does not claim coverage, and does not approve any milestone.
Every case below is a requirement on a future run and traces to a normative
protocol section or to a concrete code path in this checkout.

## 0. Reading conventions

### 0.1 References and shorthand

| Shorthand | Source | Status in this checkout |
| --- | --- | --- |
| `design` | `docs/design/sandbox-capsule.md` | Revision 2.5, frozen as M0; read it there, do not edit here |
| `CAPSULE` | `docs/design/protocols/CAPSULE-MANIFEST-v1.md` | Frozen at 2.5 (owner sign-off 2026-12-10) |
| `RECEIPT` | `docs/design/protocols/RECEIPT-STATE-v1.md` | Frozen at 2.5 (owner sign-off 2026-12-10) |
| `SLOT` | `docs/design/protocols/SLOT-ABI-v1.md` | Frozen at 2.5 (owner sign-off 2026-12-10) |
| `REMOTE` | `docs/design/protocols/REMOTE-CAPSULE-v1.md` | Frozen at 2.5 (owner sign-off 2026-12-10) |
| `ASSET` | `docs/design/protocols/ASSET-MANIFEST-v1.md` | Frozen at 2.5 (owner sign-off 2026-12-10) |
| `CF-n` | `design` section 17 | CF-1..CF-22, one catalogue, no review-only criteria |

A section reference such as `CAPSULE 5` means section 5 of that protocol
document. A reference such as `operon/remote/transfers.py:197-263` means the
cited lines in this checkout and is used to anchor a test to real behaviour or
to prove that the seam does not exist yet.

### 0.2 Keywords and field tokens

`MUST`, `MUST NOT`, `SHOULD` are used as in RFC 2119 and are copied from the
normative frozen protocol (2.5)s, not invented here. `Layer` is exactly one of
`unit`, `component`, `integration`, `system`, `fault`, `security`, `perf`,
`cross-platform`. `fault` means deliberate process death, disconnect, disk
exhaustion or clock movement; `security` means an adversary controls bytes,
names, identity metadata or the returned capsule.

A case row is `ID | capability | layer | preconditions | steps | expected
result | evidence | traceability | automation target`, with the fields in that
order and no embedded pipe characters. `new` in the target field means no
automation exists and the case must be implemented; existing targets name a
real file.

### 0.3 What this specification is not

It does not define a second protocol. Where the frozen design (2.5) and a frozen protocol
(2.5) disagree, the protocol is the traceability source and the case
expects the protocol; the disagreement itself is recorded in section 8 so
the reviewer can resolve it rather than have the test encode a guess.

## 1. Scope, layers and invariants

### 1.1 In scope

- Local capsule construction, identity, verification, step execution, receipt,
  lease, resume and cancel.
- Input migration, operator slicing, SDK slice closure, environment locks and
  interpreter pinning.
- Asset-store manifest verification, materialisation, read-only checks and
  hygiene, including `.pth` injection.
- Remote handshake, accept token, reservation, adaptive transfer, extraction,
  return verification, cancel and required-asset negotiation.
- Install, upgrade, uninstall, GC and quota/ENOSPC behaviour on a host that
  holds a capsule or an environment lease.
- Capability parity across UI, HTTP, MCP and CLI for sandbox and asset entries.
- Cross-platform behaviour on Windows 11, Ubuntu 24.04 and macOS 14 (arm64)
  where the platform matrix says a step is servable.

Out of scope: correctness of biological operators, the compute scheduler API
(`operon/pool_service.py` and the `/api/pool` endpoints), L2/L3 OS isolation
mechanisms, and any protocol not listed in 0.1.

Not out of scope (2.5, D20): the pool as a **service of the fixed root**. Its read-only surface —
`<fixed root>/pool/state/<env>.json` and `<fixed root>/pool/logs/`, both visible to every tree — and
the rule that the pool admits, downloads and queues but **never executes tasks** are cross-tree
contracts, so they are covered by SBX-128..130 (`design` §4 layout, §7.4, §13.1). Only the
scheduling policy behind `/api/pool` stays excluded.

### 1.2 Layers

| Layer | Question answered | Invariant protected | Failure contained by |
| --- | --- | --- | --- |
| unit | Does one pure rule hold for every input class | identity, fidelity | in-process assertion, no filesystem |
| component | Does one seam honour its contract with real files and processes | fidelity, portability | temporary roots, fake clock, one seam |
| integration | Do build, verify, execute and receipt agree end to end | identity, resumability | local workspace, real interpreter |
| system | Does install, upgrade, uninstall, GC and quota behave as a product | resumability, fidelity | disposable APP_ROOT and workspace |
| fault-injection | Is a killed or disconnected run still explainable and resumable | resumability | kill points, process reaper |
| security | Does an adversary controlling bytes or identity get rejected before effect | identity, isolation | hostile fixtures, fake mirror, fake peer |
| performance | Are transfer, extraction, startup and GC within budget | fidelity, portability | shaped link, fixed host class |
| cross-platform | Does the same plan digest and semantics hold on each OS | portability, identity | three-OS matrix, path corpus |

### 1.3 Invariants

- I1 identity: `plan_sha256` is a stable digest of the plan tree and is never
  stored inside the capsule; control-tree mutation does not change it; any
  change to executable content changes it (CAPSULE 2, 3, 4).
- I2 isolation: capsule code cannot reach the application tree, cannot write
  read-only inputs, params, operators or SDK, and cannot import the engine
  (SLOT 1, 2, 4).
- I3 resumability: a committed external effect is never repeated, an
  unverified output is never presented as success, and a truncated receipt is
  detected before it is used as an oracle (RECEIPT 3, 6).
- I4 fidelity: the bytes executed are the bytes verified for operators, params,
  inputs, environment lock and interpreter (CAPSULE 4, design 7 and 11).
- I5 portability: a capsule that is servable under the compatibility matrix
  produces the same plan digest and step semantics on each supported platform
  (design 18, SLOT 6).

### 1.4 Independence rules for every case

Fixtures are immutable and content-addressed. No case reads the real user
workspace, the real asset store or the public network. Time, transfer rate,
free space and process death are injected through seams, never by sleeping on a
real clock. A case that cannot run on a platform is reported as `not_run` with
the platform token and is not counted as green.

## 2. Capability inventory

Capability IDs are stable. Adding a case to an existing capability does not
renumber it. A capability whose seam is absent is still testable from its
frozen protocol (2.5); the seam column proves what the implementation must grow.

SBX-126..130 were added under the 2.5 design (D19/D20): C-SBX-29 is the owner-side receipt view and
C-SBX-30 is pool visibility plus the admission-only rule. They raise the row count from 107 to 112;
no earlier ID is renumbered or removed.

| ID | Capability | Invariant | Normative source | Implementation seam | Cases |
| --- | --- | --- | --- | --- | --- |
| C-SBX-01 | Capsule build and plan tree | I1 | CAPSULE 1, 7; design 6 | **planned M2**; nearest current code `operon/remote/provision.py:96-104` (archive writer, not a capsule builder) | SBX-001..003 |
| C-SBX-02 | Identity record and five digests | I1 | CAPSULE 2, 3, 4 | **planned M2**; `operon/library_pins.py:11` is library-only | SBX-004..006 |
| C-SBX-03 | CAPSULE-PATH-v1 reject matrix | I1, I2 | CAPSULE 5; design 7 | `operon/environment_store/builders.py:50-160`, `verification.py:17-28,86-133` | SBX-007..012 |
| C-SBX-04 | Canonical encoding and digest determinism | I1 | CAPSULE 6, 8 | no JCS or manifest digest code | SBX-013..015 |
| C-SBX-05 | Input migration | I1, I4 | design 8 | `operon/storage/inputs.py:130-149` | SBX-016..019 |
| C-SBX-06 | Operator slicing and platform declarations | I4, I5 | design 9; SLOT 6 | `library/seed/src/task/step/steps/acf.py:6-8`; no `platforms.json` in tree | SBX-020..022 |
| C-SBX-07 | SDK slice closure (slot-owned) | I2, I5 | SLOT 5; design 11 | **planned M2** (`scripts/build_sdk_slice.py` absent); `operon/runtime_bootstrap.py:3,22-23` | SBX-023..025 |
| C-SBX-08 | Environment lock and interpreter pinning | I4, I5 | design 10 | `operon/environment_store/service.py:88-186`, `verification.py:86-133` | SBX-026..028 |
| C-SBX-09 | Asset manifest, signature, rotation, revocation, read-only, `.pth` | I1, I2 | ASSET 2, 3, 4, 5 | no Ed25519 store; `src/web/api.py:410-426` is unsigned upload | SBX-029..033 |
| C-SBX-10 | Local step execution and STEP-IO-v1 | I2, I4 | SLOT 1, 2, 3, 4 | `operon/environments.py:628-700`, `operon/isolation.py:17-43`, `operon/env_worker.py`, `operon/isolated_worker.py` | SBX-034..039 |
| C-SBX-11 | Receipt, lease, fencing and takeover | I1, I3 | RECEIPT 2, 3, 4, 5 | no capsule receipt or fencing code | SBX-040..044 |
| C-SBX-12 | Resume after kill at every transition | I3 | RECEIPT 6; design 12 | no capsule resume; `service.py:187-206` is environment-level only | SBX-045..050 |
| C-SBX-13 | Cancel at every state | I3 | RECEIPT 5; REMOTE 6; design 12 | `operon/environments.py:581-601` kills a worker but has no capsule state | SBX-051..054 |
| C-SBX-14 | Remote accept, token and reservation | I1, I3 | REMOTE 2, 9 | `operon/remote/client.py:103-149` handshake only; no `capsule.accept` | SBX-055..058 |
| C-SBX-15 | Adaptive transfer | I4, I5 | REMOTE 1, 3 | `operon/remote/transfers.py:116-300`; no lane planner or probe | SBX-059..063 |
| C-SBX-16 | Extraction limits and path matrix | I2 | REMOTE 4; CAPSULE 5 | `builders.py:50-160`, `tests/test_archive_extraction.py:28-46` | SBX-064..068 |
| C-SBX-17 | Return verification and trust | I1, I2 | REMOTE 5; CAPSULE 3, 4 | no return verifier; `operon/exchange.py:50,68` only compares stat signatures | SBX-069..071 |
| C-SBX-18 | Required assets and `needs_assets` | I4 | REMOTE 7 | `operon/environment_install.py:267-283` is an environment gate only | SBX-072..073 |
| C-SBX-19 | Compatibility matrix rows | I1, I5 | design 18; REMOTE 8 | `operon/remote/client.py:126-141` raises `handshake_incompatible` on protocol or capability mismatch and `stale_build` on build mismatch | SBX-074..078 |
| C-SBX-20 | Install, upgrade, uninstall and GC with a live lease | I3 | design 4, 14; ASSET 5 | `operon/installation.py:38-94` defines layout roots only (no version switch exists yet), `service.py:259-268`, `environment_install.py:1707` | SBX-079..081 |
| C-SBX-21 | Capability registry parity | I5 | design 16 | no registry; `operon/cli.py:179-216`, `operon/mcp_server.py`, `src/web/*_api.py` | SBX-082..084 |
| C-SBX-22 | Quota and ENOSPC | I3 | design 10, 17; ASSET 5 | `transfers.py:162-195`, `environment_install.py:910,1109` | SBX-085..087 |
| C-SBX-23 | Receipt anchoring and truncation detection | I1, I3 | RECEIPT 3, 4, 6 | no anchor writer | SBX-088..090 |
| C-SBX-24 | Resource link/mode and >=5GB assets | I4, I5 | ASSET 3; design 9 | `operon/environment_install.py:267-283` (environment gate only, no link model) | SBX-091..094, SBX-125 |
| C-SBX-25 | Deploy from scratch and layout | I1, I5 | design 4-5, 19 | `operon/installation.py:38-94` (layout roots only) | SBX-100..101 |
| C-SBX-26 | 20-remote / 11-local environment matrix | I3, I4 | design 10; REMOTE 2 | design §10 resource catalogue, `environment_install.py:910,1109` | SBX-110..114 |
| C-SBX-27 | Sandbox init through the platform API | I1, I5 | design 5.2; CAPSULE 3 | no sandbox init route; `operon/control_api.py:265-291` | SBX-113..114 |
| C-SBX-28 | Asset store security: signed manifest, tamper, uv ban | I1, I2 | ASSET 2, 4; CF-21, CF-22 | no Ed25519 store; `src/web/api.py:410-426` | SBX-123..124 |
| C-SBX-29 | Owner-side signed receipt view (`origin`, `receipt_delta`, resync) | I1, I3 | RECEIPT 4.1; design §13.1; D20 | `operon/capsule/receipt.py` `owner_merge` — module and unit tests exist, no runtime caller (`grep -rn 'owner_merge' --include='*.py' operon src` finds only the module) | SBX-126..127 |
| C-SBX-30 | Pool read-only visibility and admission-only rule | I5 | design §4 layout, §7.4, §13.1; D20 | no writer of `pool/state/<env>.json` or `pool/logs/` exists in the checkout; `operon/pool_service.py` is the excluded compute scheduler | SBX-128..130 |


## 3. Test cases

The case grammar is fixed by section 0.2. Each block below repeats the header
and then one row per case. An expected result names a protocol error code in
backticks only where a frozen protocol (2.5) enumerates that code; otherwise the
expectation is the observable refusal plus the field or file that must be
named. The evidence column names artifacts a run must keep, not artifacts this
document claims exist.

### C-SBX-01 Capsule build and plan tree (SBX-001..003)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-001 | C-SBX-01 | component | graph with two operators, one params file and one file input | build capsule; enumerate the plan view; recompute plan digest | plan tree is exactly manifest.json, graph.json, operators/, params/, inputs/ and environment.lock.json; each entry appears once; no sdk/ in the capsule; runs/ and .operon/ are not in the plan view | manifest.json; sorted path listing; plan_sha256 | CAPSULE 1, 7; design 6 | new
SBX-002 | C-SBX-01 | unit | manifest.json from SBX-001 with capsule_id and content_sha256 added | rebuild capsule | build fails with a manifest validation error naming the self-referential field; no capsule directory is published | build diagnostic; proof the output directory is absent | CAPSULE 7; design 6 | new
SBX-003 | C-SBX-01 | cross-platform | same graph and bytes built on Windows 11 and Ubuntu 24.04 | build on both hosts; compare digests, modes and mtimes | plan_sha256 is equal on both hosts; modes are only 0644 or 0755; mtimes do not affect the digest; archive_sha256 is recorded as transport identity only | two manifest.json files; plan_sha256; archive_sha256 | CAPSULE 2, 6, 8 V1; operon/remote/provision.py:96-104 | new

### C-SBX-02 Identity record and five digests (SBX-004..006)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-004 | C-SBX-02 | component | capsule from SBX-001 opened in a workspace | locate the identity record; search the capsule tree for identity or expected digests | identity.json is at <workspace>/.studio/capsules/<capsule_id>/identity.json and carries schema, capsule_id, plan_sha256, archive_sha256, size and trust; the capsule itself contains no identity.json and no expected digest file | identity.json; find output over the capsule | CAPSULE 3; design 7 | new
SBX-005 | C-SBX-02 | unit | built capsule copy | append one receipt line and one control.json entry; recompute all digests | plan_sha256 is unchanged; control-tree mutation is visible in content_sha256 or tree_sha256 but does not invalidate identity | before and after digest values; events.log append | CAPSULE 2, 3 | new
SBX-006 | C-SBX-02 | security | capsule from SBX-001; one operator source and its manifest-declared sha256 modified together | start a local run | pre-execution verification fails with `capsule_identity_mismatch`; no step process starts; no succeeded line is written | receipt events.log; process list; error record | CAPSULE 4; CF-13; design 7 | new

### C-SBX-03 CAPSULE-PATH-v1 reject matrix (SBX-007..012)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-007 | C-SBX-03 | unit | archive builder and extractor fixture | attempt each name: `../x`, `a/../../b`, `/etc/passwd`, `C:\x`, `C:x`, `\\server\share`, `\\?\C:\x`, `a/./b`, `a//b`, empty component | every name is rejected with `capsule_path_rejected` before any destination file exists; the destination tree is empty | rejection record per name; empty destination listing | CAPSULE 5; operon/environment_store/builders.py:57 | new
SBX-008 | C-SBX-03 | unit | two files whose names are the NFC and NFD spellings of the same text | build a capsule from both | names are normalized to NFC; the pair is a duplicate and is rejected with `capsule_path_rejected`; a capsule holding only the NFC name digests identically to its NFC twin | digest of both builds; rejection record | CAPSULE 5, 8 V3 | new
SBX-009 | C-SBX-03 | unit | entries `A.txt` and `a.txt` in one archive | build and extract on Windows and Linux | both hosts reject the archive with `capsule_path_rejected`; no case-insensitive host silently overwrites one entry | rejection record from each host; destination listing | CAPSULE 5, 8 V2 | new
SBX-010 | C-SBX-03 | unit | names `CON`, `con.txt`, `NUL`, `COM1`, `LPT9`, `x.`, `x ` and `a:b` | attempt each name | each is rejected with `capsule_path_rejected`; an alternate data stream name is never materialized | rejection record per name | CAPSULE 5 | new
SBX-011 | C-SBX-03 | security | relative symlink, Windows junction, hardlink pair, FIFO and block-device entry in one archive | extract with the capsule extractor | each entry class is rejected before materialization; no link, device node or reparse point is created | extraction record; destination inode listing | CAPSULE 5; builders.py:110-111,147-152; verification.py:96-123 | new
SBX-012 | C-SBX-03 | security | archive with a PAX long name resolving to `a/../../b`; a duplicate entry `x`; a 241-byte component | extract with the capsule extractor | each archive is rejected with a distinct reason; a duplicate normalized name is never silently overwritten; the existing overwrite expectation at tests/test_archive_extraction.py:38-46 is replaced | rejection record per archive; destination listing | CAPSULE 5; CF-17 | new

### C-SBX-04 Canonical encoding and digest determinism (SBX-013..015)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-013 | C-SBX-04 | unit | manifest JSON text `{"a":1,"a":2}` | parse and verify the manifest | parsing fails with `manifest_duplicate_key` before any signature check or URL use | parser error; request count on the fake mirror is zero | CAPSULE 6 | new
SBX-014 | C-SBX-04 | cross-platform | vector V1 fixture from tests/fixtures/protocols/ | compute plan_sha256 with the Python verifier and an independent Node implementation | both implementations equal the committed golden digest on Windows and Linux; digest covers path, type, mode and content sha256 in byte order | golden file; two computed digests | CAPSULE 6, 8 | new
SBX-015 | C-SBX-04 | unit | files declared with modes 0777, 04755 and 0600 | build capsule; inspect materialized modes | non-executable files become 0644; declared executable files become 0755; setuid, setgid and sticky bits are stripped and never materialized | manifest mode fields; stat output | CAPSULE 5, 6 | new

### C-SBX-05 Input migration (SBX-016..019)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-016 | C-SBX-05 | component | file input; capsule built from it | rewrite the input with different bytes of the same size and mtime; start the step | inputs.json carries sha256; the rewrite is detected as a mismatch before step execution; capsule identity changes when input bytes change | inputs.json; mismatch error; digest before and after | design 8; operon/storage/inputs.py:143-145 shows the current size and mtime check | new
SBX-017 | C-SBX-05 | component | directory input containing a relative symlink | migrate the directory; build twice | the symlink is resolved to its target content during migration; the plan tree contains only regular files and directories; the two builds have equal plan_sha256 | inputs.json; plan_sha256 twice; path listing | design 8; CAPSULE 5 | new
SBX-018 | C-SBX-05 | unit | input path outside the declared input root | migrate inputs | migration is rejected before any copy; the error names the input and the root; no capsule is published | rejection record; output directory absent | design 8 | new
SBX-019 | C-SBX-05 | component | graph whose second step consumes the first step output artifact | migrate inputs; execute both steps | the upstream artifact is not copied into inputs/; the second step receives it through the context or Reader path; the manifest records the upstream reference and not the bytes | inputs/ listing; manifest step entry; step result | design 8 | new

### C-SBX-06 Operator slicing and platform declarations (SBX-020..022)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-020 | C-SBX-06 | unit | operator that imports two sibling modules and one sidecar file | build capsule; inspect operators/ | plan tree holds the transitive import closure, the sidecar and exactly the params of used steps; an unused operator package is absent; the entry-point path is preserved | operators/ listing; sha256 per file | design 9; library/seed/src/task/step/steps/acf.py:6-8 | new
SBX-021 | C-SBX-06 | integration | operator declaring only `linux-x64`; host is Windows | start the step on Windows | `unsupported_platform` is raised before environment materialization and before any step process; no output directory; the step is not silently skipped | error record; absent output; process list | design 9; SLOT 6; operon/environment_install.py:267-283 | new
SBX-022 | C-SBX-06 | unit | ELF binary added under operators/pkg/bin with no platform declaration | build capsule | build refuses with a diagnostic naming the undeclared binary; no capsule is published | build diagnostic; absent output directory | design 9; review S-05 | new

### C-SBX-07 SDK slice closure (SBX-023..025)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-023 | C-SBX-07 | component | built slot sdk slice at `slots/<slot_abi>/<slot_version>/sdk/` | run `python -I -c "import sdk_closure_check"` in a clean environment with no application checkout | command exits 0; the slot `sdk/manifest.json` lists `slot_abi`, `slot_version`, `sdk_tree_sha256` and every file sha256; no application path appears in sys.path | command output; slot `sdk/manifest.json` | SLOT 5 (slot-owned SDK); `operon/runtime_bootstrap.py:3,22-23` | new
SBX-024 | C-SBX-07 | security | operator that imports `src.web.service` | execute the step | `slot_abi_violation` is raised; a failed receipt line is written; the step exits nonzero and commits no output | receipt line; stderr; output directory | SLOT 2 | new
SBX-025 | C-SBX-07 | integration | slot built from a complete closure, and a capsule requiring a slot whose closure file is missing | rename the application checkout; run both | the complete capsule runs against the matching slot; the incomplete slot fails the release build with `sdk_slice_incomplete`; a capsule whose `required_sdk_sha256` has no matching slot fails `needs_slot` and never falls back to another SDK | run log; build error; sys.path dump | SLOT 1, 5 (slot-owned); design 11 | new

### C-SBX-08 Environment lock and interpreter pinning (SBX-026..028)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-026 | C-SBX-08 | unit | environment.lock.json missing the wheel sha256 of one dependency | start the step | execution refuses before materialization and names the incomplete field; no environment directory is created | error record; absent environment directory | design 10; operon/environment_store/service.py:88-186 | new
SBX-027 | C-SBX-08 | integration | lock pins interpreter sha256 A; materialized interpreter has sha256 B | start the step | execution refuses and names both digests; no step process starts | error record; interpreter digest; process list | design 10; ASSET 3 | new
SBX-028 | C-SBX-08 | security | prepared environment used by a step | step code attempts to write into the environment prefix | the write is denied by mode or ACL; the inventory digest after the step equals the digest before; the attempt is recorded | denial record; two inventory digests | design 10; operon/environment_store/verification.py:86-133 | new

### C-SBX-09 Asset manifest, signature, rotation, revocation and read-only (SBX-029..033)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-029 | C-SBX-09 | security | signed asset manifest with one byte changed in the payload | verify and attempt to materialize | `manifest_signature_invalid`; no URL is fetched and no entry is materialized | error; fake mirror request count is zero | ASSET 2; CF-18 | new
SBX-030 | C-SBX-09 | unit | keys.json holding an old and a new key; manifests signed by each; one manifest signed by an unknown key; revoked_keys names the old key | verify all three manifests | both known keys verify while valid; unknown or revoked key fails `manifest_key_unknown` | verification record per manifest; keys.json | ASSET 2 | new
SBX-031 | C-SBX-09 | security | valid old manifest with seq below floor.json; expired manifest | request each manifest | `manifest_stale` for the replayed manifest; `manifest_expired` for the expired one; both fail before any URL use | error codes; request count on the fake mirror | ASSET 2, 5; CF-18 | new
SBX-032 | C-SBX-09 | security | interpreter asset containing site-packages/sitecustomize.py and an undeclared top-level .pth that imports socket | verify and prepare the asset | `asset_untrusted_content` is fatal before the environment is used; no step process starts | error; extracted tree listing; process list | ASSET 4 | new
SBX-033 | C-SBX-09 | security | materialized dependency-set with recorded bundle sha256 | attempt a write; modify one file | the write fails with `asset_readonly`; the modified tree fails `asset_sha_mismatch`; the lock still names the bundle sha | error codes; file digest before and after | ASSET 3, 4 | new

### C-SBX-10 Local step execution and STEP-IO-v1 (SBX-034..039)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-034 | C-SBX-10 | component | request.json shaped like operon/environments.py:666-700 writes it; library operator | run `python -m operon.env_worker <dir>` | result.json conforms to the STEP-IO-v1 result form: schema, status, outputs, error; exit code 0 on success and nonzero on failure | request.json; result.json; exit code | SLOT 3; operon/env_worker.py:147-202 | new
SBX-035 | C-SBX-10 | component | descriptor and operation request shaped like operon/isolation.py:17-43 writes it | run `python -m operon.isolated_worker <dir>` | result conforms to STEP-IO-v1; the marker line carries the work directory; the step subprocess has no application import | request; result; stderr marker; sys.modules snapshot | SLOT 3; operon/isolated_worker.py:24-97 | new
SBX-036 | C-SBX-10 | integration | one operator executable through both bridges | run the operator through env_worker and through isolated_worker | output sha256 values are equal and both memory_out values validate against the memory schema; the divergence list is empty or exactly the documented retired list | two result.json files; two output digests | SLOT 3, 7 | new
SBX-037 | C-SBX-10 | security | operator attempts to write params/, inputs/, operators/ and the slot sdk/, and to drop sitecustomize.py or a .pth into the environment prefix | execute step 1 and then step 2 | every write is denied by mode or ACL; the post-step plan hash is unchanged; step 2 refuses a mutated prefix and does not run modified code | denial records; plan hash before and after; step 2 receipt | SLOT 4; CF-19 | new
SBX-038 | C-SBX-10 | security | operator imports operon.environments and src.task.step.base | execute the step | `slot_abi_violation` names the first disallowed absolute import; a failed receipt line is written | receipt line; stderr | SLOT 2 | new
SBX-039 | C-SBX-10 | integration | operator records os.environ and sys.path at step start | execute the step | PYTHONPATH holds only the slot runtime, the slot sdk and environment site-packages; the application root is absent; PYTHONNOUSERSITE is 1; the current directory is a step work directory | recorded environment; sys.path; cwd | SLOT 1; operon/environments.py:628-640 currently prepends code_root and is the known gap | new

### C-SBX-11 Receipt, lease, fencing and takeover (SBX-040..044)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-040 | C-SBX-11 | unit | executor tree E runs a sandbox whose `origin` is owner tree O; three step events already appended by E | verify the chain on E; recompute one line after changing `origin`; then after changing `executor` | `seq` starts at 1 and is contiguous; each `sha256` equals the RECEIPT 2 formula over the line minus `sha256` plus `prev_sha256`; every line carries `origin=O.tree_fp`, `executor=E.tree_fp`, `executor_tree_fp=E.tree_fp` and a non-empty `signature`; changing `origin` or `executor` breaks verification at that line and nowhere earlier | `events.log`; per-line computed sha256; `origin`/`executor`/`signature` per line | RECEIPT 2, 4.1; design §13.1 step 3 | `tests/test_receipt_chain.py::test_executor_signs_and_owner_verifies` |
SBX-041 | C-SBX-11 | security | per-sandbox lease held by E at epoch 1 (`lease.json` carries `executor_tree_fp=E.tree_fp`, never a machine token); takeover raises the epoch to 2; the epoch-1 writer appends | attempt the old append; list the lease files of the other sandboxes on the same host | `receipt_epoch_conflict`; zero bytes appended; `anchor.json` head unchanged; the leases of the other sandboxes are untouched (a lease is per sandbox, not per machine) | error; byte count; `anchor.json`; the other `lease.json` files | RECEIPT 5; CF-16; design §7.2, §14 D19 | new |
SBX-042 | C-SBX-11 | security | old holder keeps running after the epoch bump | old holder appends; a reader parses | the reader rejects the stale line with `receipt_stale_epoch`; the new holder appends at epoch 2; no line mixes holder ids | reader error; per-line epoch and holder | RECEIPT 5; CF-16 | new |
SBX-043 | C-SBX-11 | security | two executors accept the same capsule with the same epoch and the same accept token; both were told `executor_tree_fp=E` | both attempt to append; then the owner tree O tries to read `events.log` | exactly one executor acquires the lease; the loser writes nothing; `seq` is never interleaved or duplicated; O's read fails with `receipt_reader_not_executor`, so the owner must consume `receipt_delta` instead | two logs; lease owner; seq listing; reader error | RECEIPT 4.1, 5; CF-16, CF-22; design §13.1 step 3 | `tests/test_receipt_chain.py::test_only_the_executor_reads_its_receipt_file` |
SBX-044 | C-SBX-11 | security | valid receipt chain copied from a different capsule; no anchor for this capsule; plus a chain whose line was signed by a key absent from `trees.json` | resume this capsule; then merge the copied/forged stream as the owner | `receipt_unauthenticated` at resume, and `receipt_signature_invalid` (or `receipt_unknown_executor` when the key is simply absent) when the copied or forged line is merged; resume refuses; no copied step is treated as succeeded | errors; unaffected output tree; `trees.json` keys | RECEIPT 3, 6; CF-14 | `tests/test_receipt_chain.py::test_tampered_event_fails_closed`, `::test_unknown_executor_fails_closed` |

**2.5 scope of this block (D20).** The five rows above are **executor-local**: the receipt
file is written and read only by the tree that executes the sandbox (`executor`), and the owner
tree never opens it across the network — the module enforces that with
`receipt_reader_not_executor` (`operon/capsule/receipt.py:124` `read_executor_receipts`). The lease
is **per sandbox**, not machine-wide (`lease.json` carries `executor_tree_fp`), which is why two
trees run two sandboxes concurrently with no machine-level single-instance rule.

The owner side is C-SBX-29 (SBX-126..127): the owner applies the signed `receipt_delta` sent by the executor's network manager, verifies the signature against the executor
key published in `trees.json`, keeps only `origin == owner.tree_fp`, and never opens the executor's
file (`operon/capsule/receipt.py` `owner_merge`). The real nodes are in
`tests/test_receipt_chain.py` — five tests, including
`::test_executor_signs_and_owner_verifies`,
`::test_owner_merges_signed_stream_and_ignores_foreign_origin` (`:67`),
`::test_only_the_executor_reads_its_receipt_file`,
`::test_unknown_executor_fails_closed`,
`::test_executor_signs_and_owner_verifies` and `::test_tampered_event_fails_closed`. TC-DSK-075
covers the two-tree half (origin filtering across two trees on one fixed root).

### C-SBX-12 Resume after kill at every transition (SBX-045..050)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-045 | C-SBX-12 | fault-injection | kill point after dispatched and before started | kill; resume | the step is dispatched once more with attempt incremented; no external effect is duplicated | receipt around the kill; attempt number | RECEIPT 6 | new
SBX-046 | C-SBX-12 | fault-injection | step with effect external; kill point between effect_begin and effect_committed | kill; resume | `resume_unsafe_effect`; the step is not rerun; the operator must choose retry, abandon or inspect | receipt lines; refusal error | RECEIPT 3, 6; CF-15 | new
SBX-047 | C-SBX-12 | fault-injection | kill point after effect_committed and before succeeded | kill; resume | resume synthesizes succeeded from effect_committed without rerunning the step; the recorded output sha256 matches the file on disk | receipt; output digest; step invocation count is one | RECEIPT 6 | new
SBX-048 | C-SBX-12 | fault-injection | anchor at seq N; tail lines N+1.. deleted | resume | `receipt_truncated`; resume stops at the anchor head; the committed step is not rerun | anchor.json; parsed seq list; error | RECEIPT 3, 6; CF-14 | new
SBX-049 | C-SBX-12 | fault-injection | step 3 output sha256 does not match the recorded value | resume | step 3 is marked unverified; its files are preserved; only unverified steps rerun; steps 1 and 2 are untouched | step states; file listing; rerun list | design 12 | new
SBX-050 | C-SBX-12 | fault-injection | kill point in the middle of writing result.json | kill; resume | no succeeded line is written; the partial file is not presented as success; the step reruns; receipt ends at or before effect_begin | receipt; partial file; resumed output | design 12; RECEIPT 4 | new

### C-SBX-13 Cancel at every state (SBX-051..054)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-051 | C-SBX-13 | integration | run in dispatched state | cancel | `cancelled` is terminal; no process starts; no environment is materialized | receipt; process list | RECEIPT 5; REMOTE 6 | new
SBX-052 | C-SBX-13 | integration | run in started state with step process alive | cancel | cancel_requested becomes visible; the process is stopped at the next safe point; `cancelled` is written; no orphan process or temp directory remains | control.json; receipt; process list | RECEIPT 5; operon/environments.py:581-601 | new
SBX-053 | C-SBX-13 | fault-injection | run inside an external effect | cancel | `cancelled` is not written until effect_committed; afterwards the run is cancelled or recovery_required; no torn receipt line | receipt; effect state | RECEIPT 3, 5 | new
SBX-054 | C-SBX-13 | fault-injection | remote holder unreachable during cancel | cancel repeatedly | the sender writes cancel_requested and never local cancelled; after two TTLs it records `holder_lost` and bumps the epoch; reconciliation precedes resume | control.json; anchor epoch; receipt | REMOTE 6; design 12 | new

### C-SBX-14 Remote accept, token and reservation (SBX-055..058)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-055 | C-SBX-14 | security | accept token bound to plan_sha256 and size | transfer a different capsule | `accept_token_invalid`; zero bytes are stored; the reservation is released | error; store receipt count; quota ledger | REMOTE 2 | new
SBX-056 | C-SBX-14 | security | token whose transfer completed | transfer again with the same token | `accept_token_invalid`; no second stored object | error; object listing | REMOTE 2 | new
SBX-057 | C-SBX-14 | unit | clock seam advanced past expires_at | use the expired token | `accept_token_invalid`; the sweep releases the reservation; no orphan quota remains | error; ledger; clock | REMOTE 2 | new
SBX-058 | C-SBX-14 | unit | reservation request above the remaining receive quota | reserve | `reservation_conflict`; no transfer_begin is issued; the quota ledger is unchanged | error; ledger | REMOTE 2 | new

### C-SBX-15 Adaptive transfer (SBX-059..063)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-059 | C-SBX-15 | performance | fake peer with shaped 1 MiB probe and RTT | plan four transfers: 1 GiB at 100 Mbps 20 ms; 100 MiB at 2 Mbps 20 ms; 4 MiB at 100 Mbps 20 ms; 1 GiB at 100 Mbps 301 ms | case 1 uses 8 segments (chunk = ceil(size/8); no per-chunk cap); cases 2 to 4 use one stream; every plan value equals the REMOTE 3 formula | plan record per case; probe sample | REMOTE 3 | new
SBX-060 | C-SBX-15 | performance | four lanes; one lane falls below 30 percent of the median for two consecutive samples, or stalls for 10 s | transfer 1 GiB | the unread tail is requeued by range to the fastest idle lane; no byte is counted twice; lanes with a remaining tail under 4 MiB close | lane trace; per-lane byte totals; archive digest | REMOTE 3 | new
SBX-061 | C-SBX-15 | fault-injection | disconnect during a segment | restart the transfer | the segment map is persisted; only missing ranges are requested; the whole archive is not resent | segment map; request ranges; bytes on the wire | REMOTE 3; operon/remote/transfers.py:197-263 | new
SBX-062 | C-SBX-15 | security | one segment corrupted on the wire | complete the transfer | `transfer_segment_mismatch`; only the failing segment is refetched; the assembled archive matches archive_sha256 | error; refetch ranges; archive digest | REMOTE 3 | new
SBX-063 | C-SBX-15 | integration | capsules of 8 GiB and 8 GiB plus one byte | transfer each | the 8 GiB capsule may use a single-stream PUT; the larger one must use the chunk plan; no control message exceeds 128 MiB | plan; frame sizes; store receipt | REMOTE 1, 3; operon/remote/protocol.py:10 | new

### C-SBX-16 Extraction limits and path matrix (SBX-064..068)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-064 | C-SBX-16 | security | archive entries `../x`, `/abs`, `C:\x`, `\\server\share`, `\\?\C:\x` and `a\b` | run the remote extractor | each archive is rejected with `capsule_path_rejected`; the final destination stays empty | rejection record; destination listing | REMOTE 4; operon/environment_store/builders.py:57 | new
SBX-065 | C-SBX-16 | security | archive with a symlink, a hardlink and a device node | run the remote extractor | each archive is rejected before materialization; no link or device exists at the destination | rejection record; destination inode listing | REMOTE 4; builders.py:110-111,147-152 | new
SBX-066 | C-SBX-16 | security | archives with 200,001 entries; decoded size above four times declared; compression ratio 101; one file above 1 GiB; total above max_bytes | run the remote extractor for each archive | each archive fails `extraction_limit`; no partial tree survives; the staging directory is removed | error per archive; destination listing; disk usage | REMOTE 4; CF-17 | new
SBX-067 | C-SBX-16 | security | archive with a PAX override and an archive with duplicate names | run the remote extractor | each archive is rejected; duplicate names are not overwritten; the current overwrite expectation in tests/test_archive_extraction.py:38-46 is replaced | rejection record; destination listing | REMOTE 4; CF-17 | new
SBX-068 | C-SBX-16 | component | archive that extracts into tmp/<token_id> | fail one extraction; complete a second | a failed extraction leaves the final path absent and only the token staging directory behind; a successful extraction is renamed atomically and then compared to plan_sha256; a mismatch deletes and quarantines the tree | staging listing; final path before and after; plan digest | REMOTE 4 | new

### C-SBX-17 Return verification and trust (SBX-069..071)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-069 | C-SBX-17 | security | remote peer returns a capsule whose operator bytes changed but whose capsule_id and plan_sha256 field are the original values | import the returned capsule | `capsule_content_violation`; the capsule is quarantined and marked untrusted; no step runs locally | error; quarantine path; identity record | REMOTE 5; CAPSULE 4; CF-13 | new
SBX-070 | C-SBX-17 | security | returned capsule whose plan digest matches its original identity | inspect and attempt to run | the capsule is stored with trust returned; local execution is refused until the user confirms and the plan digest matches the identity record | identity.json trust field; confirmation record; run refusal | REMOTE 5; CAPSULE 3 | new
SBX-071 | C-SBX-17 | security | return record whose tree_sha256 does not match the recomputed tree | verify the return | the return is rejected and quarantined; the mismatching digest is named; nothing is merged into the workspace | error; two digests; quarantine listing | REMOTE 5 | new

### C-SBX-18 Required assets and needs_assets (SBX-072..073)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-072 | C-SBX-18 | integration | capsule requiring resource id absent from the local asset store; capsule also carries a URL in its own metadata | accept the capsule | `needs_assets` lists the missing ids; the URL inside the capsule is never fetched; no execution starts | error; required ids; fake mirror and fake proxy request counts | REMOTE 7; ASSET 1 | new
SBX-073 | C-SBX-18 | integration | missing asset id then synced from the signed asset store | retry the accept | the capsule is accepted; executed_by records the asset ids and versions; the capsule is not rebuilt or resealed | accept record; executed_by; identity digest unchanged | REMOTE 7 | new

### C-SBX-19 Compatibility matrix rows (SBX-074..078)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-074 | C-SBX-19 | system | sender and receiver share all three majors; a second pair differs only in slot_abi; a third only in sandbox_schema; a fourth only in remote_protocol | accept each capsule | shared majors accept; differing slot_abi gives `needs_slot`; differing sandbox_schema gives `schema_mismatch`; differing remote_protocol gives `incompatible` | four accept records; error codes | design 18; REMOTE 8 | new
SBX-075 | C-SBX-19 | system | app versions differ, all majors equal | accept the capsule | accepted with a warning; executed_by records both app versions; the current stale_build rejection at operon/remote/client.py:140-145 is replaced by the matrix rule | warning line; executed_by; receipt | design 18 | new
SBX-076 | C-SBX-19 | unit | capsule asking for slot ABI with no installed slot | accept the capsule | `needs_slot`; no extraction and no execution; the error names the ABI and the versions present | error; slot listing | design 2, 18 | new
SBX-077 | C-SBX-19 | system | remote asset manifest older than the required asset set | accept the capsule | `needs_assets`; no transfer begins; the error names the missing entries | error; asset listing | design 18 | new
SBX-078 | C-SBX-19 | security | capsule written with a sandbox_schema newer than the receiver | accept the capsule | refused explicitly; no downgrade path is attempted; the capsule is not modified | error; identity digest unchanged | design 2, 18 | new

### C-SBX-20 Install, upgrade, uninstall and GC with a live lease (SBX-079..081)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-079 | C-SBX-20 | system | 一棵树内有运行中的 per-sandbox lease，且该 sandbox 属主安装树已被标记 retired | 卸载（不 purge）与 `tree forget --delete <tree_fp>` | 卸载只删调用它的树（本树），其他树与数据保留；`--delete` 对非 retired/活动/当前树被拒绝并指名 lease；运行中的 sandbox/胶囊/tree 保持完整 | 拒绝输出；目录列表；lease 文件 | design §14（D19）；CF-20 | new
SBX-080 | C-SBX-20 | system | run in progress during an upgrade | switch current to the new version | current points at the new tree; the previous tree is retained; the running slot path and its receipt executed_by are unchanged | current link; two version trees; receipt | design 4, 14; operon/installation.py:38-94 (layout roots only, no version switch) | new
SBX-081 | C-SBX-20 | system | environment referenced by a running lease; zero-ref environment older than retention; zero-ref environment newer than retention | run GC | the referenced environment is kept; the old zero-ref environment is collected; the new zero-ref environment is kept; liveness is decided by reference, not by timestamp | environment index before and after; GC record | ASSET 5; operon/environment_store/service.py:259-268 | new

### C-SBX-21 Capability registry parity (SBX-082..084)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-082 | C-SBX-21 | integration | registry with at least one sandbox entry and one asset entry | compare args, errors and idempotency across UI, HTTP, MCP and CLI; smoke each adapter | every adapter accepts the same argument object and returns the same error vocabulary; the parity test is green for every entry | registry dump; parity matrix; per-adapter smoke output | design 16 | new
SBX-083 | C-SBX-21 | security | unauthenticated request to a sandbox entry | call HTTP, MCP and CLI without credentials | all adapters return the same unauthorized code and status; no adapter leaks a stack trace or a filesystem path | three responses; log lines | design 16 | new
SBX-084 | C-SBX-21 | unit | registry entry present in one adapter and absent in another | run the parity test | the missing adapter is recorded as a failure, never skipped; the gate fails and names the entry and adapter | parity report | design 16 | new

### C-SBX-22 Quota and ENOSPC (SBX-085..087)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-085 | C-SBX-22 | system | transfer cache quota already consumed | begin a transfer whose size crosses the quota | `Transfer cache quota exceeded` is raised before any chunk is written; no complete receipt exists | error; cache byte count | design 17 CF-5; operon/remote/transfers.py:162-195 | new
SBX-086 | C-SBX-22 | system | volume with less free space than the environment requires | install the environment | the install fails with an actionable message naming required and available bytes; status is not ready; no partial environment is promoted | error; status; staging listing | design 10; operon/environment_install.py:910,1109 | new
SBX-087 | C-SBX-22 | fault-injection | disk full at receipt append | commit a step | the append is not acknowledged; the anchor does not advance; resume uses the anchor head and does not treat the partial line as success | write error; anchor.json; parsed lines | CF-5; RECEIPT 4 | new

### C-SBX-23 Receipt anchoring and truncation detection (SBX-088..090)

ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target (path::test or "new")
SBX-088 | C-SBX-23 | unit | crash between event fsync and anchor update | resume from the capsule | the verified log tail is used; the older anchor does not force a rerun; no committed step is repeated | anchor head; parsed head; step invocation count | RECEIPT 4, 6 | new
SBX-089 | C-SBX-23 | unit | events.log ends with a torn partial line | parse and resume | the reader ignores the partial line and reports the last complete seq; resume starts from that seq | parsed seq list; last line bytes | RECEIPT 4 | new
SBX-090 | C-SBX-23 | security | capsule copy with a writer that tries to append and advance the anchor | append from the copy | the append is refused and the epoch is not advanced by the copy; the anchor path is outside the capsule and not writable by capsule code | error; anchor unchanged; path permission probe | RECEIPT 3, 5 | new

### 3.21 Owner-required matrices added 2026-12-10

SBX-091..094 cover the >=5GB resource link path; SBX-100/101 and SBX-110..114 cover from-scratch deployment and
the 20-remote / 11-local environment matrix. All are red until M1-M4 land.

| ID | capability | layer | preconditions | steps | expected result | evidence | traceability (CF-n / architecture §) | automation target |
|---|---|---|---|---|---|---|---|---|
| SBX-091 | C-SBX-24 | integration | 5GiB sparse fixture resource; platform API available | create the resource with `link` mode and its sha256; run a light test (exists + first/last 1MiB sha256) | resource record shows `size=5GiB`, `mode=link`; light test passes; no copy is made | resource JSON; light-test log; filesystem size delta | ASSET 3; design §9 resources | new |
| SBX-092 | C-SBX-24 | integration | resource from 091 | link an existing host path through the platform API; read the resource; run a capsule that reads it | link record names the host path and digest; run succeeds locally; the physical file is unchanged | resource JSON; run receipt; sha256 before/after | ASSET 3; design §9 | new |
| SBX-093 | C-SBX-24 | integration | resource from 092 | unlink the resource; list resources; inspect the host file | reference removed; physical file untouched; a second unlink is a no-op or a declared error | resource JSON; host file hash | ASSET 3 | new |
| SBX-094 | C-SBX-24 | integration | remote licai-srv; capsule requires a host file | plan the remote run before linking; then link and run | first plan answers `needs_assets` naming the link requirement (ASSET §3); the platform links the host path; then the run proceeds and the digest matches | plan response; run receipt | REMOTE 4; SLOT 6 | new |
| SBX-100 | C-SBX-25 | L3 | empty VM; no app, no asset store | install 6.0.0; install one library from a signed manifest through `POST /api/v1/libraries/install` (this initializes the asset store); read layout | app tree, asset roots outside APP_ROOT, workspace sibling all exist; asset verify passes | layout listing; asset manifest; receipts | design §4-5 | new |
| SBX-101 | C-SBX-25 | integration | as 100 | install an interpreter from the asset store; materialize one environment; run one operator step | interpreter and environment report ready; the step runs through the slot with no application path on sys.path | asset log; environment receipt; step receipt | design §10 | new |
| SBX-110 | C-SBX-26 | L3 | local host and licai-srv reachable; quota available | create 11 local and 20 remote environments through the platform; poll until ready | all 31 reach ready within the declared wall-clock budget; each has a receipt; concurrency never exceeds the configured limit | environment list; receipts; timing log | design §10; CF-8 | new |
| SBX-111 | C-SBX-26 | integration | 11 local environments from SBX-110 | run the capability smoke in each | every environment runs a trivial step; failures name the exact dependency | per-environment receipt | design §10 | new |
| SBX-112 | C-SBX-26 | integration | 20 remote environments from SBX-110 | run the same smoke over the remote lane | every environment runs; remote asset serialization never corrupts a prefix | remote receipts; asset digest | REMOTE 2; design §10 | new |
| SBX-113 | C-SBX-27 | system | installed 6.0.0 app; one slot available | 1) init a sandbox for a selected slot through the platform API; 2) read the record; 3) retry the same init | returns `capsule_id` and `plan_sha256`; executes zero steps; retry is idempotent and returns the same identity | init record; receipt empty; identity digest | design §5.2; CAPSULE 3 | new |
| SBX-114 | C-SBX-27 | integration | remote holder with the capsule from SBX-113 | 1) run a two-step capsule remotely; 2) kill and resume once; 3) return outputs and receipt | outputs and receipt chain verify end to end; step/effect events and digests match; no local rerun of a committed step | remote receipt; returned digest; verification report | design §13; REMOTE 5-6 | new |
| SBX-123 | C-SBX-28 | security | locked install tree + signed manifest; one manifest entry hash corrupted | run the install precheck; attempt to start | `manifest_signature_invalid` or `manifest_tampered`; no file is materialized; no process starts | error; tree listing; process list | ASSET 2; CF-21 | new |
| SBX-124 | C-SBX-28 | security | environment with an installed interpreter; a step imports `uv` or calls a network installer | run the step | `asset_uv_forbidden`; no subprocess reaches the network; receipt records the refusal | error; process tree; receipt | design §10; CF-22 | new |
| SBX-125 | C-SBX-24 | security | asset store with a link entry whose target realpaths outside the asset root | verify the manifest; install; list | rejected with `asset_link_escape`; no file outside the asset root is read or written | asset log; error body; listing | ASSET §3; design §17 CF-11 | new `tests/test_asset_links.py` |

### 3.22 Audit matrix rows added 2026-12-10 (r2 closure)

| ID | capability | layer | preconditions | steps | expected result | evidence | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| SBX-120 | C-SBX-14 | security | capsule from SBX-001; a recorded accept token | replay the token against a second capsule | second run is refused with `accept_token_invalid`; the receipt of the first run is unchanged | error; both receipts | CAPSULE 7; RECEIPT 3 | new |
| SBX-121 | C-SBX-19 | security | signed manifest from a revoked key | import it | import refused with `manifest_key_unknown`; no store mutation | error; store listing | ASSET 4 | new |
| SBX-122 | C-SBX-19 | component | repo checkout | run `python scripts/check_version_consistency.py --strict` | exit 0 and every protocol/slot value equals the source of truth; drift exits non-zero | output | design section 18 | existing script |

### 3.23 C-SBX-29 Owner-side signed receipt view (SBX-126..127)

2.5 (D20) splits receipt visibility along `origin`/`executor`: the executor tree reads and writes
`receipts/events.log`, the owner never opens it, and the owner applies the signed `receipt_delta` messages sent by the executor's network manager (`design` §13.1 step 3, `RECEIPT` §4.1).
The merge primitives are real — `operon/capsule/receipt.py` `owner_merge`,
`:124` `read_executor_receipts` — and so is the test file (`tests/test_receipt_chain.py`, five tests).
What is missing is any runtime caller, so both rows below are `new` at the service seam while their
unit-level oracle already exists.

| ID | capability | layer | preconditions | steps | expected result | evidence | traceability | automation target |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SBX-126 | C-SBX-29 | security | owner tree O submitted with `executor_tree_fp=E`; E acknowledged nothing yet; a delta carrying O-origin lines plus one line with `origin=X` | 1) apply the stream through `owner_merge(events, O.tree_fp, {E: exec_pub})`; 2) apply the executor's history record from the same delta; 3) read O's history record; 4) try `read_executor_receipts(E_dir, O.tree_fp)` | O's view holds exactly the O-origin lines in `seq` order and zero X-origin lines; a delta whose header `origin` is not `O.tree_fp` is refused with `receipt_origin_mismatch`; the history record (sandbox_id, origin, executor, node_id, start/end, last acknowledged seq) comes from the verified delta; the history record carries `sandbox_id`, `origin`, `executor`, `node_id`, start/end and the last acknowledged `seq`; O's attempt to read E's file fails with `receipt_reader_not_executor` | merged view; history record; reader error | design §13.1 step 3; D20; RECEIPT §4.1 | `tests/test_receipt_chain.py::test_owner_merges_signed_stream_and_ignores_foreign_origin`, `::test_executor_signs_and_owner_verifies`, `::test_only_the_executor_reads_its_receipt_file` |
| SBX-127 | C-SBX-29 | security | as SBX-126; then a delta whose line was signed by a key absent from `trees.json`, and a delta whose `from_seq` is greater than the owner's acknowledged cursor + 1 | 1) merge the forged delta; 2) merge the gapped delta; 3) read the cursor | the forged delta is refused with `receipt_signature_invalid` (`receipt_unknown_executor` when the key is simply absent); no line reaches O's history and the cursor does not move; the gapped delta is refused with `receipt_delta_truncated` and the owner reports `needs_resync` against E while keeping the last acknowledged `seq` — a gap never silently advances the cursor and never marks a step succeeded | two errors; cursor before/after; the `needs_resync` record | design §13.1 step 3; RECEIPT §4.1 (reconnect resumes at the cursor); CF-14 | new — `receipt_delta_truncated` and `needs_resync` do not exist yet; today only the local-file `receipt_truncated` (`operon/capsule/receipt.py:136`, `:148`, `:172`) is implemented |

### 3.24 C-SBX-30 Pool visibility and admission-only rule (SBX-128..130)

2.5 makes the pool a service of the fixed root, not a tree. It writes its runtime log to
`<fixed root>/pool/logs/` and the live install state of every environment to
`<fixed root>/pool/state/<env>.json`; any tree may read both **read-only**, and the pool never
executes tasks (`design` §4 layout `:114-116`, §7.4 `:302-304`, §13.1 `:474-479`; D20). Section 1.1
excludes only the compute scheduler API, so this read-only surface and the admission-only rule are
in scope here.

| ID | capability | layer | preconditions | steps | expected result | evidence | traceability | automation target |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SBX-128 | C-SBX-30 | integration | fixed root with two trees A and B; the pool installed one environment and is installing a second; one pool task log written | read `pool/state/<env>.json` for both environments and `pool/logs/<task>.log` from A, then the same from B | both trees see the same bytes; the installing environment reports a non-ready state with progress, the installed one reports ready; none of the reads mutates the file (mtime and sha256 unchanged) | state JSON read twice; log excerpt; mtime/sha256 before and after | design §4 layout, §13.1; D20 | new |
| SBX-129 | C-SBX-30 | security | as SBX-128 | 1) attempt to write `pool/state/<env>.json` and `pool/logs/<task>.log` from A; 2) ask the pool to admit a capsule; 3) inspect processes and receipts | writes from a tree are refused (the surface is read-only); the pool admits, downloads, evicts and queues but starts no step process — no `receipts/events.log` line and no operator process originates from the pool, and the execution appears only in the executor tree's interpreter | error on write; admission record; process list; executor receipt | design §13.1 (the pool never executes tasks); §7.4 | new |
| SBX-130 | C-SBX-30 | integration | environment ready per SBX-128; one tree that never asked the pool | 1) read `pool/state/` from every tree; 2) trigger a fresh install through the platform API; 3) read the state file before the requesting tree reports ready | the install is visible to all trees in `pool/state/<env>.json` and `pool/logs/` before the requesting tree is ready; no tree needs its own pool registration; the pool does no work for an environment nobody asked for (its state file is absent) — it is lazy and only application tasks trigger it | directory listing; state JSON; request timing | design §13.1 (lazy, triggered only by application tasks) | new |

## 4. Security test matrix

The adversary controls capsule bytes, archive entry names, the returned
capsule, asset-manifest bytes, the accept token in flight and the timing of a
cancel. The adversary does not control the host clock except through the test
clock seam and is unauthenticated for accept. Cases in this matrix are
release-blocking.

| Attack | Fixture | Cases | Rejection point that must hold | Invariant |
| --- | --- | --- | --- | --- |
| Forged receipt | valid chain copied from another capsule | SBX-044, SBX-088 | before any step is treated as succeeded | I1, I3 |
| Forged or foreign receipt delta | delta signed by a key absent from `trees.json`, or a delta whose header `origin` is not the owner's | SBX-126, SBX-127 | at owner merge, before the history cursor moves | I1, I3 |
| Truncated receipt | tail lines removed, anchor intact | SBX-048, SBX-087, SBX-089 | before resume selects a step | I3 |
| Epoch replay | old writer after takeover | SBX-041, SBX-042 | at append and at read | I1, I3 |
| Two writers | same epoch and token, two processes | SBX-043 | one lease winner, zero loser bytes | I3 |
| Tampered operator with valid identity | operator and .sha changed together | SBX-006 | before step 1 process start | I1, I4 |
| Returned capsule with modified code | valid capsule_id, changed bytes | SBX-069 | at import, quarantine before execution | I1, I2 |
| Zip-slip and absolute path | `../`, `/abs`, `C:\`, UNC, `\\?\` | SBX-007, SBX-064 | before any destination file exists | I2 |
| Symlink, hardlink, device | link and device entries | SBX-011, SBX-065 | before materialization | I2 |
| Signature replay and rollback | old signed manifest, floor, expiry | SBX-029, SBX-030, SBX-031 | before any URL is fetched | I1 |
| Malicious .pth | sitecustomize.py and undeclared .pth | SBX-032, SBX-037 | before the environment is used by a step | I2 |
| Unauthenticated accept token | wrong capsule, reuse, expired | SBX-055, SBX-056, SBX-057 | at accept, before a byte is stored | I1 |
| Cancel deadlock | holder unreachable | SBX-054 | no local cancelled, no stuck terminal state | I3 |
| Casefold and NFD collision | `A.txt`/`a.txt`, NFC/NFD pair | SBX-008, SBX-009 | at name validation on every host | I1, I5 |
| PAX and duplicate names | PAX override, duplicated entry | SBX-012, SBX-067 | at extraction, duplicate never overwrites | I2 |
| Undeclared binary | ELF or PE under operators/ | SBX-022 | at build | I4, I5 |
| Quota denial of service | reservation flood, extraction bomb | SBX-058, SBX-066 | before bytes are committed | I3 |

Every security case MUST assert all of the following, not only the error code:

- the rejection happens before the irreversible effect, proven by an absent
  file, a zero request count on the fake mirror or proxy, or an empty process
  list;
- the error code is exactly the protocol code, and the message contains no
  absolute host path, token, key material or capsule content;
- the state after failure is unchanged: destination absent, quota ledger
  unchanged, anchor unchanged, no partial tree presented as valid;
- a second attempt fails identically, so failure did not create a usable
  artifact;
- the evidence record contains the fake peer request counts and the before and
  after digests.

## 5. Performance and capacity

Thresholds in this section are proposed release gates. They are blocking only
after the design owner ratifies them; until then a miss is reported as a
regression signal, not a red gate. All thresholds are measured, never inferred
from code.

### 5.1 Measurement protocol

- Fixed host class per tier, recorded as CPU model, RAM, OS build and
  filesystem. A result is comparable only within one host class.
- Monotonic clock only (`time.monotonic_ns`); wall-clock time is recorded for
  the report but never used in an assertion.
- Network is shaped by a token bucket in `tests/support/shaper.py`; RTT is
  injected by delayed acknowledgement. No public network is used.
- Five runs per case. Report median and p95 separately for cold cache and warm
  cache. A threshold applies to the median unless the row says p95.
- Transfer utilisation is payload bytes divided by link capacity times elapsed
  time, measured at the receiving store.
- Extraction peak RSS comes from OS process accounting; extraction bytes
  written come from the staging directory size.
- Performance evidence includes the raw samples, not only the aggregate.

### 5.2 Transfer and lane behaviour

| Link | Capsule size | Expected plan | Proposed gate |
| --- | --- | --- | --- |
| 100 Mbps, RTT 20 ms | 1 GiB | 2 to 8 segments, chunk = ceil(size / segments) | at least 85 percent link utilisation; at least two lanes active |
| 10 Mbps, RTT 20 ms | 1 GiB | one stream, because rate is below 4 MiB/s | at least 85 percent utilisation; zero re-segmentation events |
| 1 Mbps, RTT 50 ms | 512 MiB | one stream | at least 75 percent utilisation; after one disconnect, extra bytes are at most 5 percent of the capsule |
| any, tail under 4 MiB | any | lanes close, tail finishes on the last lane | no idle lane remains open for more than 1 s |
| one lane at 10 percent | 1 GiB | unread tail requeued by range | completion time within 1.2 times the four-healthy-lane baseline |

### 5.3 Extraction, startup, receipt and GC

| Metric | Case | Fixture | Proposed threshold |
| --- | --- | --- | --- |
| Extraction wall time | SBX-068 | 1 GiB archive, 50,000 entries, local SSD | median at most 60 s |
| Extraction peak RSS | SBX-068 | same archive | at most 512 MiB |
| Limit rejection latency | SBX-066 | bomb archive | at most 2 s after the limit is crossed |
| Bytes written before limit rejection | SBX-066 | bomb archive | at most limit plus 64 MiB |
| Step startup, env_worker | SBX-034 | warm environment, simple operator | median at most 400 ms, p95 at most 900 ms |
| Step startup, isolated_worker | SBX-035 | warm environment, simple operator | median at most 300 ms, p95 at most 700 ms |
| Receipt append | SBX-040 | local SSD, batched fsync | p95 at most 5 ms per line |
| Plan digest | SBX-014 | 1 GiB plan, 50,000 files | at most 10 s |
| Environment index scan | SBX-081 | 10,000 environment records | at most 2 s |
| GC of 100 zero-ref environments | SBX-081 | disposable asset store | at most 10 s |
| Reservation check overhead | SBX-058 | warm quota ledger | at most 5 ms per reservation |

### 5.4 Capacity invariants

- Quota enforcement is checked before the first chunk is written, not after
  the quota is exceeded (SBX-085).
- ENOSPC at environment install never promotes a partial tree (SBX-086).
- ENOSPC at receipt append never advances the anchor (SBX-087).
- A capsule larger than `max_stream_bytes` never produces a control frame
  larger than 128 MiB (SBX-063).

## 6. CI tiers and fixtures

### 6.1 Tiers

| Tier | Trigger | Contents | Budget | Blocking |
| --- | --- | --- | --- | --- |
| PR fast | every push and pull request | unit and component cases for C-SBX-01..11 and C-SBX-14, C-SBX-16..19; capability parity unit cases | at most 10 minutes | yes, required check |
| Nightly full | daily at 02:00 host time | integration, system, fault and cross-platform cases; three-OS matrix; fake remote peer | at most 90 minutes | yes, except a quarantined non-security flake for at most two days |
| Release-blocking | release candidate tag | all security cases, all fault cases, full performance suite, compatibility matrix, capability parity, version consistency | at most 4 hours | yes, no quarantine, tag is refused on any red |

Security cases are never quarantined. A performance threshold is blocking in
the release tier only, and only after the threshold is ratified.

### 6.2 Commands

The commands below name the proposed automation files. Until those files exist,
the mapped cases are `new` and the command is not a claim that anything runs.

```
# PR fast
python -m pytest -q \
  tests/test_capsule_paths.py tests/test_capsule_manifest.py \
  tests/test_capsule_identity.py tests/test_slot_abi.py \
  tests/test_asset_manifest.py tests/test_remote_capsule.py \
  tests/test_receipt_chain.py tests/test_capability_parity.py

# Nightly full
python -m pytest -q tests/test_sandbox_integration.py \
  tests/test_sandbox_faults.py tests/test_sandbox_matrix.py --timeout=900

# Release-blocking
python -m pytest -q tests/test_sandbox_security.py
python -m pytest -q tests/test_sandbox_perf.py -m perf
python scripts/check_version_consistency.py
```

The three-OS matrix runs the same commands on `windows-2022`,
`ubuntu-24.04` and `macos-14`. Process death is injected through
`tests/support/killpoint.py`, which uses `TerminateProcess` on Windows and
`SIGKILL` on POSIX so that no cleanup handler can mask the transition under
test. The existing `pytest.ini` (`testpaths = tests`, `pythonpath = .`) is
reused; no case may rely on a developer environment variable.

### 6.3 Fixtures

| Fixture | Contents | Used by | Status |
| --- | --- | --- | --- |
| `tests/fixtures/protocols/V1..V5` | CAPSULE §8 consistency vectors and golden digests, plus a checked sha256 manifest | SBX-003, SBX-008, SBX-014, SBX-015 | not yet present (tracked gap; SBX-014 has inline vectors) |
| `tests/fixtures/protocols/<CF-id>/capsules/` | golden capsule, operator-tampered capsule, returned-modified capsule, receipt-only mutation | SBX-004..006, SBX-069..071 | new |
| `tests/fixtures/protocols/<CF-id>/keys/` | two Ed25519 test key pairs, `keys.json`, `floor.json`, revoked-key manifest | SBX-029..031, CF-9/CF-10 | new |
| `tests/fixtures/protocols/<CF-id>/archives/` | traversal, absolute path, link, device, PAX, duplicate, bomb and casefold corpus | SBX-007, SBX-011, SBX-012, SBX-064..067, CF-1/CF-4/CF-13 | only `CF-4/archives` ships two vectors; the other archive directories are `.gitkeep` placeholders, so SBX-007/011/012/064..067 vectors remain to be added; the five rejection tests build archives inline and are green |
| `tests/fixtures/protocols/<CF-id>/environments/` | complete lock, missing-sha lock, interpreter-mismatch lock, writable-prefix probe | SBX-026..028, CF-8/CF-12/CF-18/CF-21/CF-22 | directories committed for all 14 CFs (empty except `.gitkeep`); lock vectors land with their tests |
| `tests/fixtures/protocols/<CF-id>/hosts/` | synthetic host records for the eight compatibility rows | SBX-074..078 | new |
| `tests/support/fake_remote.py` | framed control RPC over memory, `TransferStore`, shaped probe, request counters | SBX-055..063 | new |
| `tests/support/shaper.py` | token bucket for 1, 10 and 100 Mbps and RTT injection | SBX-059..063, section 5 | new |
| `tests/support/killpoint.py` | named kill points in builder, step, receipt, transfer and extraction | all fault cases | new |
| `tests/support/clock.py` | monotonic clock seam and wall-clock seam for lease and token expiry | SBX-041, SBX-057 | new |

Fixture layout follows design section 17: every CF corpus lives under
`tests/fixtures/protocols/<CF-id>/`, and the directory name is the CF id it exercises.
Fixture rules: fixtures are content-addressed and immutable; a changed fixture
changes its sha256 and therefore every dependent digest. Generated artifacts go
under the test temporary root, never under the repository. No case reaches the
public network, the real asset store or the user workspace.

### 6.4 Capability to milestone mapping

This mapping is derived from design 19 and does not change any milestone gate.

| Milestone | Capabilities and case ranges that must be automated first |
| --- | --- |
| M1 assets and locks | C-SBX-08, C-SBX-09, C-SBX-22; SBX-026..033, SBX-085..087 |
| M2 builder | C-SBX-01..07; SBX-001..025 |
| M3 slot and receipt | C-SBX-10..13; SBX-034..054 |
| M4 local shell | C-SBX-20, C-SBX-21, C-SBX-30; SBX-079..084, SBX-128..130 |
| M5 remote | C-SBX-14..19, C-SBX-23, C-SBX-29; SBX-055..078, SBX-088..090, SBX-126..127 |

## 7. Evidence format and the definition of green

### 7.1 Per-case evidence record

Every attempt of every case writes one JSON object. The record is written even
when the case fails, because a red case with no artifact cannot be diagnosed.

```json
{"case":"SBX-046","commit":"<git sha>","os":"ubuntu-24.04","host_class":"ci-linux-8c16g",
 "layer":"fault","started":"2026-12-10T00:00:00Z","finished":"2026-12-10T00:00:04Z",
 "status":"not_run","expected":{"code":"resume_unsafe_effect"},
 "command":"python -m pytest tests/test_sandbox_faults.py::test_external_effect_kill -q",
 "artifacts":[{"path":"artifacts/SBX-046/events.log","sha256":"<hex>"},
              {"path":"artifacts/SBX-046/anchor.json","sha256":"<hex>"}],
 "assertions":["step not rerun","anchor unchanged","error code exact"],
 "notes":""}
```

Required fields: case, commit, os, layer, status, expected, command, artifacts,
assertions. `status` is one of `passed`, `failed`, `blocked`, `not_run` (`skipped` is not used).
A `blocked` case names the missing seam, protocol decision or fixture; it is not
green.

### 7.2 Receipt and digest evidence

- Receipt evidence is a byte-exact excerpt of `events.log`, at least the lines
  around the transition under test, plus the reader's verification result. A
  screenshot or a prose summary is not evidence.
- Digest evidence is a table of `path`, `type`, `mode` and `sha256`, produced by
  the verifier that the case exercised, not by an ad hoc script.
- Transfer evidence includes the plan, the segment map, per-lane byte totals,
  the fake peer request count and the assembled archive digest.
- Extraction evidence includes the destination listing, staging listing, peak
  RSS, bytes written and the exact rejection record.
- Secrets are redacted: accept tokens, session keys and absolute host paths are
  replaced by stable placeholders, while their sha256 remains for correlation.

### 7.3 Green per case

A case is green only when all of the following hold:

1. every assertion named in its expected result was executed, not inferred
   from another case;
2. an expected protocol code matched exactly, with no fallback to a generic
   error;
3. every artifact in the evidence record exists and its recorded sha256
   matches;
4. teardown leaves no lease, lock, process, temporary directory or reservation
   behind;
5. determinism holds: identity and digest cases reproduce the same digest on a
   second run, and timing cases report median and p95 within threshold;
6. the case did not `skip` or `xfail` in a blocking tier, except a platform
   skip with a recorded platform token and release note;
7. the command in the record is rerunnable on the tier's host class;
8. a failure would have been detectable, proven by a mutation or negative
   control where the case is a rejection case.

### 7.4 Green per tier

A tier is green only when every case mapped to it executed, the case-level
rules above hold, the security subset has zero skips, the performance subset is
within threshold in the release tier, and the evidence index is complete. A
tier is not green because a suite exited zero with missing cases.

### 7.5 Red, blocked and not_run

| Status | Meaning | Effect on gate |
| --- | --- | --- |
| failed | an assertion did not hold | red |
| blocked | a seam, fixture, protocol decision or dependency is missing | red for release; reported separately in PR |
| not_run | the case cannot run on this platform and a platform token is recorded | not counted as green |
| passed | section 7.3 satisfied | green |

This document defines green. It does not assert that any case is green today.

#Remote cases: every §3.21 case that targets remote execution is executed only after M5; until then record `blocked` — they are retained as committed coverage, not as passing evidence.

## 7.6 Design guard map (CF-1..CF-22)

`design` §17 names the guards; the normative assertion for each is the cited case and its protocol
section. CF-21/CF-22 are asset-store guards; their fixture-driven rejection tests are green
(`tests/test_assets_cf.py:281,329`), while the numbered SBX-123 (hosts file planted
under an asset `site-packages`) and SBX-124 (`.pth`/`sitecustomize.py` executed by the interpreter)
cases remain `new`; a guard without a fixture is `not_run`, never PASS.

| Guard | `design` §17 name | Representative cases | State |
| --- | --- | --- | --- |
| CF-1 | tampered capsule | SBX-004, SBX-005, SBX-006, SBX-064 | mapped |
| CF-2 | untrusted signature | SBX-029, SBX-030, SBX-031 | mapped |
| CF-3 | token replay | SBX-120 (planned) | planned, not green |
| CF-4 | extraction attack | SBX-007..012, SBX-064..067 | mapped |
| CF-5 | disk full | SBX-085, SBX-086, SBX-087 | mapped |
| CF-6 | crash resume | SBX-045..050 | mapped |
| CF-7 | split-brain writer | SBX-041, SBX-042, SBX-043 | mapped |
| CF-8 | asset pollution | SBX-032 | mapped |
| CF-9 | downgrade | SBX-078 | mapped |
| CF-10 | revoked artifact | SBX-121 | mapped, green (`tests/test_assets_cf.py:175`) |
| CF-11 | link escape | SBX-125 | mapped |
| CF-12 | quota exhaustion | SBX-085, SBX-086 | mapped |
| CF-13 | forged identity | SBX-004, SBX-005, SBX-006, SBX-069 | mapped |
| CF-14 | forged or replayed receipt | SBX-044, SBX-048, SBX-089 | mapped |
| CF-15 | external-effect window | SBX-046, SBX-047 | mapped |
| CF-16 | dual writer | SBX-041, SBX-042, SBX-043 | mapped |
| CF-17 | remote extraction matrix | SBX-065, SBX-066, SBX-067 | mapped |
| CF-18 | manifest replay | SBX-029, SBX-030, SBX-031 | mapped |
| CF-19 | `.pth` cross-step pollution | SBX-037, SBX-038, SBX-039 | mapped |
| CF-20 | uninstall/GC with a live lease | SBX-079, SBX-080, SBX-081 | mapped |
| CF-21 | locked installation / tampered manifest | SBX-100, SBX-101, SBX-123 | present, green (`tests/test_assets_cf.py:281`) |
| CF-22 | uv or network install during a run | SBX-023, SBX-101, SBX-124 | present, green (`tests/test_assets_cf.py:329`) |

Host-path escape is SBX-094; returned-capsule escape is covered by the CF-13 and CF-17
fixtures in M2/M5 (both use the same CAPSULE 5 path grammar).

Row CF-3 points at planned case SBX-120; planned cases are red by definition, not coverage.

## 8. Known gaps and traceability notes

### 8.1 Gaps between the frozen design (2.5) and this checkout

These gaps do not weaken the cases; they explain why many targets are `new` and
why a case can be correct while the seam is absent.

| Gap | Evidence | Effect on this specification |
| --- | --- | --- |
| Capsule module exists since M2 | `operon/capsule/` (`paths`, `digest`, `identity`, `encoding`, `inputs`, `build`, `verify`) with `tests/test_capsule_*.py`; archive rejection lives in `operon/remote/provision.py` and is green | capsule cases name concrete targets; archive cases are green |
| Protocols frozen at 2.5 (owner sign-off 2026-12-10) | five protocols frozen; section numbers are stable | each case cites section title and number |
| Version single source exists | `operon/version.py` (M1); `scripts/check_version_consistency.py --strict` guards it | SBX-076 and slot selection are unblocked for M1/M3 |
| Design section 7 lists states but not transitions | `design` 7 enumerates states; RECEIPT 3 supplies predecessor and terminal rules | receipt cases cite RECEIPT 3, not the state list |
| Registry example is illustrative | `design` 16 shows one JSON object, not a normative argument schema | SBX-082 asserts parity across adapters, not one argument list |
| CF fixtures exist for the M1 gate | `tests/test_assets_cf.py` parametrizes CF-2/5/8/9/10/11/12/18/19/21/22; `tests/fixtures/protocols/` carries the vectors and CF-1/4/13 fixtures | 14 of 22 CFs have fixture directories; CF-3/6/7/14/15/16/17/20 by M3–M5, remote CFs with M5 |
| Application root is on the worker path | `operon/environments.py:628-640` prepends `code_root()` to `PYTHONPATH` | SBX-039 records the target and must change with SLOT 1 |
| Extraction tests expect rejection | `tests/test_archive_extraction.py` has five green rejection tests (traversal, duplicates, symlinks, hooks, partial tree) | SBX-012 and SBX-067 now match the suite rather than replacing it |
| Remote client requires exact protocol and build | `operon/remote/client.py:126-141` raises `handshake_incompatible` on protocol/capability mismatch and `stale_build` on build mismatch | SBX-074 and SBX-075 replace it with the compatibility matrix |
| Protocol fixtures exist for M1 | `tests/fixtures/protocols/` (14 CF dirs: CF-1/2/4/5/8/9/10/11/12/13/18/19/21/22; no V1–V5 vector files yet) | SBX-014 has inline vectors; remaining CFs land with their milestones |
| Signature verification exists | `operon/assets/manifest.py` (Ed25519 via `cryptography`) and `tests/test_assets_manifest.py` key fixtures | ASSET manifest cases are executable at M1 |
| Design frozen at 2.5 | `design` is 788 lines; approval 2026-12-10 | re-read sections before sign-off; section numbers are stable |

### 8.2 Traceability rule

A case traces first to a protocol section, second to a code path that proves the
seam or its absence, and third to a review finding. When neither a protocol
section nor a code path exists, the case is recorded as blocked with the open
question and is not invented into a requirement. Review findings CF-13..CF-20
are used as written in the adversary review; CF-1..CF-12 are used by name only
because design §17 does not define their fixtures or pass conditions.

### 8.3 Prerequisites before execution

The specification can be executed only after these exist: a slot tree and a
version single source; an SDK-slice builder that writes `slots/<slot_abi>/<slot_version>/sdk/` with `sdk_tree_sha256`; a capsule builder that writes `manifest.json`; a receipt
writer and an external anchor; an Ed25519 verifier with a key fixture; the
CAPSULE 8 test vectors; a capability registry with four adapters; and the
fixtures in section 6.3. Until then the corresponding cases are `blocked`, not
`passed`.

### 8.4 Change control

Capability IDs `C-SBX-nn` and case IDs `SBX-nnn` are stable and append-only. A
withdrawn case is marked superseded with the replacement ID and is never
reused. A protocol revision that changes a section must update the traceability
cell in the same change; a case whose expected code is removed by a protocol
revision is blocked until the revision is resolved.

End of specification.
