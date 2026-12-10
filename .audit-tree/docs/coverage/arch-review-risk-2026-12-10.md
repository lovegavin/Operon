# Architecture risk review — sandbox capsules and execution protocol

- **Date:** 2026-12-10 (Asia/Shanghai)
- **Reviewer:** independent security / operations / product-risk audit
- **Subject:** `docs/design/sandbox-capsule.md` and `docs/design/sandbox-capsule.zh-CN.md`
- **Repository snapshot:** `/home/gavin/Operon` at `629cc29d9` ("Clarify workspace and sandbox boundaries", 2026-12-10 01:11 +0800). The English design is modified in the worktree; the Chinese version is untracked. No source or existing document was changed by this review. This report is the only file added.
- **Review type:** design review. No capsule implementation exists in the tree: a content search for `accept_token`, `capsule`, `sandbox_id` and `sha_chain` over `*.py` returns no matches. Runtime exploitation of a capsule was therefore not attempted and is not claimed.
- **Verdict:** **REJECT as a design ready for implementation sign-off.** **NO-GO for an external M1 delivery.** A *narrowed, local-only* M1 may start implementation under the conditions in §0.2. Remote execution (milestone 5) is a hard **NO-GO** until the P0 security and supply-chain controls in this report exist.

---

## 0. Conclusion: can M1 be released?

### 0.1 What "M1" means here

The design defines M1 as *"Pools and locks: interpreter/dependency/resource entries, provisioning recipe, materialization checks"* (`sandbox-capsule.md` §19.1, L318-320). That milestone already downloads and materializes executable interpreters and native dependencies. It does **not** by itself execute operator code, but it builds the exact supply chain that M3/M5 later execute. M2 adds operator sources and receipts; M3 adds execution; M4 exposes sandboxes through the shell; M5 exposes remote code execution.

### 0.2 Verdict per scope

| Scope | Verdict | Reason |
| --- | --- | --- |
| Design sign-off as written | **NO-GO** | It is a *capability* design, not a security or operations design. Trust boundary, publisher identity, accept-token lifecycle, quotas/GC and concurrency are absent or one-line placeholders. |
| M1 as an internal, local-only implementation spike | **Conditional GO** | Only if it is explicitly non-shipping and adopts P0-A (layout reconciliation), P0-B (signed pool metadata / pinned trust root), P0-F (quota + GC + lock primitives) before code is merged. No remote listener, no third-party capsule. |
| M1 as an externally delivered milestone | **NO-GO** | Pools contain executable binaries fetched through a proxy with self-declared hashes; there is no signature, revocation, quota or GC. Shipping this normalizes an unverifiable code supply chain. |
| M2/M3 (capsule build + local execution) | **NO-GO** | No verify-before-execute, no signature, and `sdk/`+`operators/` shadowing lets capsule content take over the slot process (`sandbox-capsule.md` §10, L199-201). |
| M5 (remote execution) | **Hard NO-GO** | A capsule is arbitrary code. L1 isolation is explicitly not a security boundary (§17, L299-305), yet remote accepts capsules from a network peer with no defined authentication, signing or tenant isolation. This is remote code execution by design. |

### 0.3 Blocking items (must close before any external milestone)

1. **P0-A — Layout is incompatible with the approved 6.0 layout.** The capsule tree puts `data/` and `workspace/` under `<install parent>/Operon/` (`sandbox-capsule.md` §4, L72-90), while `HANDOVER-2026-12-09.md` §5.1/§5.2 puts the stable root at `%LOCALAPPDATA%\Operon Studio\data` and `managed-v1/data` and requires `workspace_root()` to resolve to `stable_root()/workspace` (H L45-61, L65-72, L90, L94). Upgrades/uninstall are allowed to replace the application root but never the stable root. As written, M1 pools and sandboxes would live in the replaceable tree. This is a data-loss and upgrade-rollback defect, not a doc nit.
2. **P0-B — No publisher authenticity.** `sha256` values are carried in the same unsigned manifest/capsule they describe; `operator_release{name, version, sha256}` (§6, L128) and per-file shas provide integrity only against accidental corruption. Any proxy, mirror or capsule author can supply a different artifact with a matching self-declared hash. `release_and_deployment.md` still lists "signed artifacts + reproducible builds" as an unimplemented P2 (R L100-104).
3. **P0-C — No verify-before-execute.** The slot copies `operators/` and `sdk/` from the capsule and executes; the sha chain is written *after* a step completes (§11, L203-215). A tampered operator or SDK therefore runs before detection. The acceptance test "a tampered step is detected and re-executed" (§20, L332-333) tests output corruption, not malicious code.
4. **P0-D — Capsule content can shadow the slot's own Python stack.** "Capsule packages win shadowing conflicts" and application code is only a fallback (§10, L199-201). A capsule-supplied `sdk/` or `operators/` package can shadow `operon_sdk` symbols used by the slot, corrupt receipt writing, or escape the operator sandbox into the supervisor. This contradicts "the executor never enters the capsule" (§11, L205).
5. **P0-E — Accept reservation and transport are underspecified.** The design returns `accept_id`/`accept_token`/`staging_path` and accepts a streamed `PUT` (§13.2-13.3, L238-244), but never defines the listener, transport security, authentication of the reservation request, token entropy/TTL/one-time use, binding to the capsule digest, or replay handling. Current remote operations are explicitly SSH-only (`src/web/remote_api.py:1`; framed SSH protocol in `operon/remote/protocol.py:1-25`). If the new `PUT` is an HTTP listener, it creates a new unauthenticated attack surface; if it is SSH, the token adds no security and still leaks.
6. **P0-F — No quota, GC, or single-writer lease.** Every sandbox stores full input copies, operator sources and outputs; retention is deferred to "explicit policy" (§3, L68; §22, L350-351). There is no default quota, TTL, pinning, crash-residue sweep, or per-sandbox lock. A disk-full event or a duplicated slot can corrupt the only progress channel.

---

## 1. Scope, method and evidence

### 1.1 Documents and code reviewed

