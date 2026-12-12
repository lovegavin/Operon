# Provisioning Protocol v1 (draft)

> **6.0.0 停用**：安装/部署不是线协议，归入技术报告部署章；本文件保留为历史记录。
> Canonical English text. The Chinese translation is [PROVISION-v1.zh.md](PROVISION-v1.zh.md).

## Structure

```
<install root>/
├── root/                Fixed root: shared across versions; installs never replace it and tree deletion never removes it
├── assets/              Assets shipped with the package (shared at root level)
├── versions/<name>/     Version tree: code, libraries, registry; several may coexist as peers
├── workspace/           Workspace: belongs to no tree
├── pool/                The single pool gateway directory and state (one gateway per install root)
├── run/                 Run registry and leases:
│                        run/processes/<tree_fp>.json
│                        run/trees/<tree_fp>.lock
└── trees.json           Tree identity and installation records (no state, no current)
```

The topology is a single chain: the gateway is unique and trees are not network endpoints:

```
Client (CLI / Studio / remote operations)
        │
        ▼
pool gateway (exactly one per install root; directory pool/, state pool/gateway.json)
        │  routes to executors by tree_fp
        ▼
execution trees (several per root, peers, may run concurrently)
```

Trees are **not interconnected**: tree-to-tree direct connections are not supported, and neither is bypassing the gateway to connect directly to a tree process. Several trees under the same root each establish their own executors, leases and working directories under the same gateway, without excluding one another.

> Status: draft, first written in Chinese, no English frozen artifact yet; not a basis for the frozen specification; clauses to be finalized after cross-checking with the implementation.
> Drafted: 2026-12-11. Basis: `docs/OPERON_TECH_REPORT.md` §2.1 and Appendices A.1–A.3, Appendix C.

This document specifies the on-disk ownership and lifecycle of one installation: where it is installed, how it is installed, how it is removed, and how a broken installation is diagnosed. "The report" in this text always means `docs/OPERON_TECH_REPORT.md`; any clause the report does not state and this draft cannot verify is marked "to be determined", never filled in with a guessed value.

## 1. Scope

- Covered: the layout of the installation root — the fixed root `root/`, version trees `versions/<name>/`, the workspace `workspace/` (sibling to `versions/`), the single pool gateway `pool/`, the run registry `run/`, and the multi-tree records of the registry `trees.json`.
- Covered: deletion of a tree directory, relocation of the whole installation root, and uninstall (deleting the entire installation root).
- Not covered: the `current` link. The installer's junction belongs to another product; this protocol does not define it, does not re-select it and does not depend on it; trees have no notion of "current".
- Not covered: operator semantics and operator declaration migration (see the operator SDK protocol `OPERATOR-SDK-v4.md`).
- Not covered: the in-slot file layout, import allowlist and step I/O (see the run slot protocol `SLOT-ABI-v1.md`).
- Not covered: the capsule internal layout, plans and receipt chain (see the capsule manifest and receipt state protocol).

## 2. Terminology

- Installation root: a directory chosen by the user; everything belonging to one installation lives beneath it, and one lifecycle runs from install to uninstall (report §2.1).
- Fixed root (fixed root, `root/`): the part of the installation root shared across versions; not replaced by an install, not deleted when a tree is removed, cleared only by uninstall (report §2.1, A.1).
- Version tree (version tree, `versions/<app_version>-<tree_fp>/`): one executable copy of the application; one copy stored per install, several may coexist (report §2.1).
- Workspace (workspace, `workspace/`): the layer holding user data, sibling to `versions/` and belonging to no tree; the installer only creates it as an empty directory (report §2.1, A.3).
- Registry (registry, `trees.json`): the authoritative record of tree identity and installation information; each tree's record contains only identity and installation information (`tree_fp`, `name`, `root_fp`, `version`, `payload_tag`, `payload_sha256`, `path`, `created_at`, `installed_at`, `source`, `bytes`), with no status field and no field pointing at a "current tree" (report A.1, A.2).
- Tree fingerprint (tree_fp): the unique identity of a tree, computed as `tree_fp = "tf-" + sha256(root fingerprint + "\n" + app version + "\n" + installed_at)[:32]`, where `installed_at` is UTC ISO-8601 with microseconds. The root fingerprint is `"root:" + sha256("root-v1\n" + normalized root path + "\n" + root ID)[:32]`: it is determined by both the root path and the root ID, and the gateway and its trees share that one root identity. The root ID lives in `<root>/data/root_id`; an existing root that only has `data/machine_id` reuses that value instead of generating a new one. A version may therefore be installed several times in one root: a different timestamp gives a different `tree_fp`, and identical payloads are no longer deduplicated. `install_uuid` is still written into `installation.json` as an audit field, but no longer participates in `tree_fp` (report A.2).
- Pool gateway: the **single** dispatch and admission entry point of each installation root, with directory `pool/` and state `pool/gateway.json`; clients connect only to it, never to a tree.
- Run binding: a run/heartbeat/receipt explicitly records `tree_fp`; a tree is not a routing source outside this option, and deciding routing "by version" or "by current tree" is forbidden.

