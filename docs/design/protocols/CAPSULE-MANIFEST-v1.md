# CAPSULE-MANIFEST-v1 (normative)

Status: frozen at 2.5 (owner sign-off 2026-12-10, D6); revision 2.5a (2026-12-11) adds the
result capsule (section 9, see the revision notes at the end). Normative language: MUST / MUST NOT / SHOULD.
Scope: capsule identity, path grammar, canonical encoding and verification expectations.
No implementation may start until this spec, RECEIPT-STATE-v1, SLOT-ABI-v1,
REMOTE-CAPSULE-v1 and ASSET-MANIFEST-v1 are signed (design doc section 22).

## 1. Two trees

A capsule has exactly two trees.

- **Plan tree (immutable).** Everything the step runtime needs: `manifest.json`,
  `graph.json`, `inputs/**`, `operators/**`, `environment.lock.json`, `params/**`.
  Steps MUST NOT write here. The SDK is not part of the plan tree: it is slot-owned
  (SLOT-ABI-v1 section 1) and the manifest records only its required digest.
- **Run tree (mutable).** `runs/**` (step outputs, step memory), `tmp/**`.
- **Control area (not content).** `.operon/control.json`, `.operon/locks/**`. The anchor of
  the signed receipt chain lives in the executing tree's `data/history/runs/<run_id>/`
  (RECEIPT-STATE-v1 §1) and MUST NOT travel inside a capsule. A run tree MAY — and a
  returned result capsule (section 9) MUST — carry exactly one delivery copy per run at
  `runs/<run_id>/receipt.json` (schema `capsule-run-receipt/1`). The copy is a delivery
  record, not the anchor: it is unsigned, excluded from `tree_sha256`, and never part of
  `plan_sha256`.

## 2. Digests (exactly five, with precedence)

| Name | Computed over | Stored where | Authority |
| --- | --- | --- | --- |
| `plan_sha256` | plan tree, CAPSULE-PATH-v1 rules | outside capsule | identity |
| `content_sha256` | plan tree, recomputed at observation time | identity record | observation |
| `archive_sha256` | tar.gz bytes on disk | identity record, transfer | transport only |
| `tree_sha256` | plan + run tree (checkpoints) | receipt/anchor | progress |
| `step_sha256` | one step's declared outputs | receipt | resume |

`capsule_id` MUST be the string `sbx1_` followed by `plan_sha256` (lowercase hex); it is derived, never stored.

`manifest.json` MUST NOT contain `capsule_id`, `plan_sha256`, `content_sha256`,
`archive_sha256` or any digest of itself. Identity is derived, never self-declared; the
identity record (section 3), owned by the creating application, holds the expected values.

## 3. Identity record (expected values live outside the capsule)

The application writes `<workspace>/.studio/capsules/<capsule_id>/identity.json`
(atomically) at build or import time:

```
{schema:"capsule-identity/1", capsule_id, plan_sha256, archive_sha256, size,
 created_at, created_by, trust:"built-local"|"imported"|"returned", slot_abi}
```

Verification compares a recomputed `plan_sha256` with this record. `.sha/` directories are
abolished: no expected value may be stored inside the capsule.

## 4. Verification points (fail closed)

1. Before the capsule is opened for execution.
2. Before each step executes: recompute the plan digest of that step's operator slice,
   `params/<step>` and `inputs/<step>`; mismatch -> `capsule_identity_mismatch`.
3. After `import_capsule` / `capsule.return`: recompute; a `returned` capsule whose plan
   digest differs from the sender's recorded value MUST be rejected
   (`capsule_content_violation`), never "accepted with a warning".
4. After a result capsule returns (section 9): the plan digest MUST equal the identity value
   the builder recorded before submission, every returned run tree MUST re-hash to its
   `tree_sha256` (receipt excluded), and every recorded output MUST match; a missing,
   incomplete or mismatched run tree is rejected with `capsule_return_invalid`. Fail closed.

Trust levels are honest: `built-local` is the only level that can be trusted without
external authentication. `returned` is untrusted input; `imported` requires explicit user
confirmation and is recorded as such.

## 5. CAPSULE-PATH-v1 (path grammar)

Every entry name MUST satisfy all of:

- UTF-8, NFC normalised, no NUL, no backslash, no drive prefix, no leading `/`;
- components not `.` or `..`; no empty component; at most 240 bytes per component and
  1200 bytes total;