| Ref | Path | What it contributes |
| --- | --- | --- |
| D1 | `docs/design/sandbox-capsule.md` (351 lines, worktree-modified) | The design under review. |
| D2 | `docs/design/sandbox-capsule.zh-CN.md` (245 lines, untracked) | Chinese mirror. Section numbering matches D1; no material divergence found. Findings apply to both; line references below use D1. |
| H | `docs/coverage/HANDOVER-2026-12-09.md` | Approved 6.0 layout, guard rules, E2E definition, DoD. |
| P | `docs/design/pool_service.md` | Existing pool authority model and its explicit limitations. |
| G | `docs/design/github_release_and_library_catalog.md` | Release/catalog download and validation rules. |
| R | `docs/design/release_and_deployment.md` | Release architecture; signed artifacts still a P2 item. |
| GA | `docs/coverage/guard-api-2026-12-10.md` | Current API guard result: REJECT. |
| GR | `docs/coverage/guard-adversarial-2026-12-10.md` | Current adversarial guard result: REJECT; tag/release identity defects. |
| C1 | `src/web/remote_api.py:1` | All current remote operations travel over authenticated SSH. |
| C2 | `src/web/api.py:151-168` | `GET /api/bootstrap` returns the studio token without authentication — an existing leak pattern not to repeat for accept tokens. |
| C3 | `operon/remote/protocol.py:1-25` | Current remote transport is checksummed SSH framing, not an HTTP PUT service. |
| C4 | `operon/remote/handshake.py:26-42` | Compatibility is build/capability based; no signature or publisher identity. |

### 1.2 Limits of this review

- No capsule/slot code exists, so no exploit or fault injection was run. Every finding is a design-gap finding, grounded in the text and the existing code paths it would replace or extend.
- The review does not re-audit the 6.0.0 release; GA/GR are cited only to show that the release gate is already red and must not be treated as a baseline PASS for capsule work.
- No claim is made that a specific third-party mirror is malicious. The finding is that the design has no control that would distinguish a malicious mirror from a good one.

### 1.3 What the design gets right

The review is not a blanket rejection. The following are sound and should be preserved:

- Separating `SLOT_ABI` / `SANDBOX_SCHEMA` / `REMOTE_PROTOCOL` from `APP_VERSION` is the right compatibility model; it avoids the build-id equality trap documented in `release_and_deployment.md` §1.
- A single-writer receipt with atomic renames, per-step sha files and a cumulative chain is a reasonable crash-consistency start.
- Content-addressed pool entries with exact locks, explicit platform failure (`unsupported_platform`) and no silent step skipping are good primitives.
- The capability-registry idea (one service layer, thin HTTP/CLI/MCP/UI adapters) directly addresses the product-parity problem.
- Immutable app version trees and keeping workspace/pool across upgrades are the right intent — the problem is that §4 places them in the wrong tree (P0-A).

---

## 2. Risk register

Severity: **P0** = blocks external release or remote execution; **P1** = must close before the relevant milestone/tenant exposure; **P2** = hardening or documentation debt. "Section" cites D1 unless stated otherwise.