## 3. Layout and invariants

- `root/` must be the part that an install does not replace and tree deletion does not touch; the report calls it the "minimal non-replaceable unit". Creating another `root/` inside a version tree is forbidden — for isolation, use another installation root (report A.1).
- Version tree names must be unique: under one installation root each `versions/<name>` corresponds to exactly one registered tree; a tree's identity is `tree_fp`, not the directory name, so a resolver must read the tree's `installation.json` and must not infer identity from the directory name (report A.2).
- **Trees are peers in every respect**: installed trees have no `active`/`retired` status and no "current tree"; any tree must be listable, verifiable, runnable and removable, and several trees of the same version **coexist and can run at the same time**, without excluding one another (report §2.1).
- Two trees re-packaged from the same version's payload must be distinguished by `tree_fp` and allowed to coexist; reinstalling the same payload is not an idempotent reuse but a new tree (a new installation timestamp produces a new `tree_fp`), and the trees are equally usable and never overwrite each other (report §2.1).
- A run must bind to one tree: `operon run … [--tree <tree_fp>]`, and HTTP/Web run endpoints take `tree_fp` in the body; it may be omitted when only one tree is installed (the single tree is selected automatically), but when several trees are installed and no `--tree` is given it must fail with `tree_required` and list the available trees. Wording where "the version/current tree decides routing" must not reappear.
- Runtime state must be isolated per tree: process records `run/processes/<tree_fp>.json` and leases `run/trees/<tree_fp>.lock` are separated by `tree_fp`; executors, leases, working directories and admission records inside the gateway are distinguished by `(tree_fp, run_id)`. Two trees of the same version therefore never overwrite each other's worker, working directory or admission.
- The gateway must be unique: one installation root has exactly one `pool/` gateway; "one gateway per tree" and direct tree-to-tree connections are forbidden; a tree is not a network endpoint.
- Dispatch selects a tree by capability, not by status: with `target=self` (dispatch to this root's gateway), the gateway selects one of this root's executable trees according to slot ABI, environment and asset readiness, and writes the selected `tree_fp` explicitly into the receipt and job record; dispatching to the gateway itself does not leave the machine. An explicit `--tree`/body `tree_fp` takes precedence over capability selection, and the two must not be confused.
- The workspace must not be lost when a version tree is replaced: `workspace/` is a sibling of `versions/`; the installer must treat it as "create an empty directory only" and must not move, read or delete existing data (report §2.1, A.3).
- The installation root may be relocated as a whole: existing trees keep their original `tree_fp` and are not recomputed when the root path changes; trees installed after relocation use the root fingerprint of the new path. How the registry's `path` and `install_root` fields are rewritten after relocation — to be determined (report A.2).
- The fixed root must be shared across versions: all trees under one installation root share the same `root/`, so dependencies and resources are root-level; slots must live with the tree (`versions/<name>/slots/`) and root-level slots are forbidden (report A.1).
- Recognizing an installation root requires two facts to hold at once: only when both `trees.json` and `root/installation.json` exist is it a "used, valid installation root"; if only one exists or neither does, it must be treated as a new installation root (report A.1).

## 4. Installation flow

The order of report A.3; installation must not start or terminate any process.

1. Identify the installation root: both `trees.json` and `root/installation.json` present = used root, otherwise = new root (report A.1, A.3).
2. A new root must first pass admission; if any condition fails, abort with the error `install_path_conflict` ("installation path unavailable"): the path must contain only ASCII and must not be UNC; none of the seven secondary names `trees.json`, `versions`, `root`, `assets`, `pool`, `run`, `workspace` may already exist (report A.1).
3. Create/confirm the `root/` structure and place the payload assets shipped with the package into `assets/` (report A.1, A.3).
4. Unpack into a staging directory → verify → atomically rename to `versions/<name>/` (report §2.3); the staging directory's path, naming and cleanup timing — to be determined.
5. Compute the payload digest, the installation timestamp (UTC microseconds), the root fingerprint and `tree_fp`, generate `install_uuid` as an audit field, and write this tree's `installation.json` (report A.3).
6. Register in `trees.json`: append only this tree's identity and installation record, write no state/current, and re-select no pointer. When reading an old `trees.json`, state/current fields must be ignored, with no migration and no error (report A.2, A.3).
7. A failure must leave no half tree and no "half installed" registry entry; writes must follow "write a temporary file → fsync → read back and compare the hash → atomic rename", and abort if the comparison fails (report §2.3, A.13). Apart from the admission error `install_path_conflict`, the failure codes of each step — to be determined.

## 5. Deletion and uninstall

- Delete one tree (`operon tree remove <tree_fp> --confirm <tree_fp>`): any tree may be deleted; retired is not required, and there is no "re-select current after deletion". If the tree still has live processes, leases or unfinished runs, the default must refuse in one sentence and list what is still running; only `--force` permits deletion, and it must record a warning.
- The deletion order must be: stop the tree's server / MCP adapter / endpoint → remove launchers and shortcuts → delete `run/processes/<tree_fp>.json`, `run/trees/<tree_fp>.lock` → delete `versions/<name>` → remove the `trees.json` record; `root/`, `assets/`, `pool/`, `workspace/` and other trees must be left untouched (report A.3).
- Deleting the last tree: must be allowed; when nothing remains the installation root must be kept (`root/`, `assets/`, `workspace/`, `pool/` still present), and asking or deleting the root along with it is forbidden (report A.3).
- Uninstall (`operon uninstall` / the installer): must delete the entire installation root (all trees + `versions/` + `root/` + `assets/` + `pool/` + `run/` + `workspace/` + `trees.json`); the precondition is that no tree under that installation root is running, otherwise refuse and list them; one confirmation dialog must be shown, itemizing the receipts, capsules, libraries, environments and workspace that will be lost; `--keep-workspace` keeps only `workspace/` (report A.3).
- Uninstall is not a variant of "delete one tree", nor an expansion of deletion authority; its scope must be given explicitly (report §2.3, A.3).

## 6. Self-check

- The default self-check must be read-only: it changes not one byte and only produces findings (report A.13).
- The self-check must use `root/layout.json` as the baseline: compare existence first, then verify content; if the manifest itself cannot be parsed, the root is considered corrupt (report A.13).
- The result must be `{"status":"ok|degraded|broken","findings":[...]}`, with exit code `0`=ok, `1`=degraded, `2`=broken; `broken` must refuse at startup and report `install_root_corrupt` (report A.13).
- `--repair` can repair (each must be rebuildable from a more trusted source): missing empty directories, `staging/` and `trash/` leftovers, a missing or corrupt generation, and `selfcheck.last.json` itself (report A.13).
- `--repair` cannot repair, and only reports: unparseable `trees.json`, `trees.json` inconsistent with the on-disk tree directories, conflicting `root/installation.json`, modified payload/library/receipt/`root/keys`/user data (report A.13).
- Repair must follow "stage first, then atomically swap in", roll back as a whole on failure, and must not delete user data (report A.13); repair's exit codes and the idempotency of repeated runs — to be determined.

## 7. Compatibility

- Compatibility must be determined only by protocol major: the three version identifiers `SLOT_ABI`, `CAPSULE_SCHEMA`, `REMOTE_PROTOCOL` define the protocol surface; upgrading either side need not synchronize the other, as long as both sides declare the same protocol major (report §1.2).
- Protocol major mismatch: execution must not proceed; where exactly the check rejects and which failure code is used — to be determined.
- Slot ABI mismatch: recorded with the existing error code `slot_abi_violation` of the run slot protocol `SLOT-ABI-v1.md`; this draft does not restate its decision conditions.
- SDK generation mismatch: capsules do not carry an SDK, slots carry their own SDK slice; language packs declared on v4 descriptors keep `minimum_sdk: "3.5.0"` (`OPERATOR-SDK-v4.md`). Behavior when the SDK generation differs from the slot `slot_version` — to be determined.
- App version mismatch must not gate execution: only warn and record `executed_by` (report §1.2).
- Slots must live with the tree and root-level slots are forbidden; the old layout (`data/slots/`) must not be recognized and must not be migrated (report A.1).

## 8. Undetermined clauses

1. The path, naming and cleanup timing of the staging directory (§4 step 4).
2. The list of external failure codes when an installation step (unpack, verify, rename, register) fails; all are to be determined except `install_path_conflict` (§4 step 7).
3. Whether the `path` and `install_root` fields in `trees.json` are rewritten after the whole installation root is relocated (§3).
4. The mutual exclusion mechanism when two trees are installed concurrently on the same installation root, and the atomicity guarantee for writes to `trees.json` (report A.3 says only "same transaction", not lock).
5. The cleanup boundary for other related records under `run/` and `pool/` when deleting a tree, besides `run/processes/<tree_fp>.json` and `run/trees/<tree_fp>.lock` (§5).
6. The exit codes of `--repair` and the idempotency of repeated runs (§6).
7. The failure codes and message text when protocol major, slot ABI and SDK generation are inconsistent (§7).
8. Terminology divergence: §3 of this draft follows "fixed root / minimal non-replaceable unit" from report §2.1 and A.1; an earlier draft wrote `root/` as "minimal replaceable unit"; this must be unified before finalization (§3).
9. How the product discovers and lists other installation roots when several installation roots coexist (the report says only "multiple are allowed, not recommended", and gives no discovery mechanism).
10. The external presentation and verification entry point for the tree fingerprint (the report gives only the formula, not a query interface).
11. The ordering and fallback rules of capability dispatch (§3): how trees are ordered when several executable trees satisfy the capability at the same time, and whether the caller may audit and then re-order the selected `tree_fp` — to be determined.