- no name that is reserved on Windows (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`)
  with or without extension, no trailing dot or space, no `:` in any component;
- no entry whose NFC-casefolded path collides with another entry (checked on all entry
  kinds, including on Windows where the filesystem is case-insensitive);
- regular files and directories only. Symlinks, junctions, hard links, devices, sockets,
  sparse files and alternate data streams are rejected (`capsule_path_rejected`);
- file modes normalised to the constant 0644; the executable bit is not part of capsule
  identity, so a capsule built on Windows, Linux or a network mount digests identically.
  setuid/setgid/sticky bits are ignored and MUST NOT be materialised.

## 6. Canonical encoding

Manifests and identity records use RFC 8785 JCS. Duplicate keys are an error
(`manifest_duplicate_key`). Digests are SHA-256 lowercase hex.

The plan digest is:

```
H( "CAPSULE-MANIFEST-v1\n" ||
   concat( for entry in entries sorted by path bytes:
             path || "\0" || type || "\0" || mode || "\0" || sha256(content) || "\n" ) )
```

where `type` is `f` or `d`, mode is the constant `0644` for files and `0755d` for
directories, directories carry the digest of their child listing entry (`d:<count>`), and the
sort is byte-wise on the NFC-encoded path.  Archives carry the same constant modes so an
extracted plan recomputes the sender's digest on any host.

## 7. manifest.json (no digests of itself)

```
{schema:"capsule-manifest/1", capsule:{created_by, created_at, tool_version},
 graph_sha256, steps:[{step_id, operator, operator_sha256, params_sha256,
 inputs_sha256, effects:"pure"|"idempotent"|"external"}],
 slots:[{slot_abi, min_slot_version, platform}], sdk:{required_sdk_sha256},
 environment_lock_sha256,
 required_slots:[{slot_abi, min_slot_version, platform}],
 required_dependencies:["<dependency id>"], required_resources:["<resource id>"]}
```

`effects` is declared by the operator catalogue and copied here at build time; the receipt
machine (RECEIPT-STATE-v1) uses it. `required_sdk_sha256` is a requirement, not a shipped
tree: the receiver must present a slot whose `sdk/` tree hash equals it, otherwise
`needs_slot`. `required_slots`, `required_dependencies` and `required_resources` are the
capsule's declared requirements (D22): build derives them from the slots argument and
`environment.lock.json`; admission validates them at submission time and rejects with
`needs_slot` / `dependency_not_available` / `resource_unavailable`. They are declarations,
not evidence of the executor's installation: sandbox init never validates them.

## 8. Test vectors (required in `tests/fixtures/protocols/`)

- V1: empty manifest + one 0644 file -> stable digest on Windows and Linux.
- V2: two entries `A.txt` / `a.txt` -> `capsule_path_rejected` on every platform.
- V3: macOS-created NFD name -> normalised then accepted, digest equal to NFC-built twin.
- V4: PAX long name with `..` -> `capsule_path_rejected`.
- V5: modified operator, unchanged `.sha`-less capsule -> `capsule_identity_mismatch`.


## 9. Result capsule (returned)

A *result capsule* is the same capsule after it has run on another tree: the builder submits
it, the executor runs it, and the builder pulls the result back inside the session that
submitted it. The executor never connects back to the builder.

1. **Plan tree unchanged.** A result capsule keeps `capsule_id = sbx1_<plan_sha256>`. The
   executor MUST NOT write anything under `plan/`; the returned archive's plan digest MUST
   equal the identity value the builder recorded before submission.
2. **Run tree returned.** The archive carries the run tree(s) under `runs/<run_id>/` exactly
   as they exist on the executor, with one delivery copy per run at
   `runs/<run_id>/receipt.json` (schema `capsule-run-receipt/1`: `run_id`, `status`,
   `outputs[]`, `records`, `tree_sha256`). The builder MUST recompute `tree_sha256` with the
   receipt excluded and re-check every output digest.
3. **Anchor stays at the executor.** `runs/<run_id>/receipt.json` is a delivery copy, not the
   signed chain: the authoritative anchor remains the executor's
   `data/history/runs/<run_id>/` (RECEIPT-STATE-v1 section 1). When the executor answers,
   `remote receipt` reads the anchor; otherwise the builder falls back to the copy.
4. **Archive digest.** `archive_sha256` is computed over the tar.gz that contains the plan
   tree plus the returned run trees, so it covers both. `plan_sha256` is computed over the
   plan tree only and MUST NOT change when a run is added.
5. **Identity.** The builder imports the result as `trust="returned"` and records the
   executor name and job id as its source. A returned capsule whose plan digest differs from
   the recorded one is `capsule_content_violation`; an unverifiable run tree is
   `capsule_return_invalid`.
6. **Limit.** The executor refuses to return an archive larger than 64 MiB
   (`archive_too_large`, HTTP 413). It MUST NOT truncate the archive or drop run content
   silently.
7. **One way.** Returning is a pull by the builder (`capsule_archive`, then
   `operon remote capsule-fetch`), never a callback, webhook, polling loop or reverse SSH
   from the executor.

## Revision notes

- **2.5a (2026-12-11).** Section 1 no longer forbids every receipt artefact inside a capsule:
  the signed receipt anchor still lives in the executing tree's
  `data/history/runs/<run_id>/`, while the run tree MUST carry one delivery copy at
  `runs/<run_id>/receipt.json` so a returned result capsule is auditable offline. New section
  is the result capsule: plan tree unchanged, run tree returned, `trust="returned"`, 64 MiB
  archive limit, one-way pull. RECEIPT-STATE-v1 is unchanged.