| ID | Category | Sev | Section | Scenario | Impact | Recommended control |
| --- | --- | --- | --- | --- | --- | --- |
| SEC-01 | Security | P0 | §11, §13, §17 (L203-215, L230-252, L299-305) | A remote peer submits a capsule whose `operators/` code runs in the slot's interpreter at L1. The code reads SSH keys, other capsules, pool contents and receipts; opens outbound connections; spawns processes. | Remote code execution on the executor host; lateral movement; data theft; persistent compromise. | Treat remote execution as RCE. Require signed capsules from pinned publishers, a dedicated unprivileged OS account, L2 isolation (AppContainer/namespaces + seccomp) and deny-by-default network/filesystem grants before accepting less-trusted peers. State in the doc that L1 is not a security boundary. |
| SEC-02 | Security | P0 | §6, §9, §15 (L125-129, L160-170, L265-275) | Attacker builds a capsule with malicious operators and computes matching sha256 values; or replaces a library release with a same-name/same-version artifact. | Arbitrary code execution under a valid-looking identity; no way to attribute or revoke. | Sign the canonical capsule manifest and operator release with an Ed25519 key pinned in the app; verify a detached signature and per-file hashes before materialization; publish provenance (in-toto/SLSA); key rotation and revocation. |
| SEC-03 | Security | P0 | §11, §12 (L203-228) | A local process or sync bug modifies `operators/`/`sdk/` after build; the slot extracts and runs it, then discovers the mismatch only when writing the post-step chain. | Malicious code executes before detection; "tamper detected" acceptance is false for code. | Verify every executed file against the signed manifest immediately before load; mount capsule code read-only; refuse the step on mismatch; hash sidecars and native libs too. |
| SEC-04 | Security | P0 | §10 (L199-201) | A capsule ships `sdk/` that shadows `operon_sdk` symbols used by the slot, or an `operators/` package that collides with a control module. | Slot process compromise; forged receipts; bypass of the executor/operator separation. | Control plane must import only the slot's trusted SDK; capsule SDK/operators load only in the operator process with an explicit allowlist and no site-packages shadowing. Sign SDK snapshots; record resolved SDK in the receipt. |
| SEC-05 | Security | P1 | §13.2 (L238-240) | Accept token appears in logs, error bodies, crash dumps, proxy logs or process argv; or is replayed within its TTL to overwrite a staging archive or exhaust reservations. | Unauthorized capsule upload/replacement; disk exhaustion; possible RCE if the uploaded capsule is executed. | 128-bit one-time token, stored hashed, TTL ≤ 5 min, bound to capsule_sha256 + Content-Length + principal + source; header-only over TLS; explicit redaction; constant-time compare; rate limits; never return `staging_path`. |
| SEC-06 | Security | P1 | §13 (L230-252); C1/C3 | The design says "streamed PUT" but does not say whether it runs over the existing SSH channel or a new HTTP listener; authn/authz, TLS, certificate validation and port exposure are undefined. | New unauthenticated network service; plaintext traffic; token theft; conflict with the SSH-only invariant. | Specify one transport. Prefer the authenticated SSH channel already used by remote operations, or mTLS with pinned certs. No listener on a public interface by default; document firewall/port policy and health/readiness checks. |
| SEC-07 | Security | P1 | §13.3 (L241-243) | Receiver extracts a tar.gz with `../` entries, absolute paths, symlinks/hardlinks, device nodes, setuid bits, duplicate names, or a decompression bomb. `max_bytes` applies to the compressed body only. | Arbitrary file write outside the capsule; privilege escalation; disk/inode exhaustion. | Safe extractor: reject absolute/`..`, reject links/devices, strip setuid, cap entries and decompressed bytes/inodes, enforce `max_bytes` at both compressed and extracted layers, extract to a fresh per-reservation directory, fsync then atomic rename. |
| SEC-08 | Security | P1 | §10 (L188-191) | A `link` resource names `/etc/shadow`, a user's SSH key, another tenant's file, or a symlink that changes after check. | Arbitrary local file read/exfiltration; cross-tenant disclosure. | `link` entries opt-in per host; allowlisted roots only; `realpath` containment; owner/mode checks; no symlink following; copy to a private temp file and hash it; fail if the file changes during the step. |
| SEC-09 | Security | P1 | §10 (L184-201) | A slot or tenant can write into the shared content-addressed pool; a malicious entry is used by another capsule; GC races a running step. | Cross-tenant code/data poisoning; corrupted environments. | Pool is a read-only store to slots; writes only through a privileged provisioner; re-verify sha256 before every materialization; per-entry lock; fsync + atomic rename; pin/refcount while in use. |
| SEC-10 | Security | P1 | §8, §13, §14 (L148-156, L230-263) | Capsule inputs, parameters and outputs (possibly human sequences, unpublished structures) are copied to a remote host and left there after the run; receipts and `inputs.json` record absolute origin paths. | Privacy/compliance breach; data residency violation; path/user disclosure. | Data classification and consent before remote send; encryption in transit and at rest; remote retention/erasure policy; redact origin paths; support "no-remote" per input; document DPA/data-residency constraints. |
| SEC-11 | Security | P2 | §11, §17 (L203-215, L299-305) | A buggy or malicious operator forks, allocates memory/GPU, fills disk, or opens thousands of sockets; cancellation kills only the step process. | Host-wide DoS; orphaned children; GPU memory leak. | rlimits/cgroup/job object per step; process-tree kill; CPU/memory/disk/fd/process caps; GPU lease; kill on lease expiry; reap temp files. |
| SEC-12 | Security | P2 | §7, §13 (L131-146, L230-252) | Accept tokens, absolute paths, hostnames or stack traces leak into receipt, error bodies or logs. | Credential disclosure; infrastructure mapping. | Structured error codes with redacted detail; secret scanning of logs; no token/path in receipt; log retention policy. |
| SUP-01 | Supply chain | P0 | §10 (L174-201) | A proxy or mirror serves an unsigned manifest with attacker-chosen `urls` and `sha256`, plus a backdoored interpreter/dependency/resource; or downgrades to an older signed artifact with a known vulnerability. | Compromised execution environment for every capsule; supply-chain RCE; silent downgrade. | Sign manifests with keys pinned in the app (not fetched through the proxy); TLS verification with no bypass; host allowlist; anti-rollback version floor; transparency log; revocation list. Hash alone is not authenticity. |
| SUP-02 | Supply chain | P1 | §15 (L265-275); G §3.2; GR P1-2 | The shell lists operator releases through a proxy/mirror and filters by host tags; catalog rows are not signed. A tag can move (the 6.0.0 tag moved during the guard audit, GR L7-8/L232). | Typosquat/malicious release; install of a revoked version; unreproducible artifact-to-commit binding. | Signed index and signed per-release metadata; immutable release tags; digest taken from the signed index, never from a mutable API field; owner/repo pin; revocation. |
| SUP-03 | Supply chain | P1 | §10 (L180-191) | `urls` are tried in order with no scheme/host policy; a mirror returns a 302 to HTTP or to an attacker host; resume appends bytes from a different object. | Downgrade to plaintext; malware delivery; corrupt artifact accepted after partial verification. | HTTPS-only; allowlisted hosts; no cross-host redirects; re-hash the full file after resume; reject `Content-Encoding` ambiguity; set connect/read/total timeouts and max size; log the URL that actually served the bytes. |
| SUP-04 | Supply chain | P1 | §7 (L131-146) | The receipt sha chain is presented as audit evidence. The remote is the only writer and can rewrite the whole chain; there is no signature, MAC, external anchor or canonicalization rule. | Cannot prove who ran what, on which host, with which code; repudiation. | Sign each receipt head (slot key) and anchor `seq`/head locally after each poll; include capsule, operator-release, environment-lock and policy hashes; define canonical JSON (RFC 8785) and exclusion rules; export a verifiable audit bundle; external timestamp/transparency log. |
| SUP-05 | Supply chain | P1 | §15 (L265-275) | A known-bad operator release or SDK snapshot remains runnable because capsules pin it and there is no revocation check at execution. | Continued execution of revoked code; inability to respond to a supply-chain incident. | Revocation list checked at build and before execution; deny-by-hash; minimum security version; documented offline-grace behavior; incident runbook. |
| SUP-06 | Supply chain | P2 | §6, §9 (L125-129, L160-170) | A capsule redistributes operator sources and sidecars without SBOM, license or provenance. | License violation; no way to inventory vulnerable components. | SBOM per capsule; license/attribution metadata; build provenance; vulnerability scan of pool entries. |
| SUP-07 | Supply chain | P2 | §6, §10, §22 (L115-117, L199-201, L349) | `sdk/` is optional; when absent the slot falls back to its own app code, so the same capsule behaves differently across app versions. | Non-reproducible runs; audit ambiguity. | Require a pinned SDK snapshot for portable capsules, or record the resolved SDK/version in `sandbox.json` and receipt; make the open decision before M2. |
| OPS-01 | Operations | P0 | §3, §4, §22 (L68, L72-90, L350-351) | Every sandbox keeps full input copies, operators and outputs; retention is "explicit policy"; no default quota/TTL/pin/GC. Repeated runs or large inputs fill the disk. | Disk exhaustion; failed upgrades (H F6); unbounded cost; no safe cleanup. | Defaults per workspace/global: max bytes/inodes, TTL, max capsules, low-watermark GC; pin running/audit capsules; dry-run and metrics; ENOSPC preflight; document reserved vs used. |
| OPS-02 | Operations | P1 | §13.2-13.4 (L238-247) | A crash, timeout, cancellation or network partition leaves `.staging` archives, partial downloads, reserved-but-unused space and half-extracted trees. | Disk leak; retry fails; stale token/staging path remains a target. | Reservation TTL sweeper; per-reservation temp dir; cleanup on cancel/expiry/startup; quota charged at reservation; fsync/atomic rename; alert on orphaned staging older than TTL. |
| OPS-03 | Operations | P1 | §7, §12, §13.4 (L131-146, L219-247) | Local and remote both believe they own the sandbox after a partition; or a retry starts a second slot; both append/rewrite `receipt.jsonl` and step outputs. | Corrupted receipt/chain; lost work; false "completed"; duplicate side effects. | Exclusive lease with owner id, epoch/fencing token, heartbeat and expiry; compare-and-append on `seq`; second writer rejected; idempotency key per step/run; document split-brain behavior. |
| OPS-04 | Operations | P1 | §10 (L184-201) | Two slots download the same pool entry concurrently; one writes a partial file while the other reads it; GC deletes an entry in use. | Corrupt environment; non-deterministic failures; hard-to-reproduce corruption. | Per-entry file lock; download to unique temp + fsync + atomic rename; re-verify on read; pin/refcount entries used by active capsules; GC mark-and-sweep with leases. |
| OPS-05 | Operations | P1 | §4, §7 (L72-90, L131-146) | "Receipt is the only progress/status channel"; there are no slot logs, metrics, traces, health checks or audit events for accept grants, downloads, GC and manifest changes. | Blind operations; no SLO; incident response cannot reconstruct what happened. | Structured logs with correlation/run/sandbox ids; metrics (queue, duration, pool hit/miss, bytes, failures, corruption, disk); health/readiness; audit event schema; retention and redaction. |
| OPS-06 | Operations | P1 | §10, §13 (L184-252); H F6 (L215) | Disk fills during pool download, extraction, step write or capsule return; behavior is undefined. | Partial artifacts, corrupt receipt, failed upgrade, possible data loss. | Preflight free-space check; reserve quota before accept; fail the step cleanly with `disk_full`; never leave partial state visible; test the disk-full path (F6 analog) on every milestone. |
| OPS-07 | Operations | P1 | §13.6 (L250-252) | The remote fetches pool entries from "configured manifests and mirrors"; a malicious capsule/manifest points the remote at internal HTTP services, cloud metadata or arbitrary hosts. | SSRF from the executor host; credential theft; internal network scan. | Egress only through the application proxy; block link-local/private/metadata ranges; URL allowlist; per-host quotas and timeouts; log denied destinations. |
| OPS-08 | Operations | P1 | §10 (L184-201); P L188-201 | Multiple users share one pool/slot account. The pool token is explicitly "local access control, not a multi-tenant security boundary"; slots run as the same OS user. | Cross-tenant file read/write; pool poisoning; one user's operator reads another's inputs. | Separate OS accounts/namespaces per tenant; never share a pool across trust domains; per-tenant roots and permissions; document the supported deployment model. |
| OPS-09 | Operations | P2 | §12 (L219-228) | Cancellation terminates "the step process" but not grandchildren, GPU contexts, temp dirs or network connections. | Orphaned processes; resource leak; port/socket exhaustion. | Process-tree/job-object/cgroup kill; wait for exit; reap temp/GPU; record cancellation cleanup result in the receipt. |
| OPS-10 | Operations | P2 | §7, §13.2 (L131-146, L238-240) | `expires_at`, `created_at` and `seq` rely on wall clocks across hosts; a skewed clock makes a valid reservation look expired or a receipt out of order. | Failed transfers; duplicate execution; audit confusion. | Use UTC + monotonic seq + writer epoch; tolerate bounded skew; never use timestamps as the only fencing mechanism. |
| PRD-01 | Product | P0 | §4, §14 (L72-90, L254-263); H §5 (L45-98) | The design's tree places `data/` and `workspace/` under `<install parent>/Operon/`; H requires the stable root at `%LOCALAPPDATA%\Operon Studio\data` and `managed-v1/data`, with workspace under the stable root. Upgrade/uninstall may replace the app root. | Pools/sandboxes deleted or orphaned on upgrade/force reinstall/uninstall; violates H §5.4.1/§5.4.4; breaks rollback and F1-F6. | Adopt H §5 verbatim: one path table for desktop and remote, pools under `stable_root/pool`, sandboxes under `stable_root/workspace/sandboxes`, never inside `versions/`. Add a layout test that runs both fixtures. |
| PRD-02 | Product | P1 | §20 (L328-339); H §6/§7 (L108-229) | The design adds a new remote-code surface but has no security guard, no capsule failure matrix and no per-milestone gate. Existing guards are REJECT (GA L3, GR L5); H requires both PASS and F1-F6. | The most dangerous capability ships on a green-looking checklist that does not test it. | Add a third "capsule security guard" with threat model, signed-artifact checks and remote fault injection; add CF-1..CF-12 (§5); gate every milestone on its own matrix; re-run both existing guards on the frozen commit. |
| PRD-03 | Product | P1 | §16 (L277-297) | The doc claims `tests/test_capability_parity.py` asserts all surfaces; that file does not exist. The registry has only `args`; no scopes, error codes, idempotency or versioning. | Parity is aspirational; write routes may ship without authz; UI/CLI/MCP drift. | Implement the registry and the test; add `scope`, `idempotency`, `errors`, `since`; assert OpenAPI/MCP schemas and negative auth cases; one real smoke call per surface with cleanup. |
| PRD-04 | Product | P1 | §2, §18 (L34-49, L307-314); H L10 | H requires five version locations checked by `check_version_consistency.py`; the design adds four protocol vectors but no single source or consistency check for them. `APP_VERSION` is "informational" while the gate uses three majors. | Protocol drift between shell/slot/remote/SDK; a remote accepts an incompatible capsule or rejects a compatible one. | One machine-readable protocol version source; check all five app locations plus `SLOT_ABI`/`SANDBOX_SCHEMA`/`REMOTE_PROTOCOL`; add a compatibility matrix test across N/N-1; document deprecation windows. |
| PRD-05 | Product | P1 | §14 (L254-263) | After an app upgrade, `current` can roll back to an older app that does not understand a newer `SANDBOX_SCHEMA`/receipt; a running slot may use a version tree that is pruned; remote slot upgrades are undefined. | Unreadable capsules; interrupted runs; mixed-version execution; lost audit. | Schema forward/backward policy; older app opens newer capsule read-only or refuses with an upgrade hint; pin slot version/tree per run; prevent pruning while pinned; define remote slot upgrade/rollback and in-flight behavior. |
| PRD-06 | Product | P1 | §14 (L254-263); H §7.1.8 (L183) | The design says uninstall removes "application tree and receipts by default" and keeps workspace/pool; H requires `--keep-data` to keep the stable root and `installation.json`. Receipts live inside sandboxes. | Audit/evidence loss; inability to resume; conflict with the documented uninstall E2E. | Unify semantics: uninstall keeps stable root and all receipts/evidence by default; `--purge-workspace` is explicit and separately confirmed; never delete a receipt without an export. |
| PRD-07 | Product | P2 | §3, §10 (L53-68, L184-201) | "A capsule runs without the application... from its directory alone" is false when pools, `link` resources or network are required; acceptance does not state prerequisites. | User-facing promise fails on an offline or `link`-dependent host. | State the closure: capsule + pool entries + host `link` files + slot. Add a preflight that reports every missing prerequisite before execution; add an offline-capsule mode. |
| PRD-08 | Product | P2 | §19, §20 (L316-339) | The acceptance list is for the full 6.0 protocol; M1 has no exit criteria, no demo and no rollback test. | Milestone reviews become subjective; security work slips to M5. | Per-milestone gate table: M1 = local pool/lock/quota/GC/layout; M2 = signed build + verify-before-execute; M3 = crash/cancel/lease; M4 = parity; M5 = remote security matrix. |
| PRD-09 | Product | P2 | §5, §8, §14 (L96-107, L148-156, L254-263) | Existing `.studio/jobs` and 5.13.5 workspaces are not migrated to `sandboxes/`; two job models coexist. | Confusing UI; duplicate data; old jobs unreadable after upgrade. | Define a migration/dual-read plan, a cutover flag and a rollback path; test with a real 5.13.5 workspace fixture. |
| PRD-10 | Product | P2 | §13, §20 (L230-252, L328-339) | No performance/capacity budget: capsule size, hash throughput, extraction time, step startup, pool download, receipt poll interval, remote bandwidth. | Timeouts/retries interact badly with large capsules; no SLO to test. | Define budgets and benchmark them in CI: max capsule size, hash MB/s, warm/cold start, accept-to-ready, poll interval, transfer throughput; fail the gate on regression. |
| PRD-11 | Product | P2 | §6 (L125-129) | `operator_release` records one release identity for the whole capsule, but a graph can mix operators from several packages/releases. | Incomplete provenance; cannot revoke one component. | Record per-package name/version/sha and the full resolved operator set; include it in the signed manifest and receipt. |
| PRD-12 | Product | P2 | §16 (L277-297) | The only UI surface is the string `"workspace/sandbox"`; there is no route, state model, empty/error state or remote indicator. | Surface parity cannot be tested; users cannot see remote progress. | Define UI routes/states and a UI contract test; reuse the receipt snapshot API; add remote/offline/error states. |

---

## 3. P0 analysis

### 3.1 SEC-01 / SEC-02 / SEC-03 / SEC-04: the execution trust boundary is the whole product

The design says the capsule contains `operators/` sources (§6, L117) and "any matching slot can start it from its directory alone" (§3, L57-58). The slot then "extracts the operator source into a temporary work directory" and "executes the operator in the slot's isolated interpreter" (§11, L209-213). L1 is defined as "isolated interpreter, sanitized environment, sandbox working directory, no inheritance of application state" (§17, L301-302) and container-grade isolation is an explicit non-goal (§3, L66; §21, L343).

That combination is a remote-code-execution design. An isolated interpreter is not a security boundary: the operator runs as the slot's OS user, with that user's filesystem and network rights. On a shared remote host this includes other users' capsules, the pool, SSH material and the receipt writer. The doc must say this plainly and restrict remote execution to mutually trusted, single-tenant hosts until L2 exists, or implement L2 before M5.

The missing control is not "more sha256". It is a trust root:

- A **publisher signature** over a canonical manifest (capsule files, operator packages, environment locks, pool entries) with keys pinned in the application.
- A **policy** per host: which publishers are allowed, whether network is allowed, which input roots are allowed, whether `link` is allowed.
- A **verified load path**: verify signature and every file before execution, not after; mount code read-only; never let capsule `sdk/` enter the supervisor.
- A **revocation** mechanism checked at build and execution.

The current text has none of these. `operator_release{name, version, sha256}` is a label, not a signature. `sandbox_id` is a hash of attacker-controlled bytes. The receipt chain is written by the same process that ran the code.

### 3.2 SUP-01: a proxy that can rewrite a manifest defeats content addressing

The pool manifest shape (§10, L176-182) puts `urls`, `sha256` and `proxy` in one unsigned document. Downloading through an application proxy means the proxy can rewrite that document. It can then:

- point `urls` at an attacker server and replace both the artifact and its `sha256`;
- keep a valid old `sha256` and serve an older, vulnerable artifact (downgrade);
- suppress a security update by serving a stale manifest;
- add a `link` entry that reads a host file;
- reorder mirrors so a malicious one wins.

Content addressing protects against a corrupted byte stream only when the expected hash comes from a trusted channel. Here it does not. The design needs a signature over the manifest (or a signed index that contains the manifest hashes), a pinned public key in the application, TLS validation that cannot be disabled by proxy configuration, a host allowlist, an anti-rollback floor and a revocation list. `release_and_deployment.md` §3 already lists signed artifacts as P2 (R L100-104); capsule work should promote that to a P0 prerequisite, not inherit it as debt.

### 3.3 SEC-05 / SEC-06: accept token and transport

The accept reservation is described in one sentence: the receiver returns `{accept_id, accept_token, staging_path, max_bytes, expires_at}`, and "a transfer without a reservation is rejected" (§13.2, L238-240). Open questions the design must answer before any listener exists:

1. **Who authenticates the reservation request?** If the accept endpoint is reachable by anyone, an attacker can reserve all disk and slots (DoS) or race a legitimate transfer.
2. **What is the token bound to?** It should be one-time, short-lived, and bound to `capsule_sha256`, `Content-Length`, the sender principal and the reservation id. A bearer token with no binding can be replayed to overwrite the staging archive.
3. **Where does it live?** Response bodies, logs, proxy logs, crash dumps and process argv are all leak surfaces. The existing pattern of passing tokens on the command line (`operon pool ... --token ...`, P L142-146) is visible in `ps`; do not copy it.
4. **What transport?** Current remote operations are SSH-only (`src/web/remote_api.py:1`) and use a framed, checksummed protocol (`operon/remote/protocol.py:1-25`). A new "streamed PUT" is a different transport. If it is HTTP, it needs TLS/mTLS, authn/authz, rate limits, body limits and a documented bind address. If it is the SSH channel, the token is redundant and should be removed or made an idempotency key.
5. **What happens on expiry/abort?** The staging directory and reserved quota must be reclaimed; the sender needs a retry that cannot double-execute.

`staging_path` should not be returned to the sender at all; it leaks server layout and invites path manipulation.

### 3.4 SEC-07 / SEC-08: the archive and `link` are parser/authorization boundaries

The design says the receiver hashes the archive while receiving and "atomically moves the capsule into place" (§13.3, L241-243). It does not describe extraction. Tar.gz extraction is a classic path-traversal and link-following surface. `max_bytes` in the accept response is not tied to the decompressed size or inode count. A capsule can be small on the wire and huge on disk.

`link` resources are worse: "require the physical file on the executing host" (§10, L188-189). The manifest decides which path is read. Without an allowlist, containment check, owner/mode check and symlink policy, a capsule can read any file the slot user can read and pass it to an operator that exfiltrates it. This must be an explicit host policy ("this host allows `link` under `/data/refs` only"), not a manifest field.

### 3.5 OPS-01 / OPS-03: retention and single-writer are not optional

The design's non-goal says "keeping every run forever; retention stays an explicit policy" (§3, L68) and open decision 22 defers failed-capsule receipt retention (§22, L350-351). In practice every run copies inputs, operators and outputs. A 10 GB structure input copied per run fills a workstation quickly. The document needs default quotas and a GC algorithm, not a promise that an operator will configure one.

The receipt is the *only* status channel (§7, L131-146), yet there is no lease/fencing rule for who may write it. "Single writer" is asserted, not enforced. A network partition between local and remote can produce two writers; a retry after a timeout can start a second slot. The result is a corrupted chain and a false state. A lease with owner id, epoch, heartbeat and expiry, plus compare-and-append on `seq`, is required. The existing pool's process-identity reconciliation (P L180-186) is a useful precedent, not a substitute.

### 3.6 PRD-01: the layout conflict is a data-loss bug

This is the most concrete contradiction and should be fixed before any code:

- D1 §4 (L72-90): `<install parent>/Operon/` contains `versions/`, `current`, `data/` (including `pool/`) and `<install parent>/workspace/` with `sandboxes/`.
- H §5.1 (L45-61): `%LOCALAPPDATA%\Operon Studio\data` is the stable root; workspace is `data/workspace`; `versions/<ver>` and `current` are the replaceable app root.
- H §5.2 (L65-72): remote stable root is `managed-v1/data`; `managed-v1/data/**` is never deleted or overwritten (H L94).
- H §5.4.1 (L90): `workspace_root()` must allow `stable_root()/workspace` and must not be limited to the app root.

If `data/pool` and `workspace/sandboxes` sit inside `<install parent>/Operon/`, then an installer that replaces/prunes the app root can delete the pool and user sandboxes. The design's own promise "upgrades switch `current` and leave `workspace/` and the pools untouched" (§4, L92-94) is not guaranteed by its own tree. This is exactly the class of bug H F1/F2/F4 were written to catch. It also makes the remote layout undefined, because D1 never states where `managed-v1` fits.

The fix is not a wording tweak: adopt the H path table verbatim, put `pool` under `stable_root()/pool`, put sandboxes under `stable_root()/workspace/sandboxes`, and add a test that runs the same suite against the desktop `versions/<ver>` and managed `code-<id>` fixtures.

---

## 4. P1 themes

### 4.1 Supply-chain evidence cannot be produced from the current receipt

The design proposes a sha chain as the audit trail (§7, L139-146). Even with perfect implementation, a hash chain without a signature or external anchor proves only internal consistency. The remote is the writer; it can recompute the chain after changing files. The local side has no independent copy until it polls, and the receipt does not bind the executor identity, publisher key, operator release, environment lock or policy decision. For an auditor, the chain is not evidence of *who ran what*. Add a signed head per slot, a local anchor after every poll, and an export that includes the signature, key id, capsule digest and lock digests. Define canonicalization: which files are included, sort order, mode bits, empty directories, line endings and exclusions. Without that, two honest implementations produce different `sandbox_sha256` values.

### 4.2 "Verify at build" is not "verify at use"

The builder records every file's sha256 (§9, L162-163), but the execution path never says it re-verifies those files. Even if it did, a TOCTOU window exists between verify and load. The capsule should be materialized into a read-only snapshot, verified immediately before execution, and the operator process should load only from that snapshot. The same rule applies to pool entries: verify on write and on every read, or make the store immutable and permission-protected.

### 4.3 The pool is a multi-tenant cache with no tenant model

The pool is "shared by capsules" (§1, L32; §10, L184-201) and the current pool service explicitly says its token "is local access control, not a multi-tenant security boundary" (P L188-194). The capsule design does not add one. A shared pool on a multi-user host lets one user's slot read or replace another user's environment. Either declare the pool single-tenant (one OS account/one trust domain) and enforce it, or add per-tenant namespaces, permissions and quotas. Do not let the word "content-addressed" imply isolation.

### 4.4 Observability is a first-class requirement, not a log line

"Receipt is the only progress and status channel" (§7, L131) is a good constraint for the UI, but it is not an operations model. Operators need to know: which slot is running, which capsule, which pool entry, how long, how much disk, how many retries, which download URL, which accept token was used and by whom. Add structured logs with correlation ids, metrics, health/readiness endpoints and an audit event stream. Redact tokens and absolute paths. Define retention and access control for logs.

### 4.5 Product gates are inconsistent with the approved release process

H §6 requires two independent guards PASS and §6.3 requires executable fault injection (F1-F6), diff sha256 and a frozen snapshot. The capsule design mentions neither. The current 6.0.0 guards are REJECT (GA L3, GR L5), and the tag moved during the audit (GR L7-8/L232). A new capability that runs third-party code remotely cannot be gated by the existing API/release checklists alone. Add a security guard with a threat model and a capsule failure matrix; make its PASS a precondition for M5 and for any external M1 delivery.

H §7 defines E2E through the platform HTTP API/MCP only. D1 §20's acceptance is "a capsule created on A runs on B", with no API route, no scope, no evidence format and no negative case. That is not testable under H §7. Define the capabilities, routes, scopes and E2E cases (success, incompatible, needs_pools, cancel, crash/resume, tampered capsule, unauthorized) and record method/path/status.

H §1 requires five version locations; D1 adds four protocol vectors (D1 L36-49) but no consistency gate. The compatibility table (§18, L307-314) is a good start, but it must be backed by a test matrix and a single source of truth. `APP_VERSION` being informational is fine only if every protocol-bearing artifact carries the three majors and `version` reports them.

### 4.6 Upgrade, rollback and uninstall

The design correctly says capsules do not depend on the app version (§4, L92-94). It does not say what happens when the app is rolled back to a version that predates a new `SANDBOX_SCHEMA`, nor how a running slot survives pruning of its version tree, nor how a remote slot is upgraded. These are not edge cases: H requires keeping the old version tree for rollback (H L102-104) and F1/F2/F4 test exactly this. Add:

- schema compatibility policy (older app: read-only or explicit refusal, never silent reinterpretation);
- slot version pinning per run (do not prune a tree with an active slot);
- remote slot upgrade/rollback protocol and in-flight capsule handling;
- uninstall semantics that keep the stable root and receipts by default, with an explicit export before purge.

---

## 5. Failure matrix that must be added to the design

The current acceptance list (§20) covers happy paths and one corruption case. It needs a capsule-specific matrix, analogous to H F1-F6, with executable setup/assertions. Minimum:

| ID | Trigger | Required assertion |
| --- | --- | --- |
| CF-1 | Tamper `sandbox.json`, `operators/` or `sdk/` before run | Signature/hash verification fails before any operator code runs; no output/receipt step; audit event. |
| CF-2 | Capsule signed by an untrusted/revoked key | Rejected by policy; key id and reason in the error; no download of its pool entries. |
| CF-3 | Replay/guess `accept_token`; two concurrent reservations | 401/409; no staging write; rate-limited; legitimate reservation unaffected; token single-use. |
| CF-4 | Truncated, oversized, path-traversal or bomb archive | Rejected; staging cleaned; quota restored; no file outside the staging root; exact error code. |
| CF-5 | Disk full during pool download, extraction or step write | Clean `disk_full` failure; no partial entry visible; previous state intact; alert. |
| CF-6 | Slot killed mid-step, restarted | Last verified step resumes; no duplicate output; chain/cursor consistent; later steps cleared. |
| CF-7 | Local/remote partition, both try to run | Second writer fenced; one receipt; no interleaved `seq`; recovery documented. |
| CF-8 | Remote unreachable after accept, reservation expires | Staging reclaimed; local can retry with a new reservation; no double execution. |
| CF-9 | Pool entry modified after first use | Re-verification fails; entry quarantined; dependent capsule fails with an actionable error. |
| CF-10 | Known-bad operator release / revoked key at execution | Blocked (or explicit offline grace); receipt records the policy decision. |
| CF-11 | App rollback reads a newer capsule | Read-only or explicit `upgrade_required`; no silent field loss. |
| CF-12 | Uninstall/force reinstall with a running capsule | Refused or pins the tree; stable root and receipts preserved. |

---

## 6. Chapters that must be added to the design document

The following are not "nice to have" documentation; each closes a control gap above. Add them to both D1 and D2, with acceptance criteria and an owner.

| # | Chapter | Required content | Gate |
| --- | --- | --- | --- |
| 1 | **Threat model and trust boundaries** | Assets (inputs, code, keys, receipts, pool), actors (local user, remote peer, mirror/proxy, tenant, malicious capsule), trust zones, STRIDE/abuse cases, explicit statement that L1 is not a boundary, security invariants. | Before M2 |
| 2 | **Identity, signing and provenance** | Publisher keys, canonical manifest, detached signature, key pinning/rotation/revocation, provenance (in-toto/SLSA), anti-rollback, immutable release tags. | Before M1 ships |
| 3 | **Transport and remote admission** | SSH vs mTLS decision, listener/bind policy, authn/authz, accept-token lifecycle, replay/rate limits, TLS/cert validation, firewall/port rules, idempotency. | Before M5 |
| 4 | **Capsule intake and verification** | Safe tar extraction, size/inode caps, verify-before-execute, read-only materialization, `sdk/` isolation, `link` policy, sys.path/allowlist rules. | Before M2 |
| 5 | **Resource quotas and capacity** | Per-workspace/global bytes+inodes, max capsule size/count, pool budget, reservation accounting, ENOSPC behavior, per-tenant limits. | Before M1 ships |
| 6 | **GC, retention and deletion** | Default TTL, pin/lease rules, failed-capsule retention, staging sweep, secure deletion, export-before-purge, GC metrics/dry-run. | Before M1 ships |
| 7 | **Concurrency and consistency** | Sandbox lease/fencing, single-writer enforcement, receipt `seq`/epoch, pool entry locks, crash consistency, split-brain recovery. | Before M3 |
| 8 | **Observability and audit** | Log schema, metrics/SLOs, traces/correlation ids, health/readiness, audit events (create/accept/run/cancel/GC/key use), retention, redaction, signed receipt/anchor. | Before M3 |
| 9 | **Failure matrix** | CF-1..CF-12 with executable setup, expected status/error, post-state and evidence path. | Before each milestone |
| 10 | **Performance and capacity budget** | Capsule size, hash throughput, extraction/startup times, pool download, receipt poll interval, remote bandwidth, concurrency limits, benchmark method. | Before M3 |
| 11 | **Upgrade, rollback, downgrade and uninstall** | Schema compatibility, old-app behavior, slot pinning/pruning, remote slot upgrade, uninstall/keep-data semantics, migration from `.studio/jobs`. | Before M4 |
| 12 | **Privacy, data residency and licensing** | Data classification, consent for remote send, encryption at rest/in transit, remote erasure, SBOM/license/attribution, retention. | Before M5 |
| 13 | **Operations runbook and incident response** | Key compromise, poisoned pool, malicious capsule, compromised remote, quarantine, revocation, recovery, on-call ownership, dashboards/alerts. | Before M5 |
| 14 | **Test and gate plan** | Per-milestone gate table, security guard task book, capability parity, platform E2E via HTTP/MCP, fault injection, evidence format (HEAD/diff sha/status). | Before M1 |

Also update §22 "Open decisions" to close, not defer, the decisions that affect security: `sdk/` mandatory vs optional; failed-capsule retention; initial capability ids; **plus** trust model, transport, quotas and GC defaults. An open decision that blocks a P0 control is a blocker, not an open question.

---

## 7. Recommended milestone gates

| Milestone | Allowed scope | Must be true to exit |
| --- | --- | --- |
| M1 | Local pool/lock provisioning; no operator execution; no remote listener | Layout matches H §5; signed pool manifests + pinned keys; quotas/GC defaults; per-entry lock; disk-full test; no capsule code runs. |
| M2 | Capsule build + verify; still local only | Signed manifest; verify-before-execute; safe extraction; `sdk/` isolation; CF-1/CF-4; layout tests both fixtures. |
| M3 | Local execution + receipts | Lease/fencing; crash/cancel matrix; signed receipt head/anchor; observability; CF-5/CF-6/CF-7; resource limits. |
| M4 | Shell integration (HTTP/CLI/MCP/UI) | Capability registry + parity test; scopes/authz; E2E via platform API; upgrade/rollback/uninstall. |
| M5 | Remote execution | L2 isolation **or** a documented single-tenant trusted-peer policy; transport/auth/token; remote pool sync SSRF controls; CF-2/CF-3/CF-8/CF-9/CF-10; security guard PASS. |

If the product wants remote execution before L2, the only defensible policy is: remote hosts are explicitly enrolled by the user, capsules must be signed by a key the remote host already trusts, the remote runs as a dedicated account, network egress is denied by default, and the UI states that the remote can read the capsule's inputs. Anything weaker is "run this stranger's code on your server".

---

## 8. Answers to the specific review questions

### 8.1 Security

- **Trust boundary:** absent. The doc never states who is trusted to author a capsule, who is trusted to run it, or what a remote host is allowed to see. L1 is not isolation; the doc must say so and restrict remote execution accordingly.
- **Signature/origin:** absent. sha256 is self-declared. There is no public-key pinning, no detached signature, no provenance, no revocation.
- **Permissions:** L1 has no filesystem/network/process policy beyond "sanitized environment" and a working directory. There are no rlimits, no seccomp/AppContainer/namespaces, no network deny, no GPU lease.
- **Accept token:** only a field name. No entropy, TTL, one-time use, binding, storage, comparison, redaction or replay rule. `staging_path` is an unnecessary disclosure.
- **Proxy injection:** the manifest is unsigned and fetched through the proxy; `urls`/`sha256`/`proxy` are all attacker-modifiable in that path. This defeats the only integrity control in the design.

### 8.2 Supply chain

- **Pool `urls`/mirrors/proxy:** no scheme/host allowlist, no redirect policy, no TLS pinning, no anti-rollback, no revocation.
- **sha256:** integrity only; the expected value travels in the same unsigned document. It cannot establish authenticity.
- **`link`:** arbitrary host path read and TOCTOU; needs an explicit host allowlist and containment checks.
- **Operator library independent release:** the GitHub/catalog path (`github_release_and_library_catalog.md` §3.2/§3.5) relies on GitHub API digests and an unsigned index; tags can move (GR). A proxy/mirror can inject catalog rows. Add signed index, immutable tags and a revocation list.
- **Receipt sha chain as audit evidence:** not sufficient. It is unsigned, remote-written and lacks canonicalization. It can prove accidental corruption at best.

### 8.3 Operations

- **GC/retention:** one sentence ("explicit policy") and one open decision. No defaults, no quota, no pinning, no crash sweep.
- **Disk quota:** absent. `max_bytes` is a reservation field, not an enforced budget for extracted content/inodes.
- **Concurrency:** single-writer is asserted, not enforced. No lease/fencing, no pool entry lock, no GC-vs-run coordination.
- **Crash residue:** `.staging` is mentioned once; no cleanup, expiry or startup sweep.
- **Logs/metrics:** `logs/` appears in the tree, but there is no schema, no metrics, no health, no audit trail, no redaction.
- **Multi-user/shared pool:** explicitly out of scope in the existing pool design (P L188-201); the capsule design does not add tenant isolation.

### 8.4 Product consistency

- **H §5:** direct path conflict (PRD-01). Must be fixed before M1.
- **H §6:** no third guard, no security checklist, no diff sha/evidence rules for the new surface.
- **H §7:** E2E is still "machine A to machine B", not platform HTTP/MCP; no routes/scopes.
- **H §1/§8:** five version locations are not extended to the new protocol majors; no manifest/package check for capsule artifacts.
- **Capability parity:** the claimed test does not exist; the registry lacks scopes, errors and versioning.
- **Upgrade/rollback/uninstall:** schema downgrade, slot pinning and uninstall/retention semantics are undefined and conflict with H §7.1.8.

---

## 9. Document line map (for quick verification)

| Topic | D1 location | D2 location |
| --- | --- | --- |
| Status / pause | L3-5 | L3-5 |
| "Runs from directory alone" | L57-58 | L45-46 |
| Non-goals (container isolation, retention) | L64-68 | L50-54 |
| Local layout | L72-90 | L56-76 |
| Capsule layout | L111-123 | L88-100 |
| `sandbox.json` fields | L125-129 | L100 |
| Receipt / sha chain | L131-146 | L102-108 |
| Input migration | L148-156 | L110-112 |
| Operator slicing / platforms | L160-170 | L114-118 |
| Pool manifest / `urls` / `proxy` | L174-201 | L120-139 |
| Step execution | L203-217 | L141-153 |
| Recovery / cancellation | L219-228 | L155-159 |
| Remote execution / accept | L230-252 | L161-170 |
| Install / upgrade / uninstall | L254-263 | L172-176 |
| Operator releases | L265-275 | L178-183 |
| Capability parity | L277-297 | L185-201 |
| Isolation levels | L299-305 | L203-207 |
| Compatibility | L307-314 | L209-216 |
| Milestones | L316-326 | L218-224 |
| Acceptance | L328-339 | L226-233 |
| Out of scope | L341-345 | L235-239 |
| Open decisions | L347-351 | L241-245 |

Chinese mirror check: section numbering and claims match D1; no extra security/ops content was found in D2. If D1 is revised, D2 must be regenerated in the same change. The only divergence is terminology ("胶囊" vs capsule) and line numbers; findings apply equally.

---

## 10. Recommendation summary

1. **Do not sign off the design as "final draft".** Convert §0-§22 into a design plus a security/operations annex (the chapters in §6), or explicitly mark the current document as a capability sketch.
2. **Fix the layout first (P0-A).** It is cheap now and expensive after M1 code exists.
3. **Make signed metadata a P0 prerequisite (P0-B/SUP-01).** Without it, every hash in the document is decoration.
4. **Add verify-before-execute and SDK isolation (P0-C/P0-D).** These are implementation rules, not future work.
5. **Do not expose a remote listener until the transport/auth/token design (P0-E) and L2/trust policy (SEC-01) exist.**
6. **Add quotas/GC/lease (P0-F/OPS-01/OPS-03) to M1, not M5.** They determine the on-disk contract.
7. **Extend the guard process (PRD-02).** A security guard with a capsule threat model and CF-1..CF-12 is the minimum evidence for M5.
8. **Keep the good parts:** protocol majors, single-writer receipt, content-addressed pool, explicit platform failure, capability registry. They are the right skeleton; they need a trust and operations layer.

---

## Appendix A — Review commands and observations

```text
# snapshot
git -C /home/gavin/Operon log -3 --format='%h %ci %s'
# 629cc29d9 2026-12-10 01:11:16 +0800 Clarify workspace and sandbox boundaries
# 10543e697 2026-12-10 01:07:51 +0800 Record provisioning recipes for capsule runners
# 20d9cf69f 2026-12-10 01:06:17 +0800 Add the Operon Studio 6.0.0 delivery report

git status --porcelain
#  M docs/design/sandbox-capsule.md
# ?? docs/coverage/guard-adversarial-2026-12-10.md
# ?? docs/coverage/guard-api-2026-12-10.md
# ?? docs/coverage/guard-release-2026-12-10.md
# ?? docs/design/sandbox-capsule.zh-CN.md

# no implementation of the capsule protocol exists yet
grep -rn 'accept_token|capsule|sha_chain|sandbox_id' --include='*.py' .
# (no matches)

# the claimed parity test does not exist
ls tests/test_capability_parity.py
# ls: cannot access 'tests/test_capability_parity.py': No such file or directory

# current remote transport invariant
sed -n '1p' src/web/remote_api.py
# """Local desktop endpoints; all remote operations travel over authenticated SSH."""

# bootstrap token is returned without authentication
sed -n '151,168p' src/web/api.py
# @app.get("/api/bootstrap") ... return {"token": token, ...}
```

No source, test, or existing document was modified. This report was created at `docs/coverage/arch-review-risk-2026-12-10.md`.

## Appendix B — Severity distribution

| Severity | Count | IDs |
| --- | --- | --- |
| P0 | 7 | SEC-01, SEC-02, SEC-03, SEC-04, SUP-01, OPS-01, PRD-01 |
| P1 | 22 | SEC-05..SEC-10, SUP-02..SUP-05, OPS-02..OPS-08, PRD-02..PRD-06 |
| P2 | 12 | SEC-11, SEC-12, SUP-06, SUP-07, OPS-09, OPS-10, PRD-07..PRD-12 |

(Counts include only the rows in §2; the table is the authoritative register.)
