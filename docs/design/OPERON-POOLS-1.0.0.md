# Operon 1.0.0 — Seven Domain Pools and Visibility

Status: normative clarification, 2026-12-16; remote boundary amended
2026-12-17. It records the user's final local root pool definition: asset plans
are account-managed as well as capsules, graphs and receipts. Each pool belongs
to its root, and each root is administered only by its own accounts. For the
cross-root boundary, `docs/design/REMOTE-EXECUTION-MODEL-1.0.0.md` is
normative and supersedes the earlier remote-pool text.

## 1. Scope

A root has seven domain-object pools:

| Pool | Contents | Logical scope | Read / reuse | Change |
| --- | --- | --- | --- | --- |
| operator library | installed operator libraries | root-wide | every authenticated root account | existing root-admin / ticket rules |
| asset plan | saved asset plans and their extracted dependency/resource requirements | per-account folder | owner; root administrators also see every account's plans | owner or root administrator |
| slot | installed slot packages | root-wide | every authenticated root account | existing root-admin / ticket rules |
| asset | installed materialized assets | root-wide | plans and runs may query or reuse them | existing installation authority and tickets |
| capsule | frozen executable capsule documents | per-account folder | owner; root administrators also see every account's capsules | owner or root administrator |
| graph | saved graph documents | per-account folder | owner; root administrators also see every account's graphs | owner or root administrator |
| receipt | receipts, task records and their consoles | per-account folder | submitter; root administrators also see every account's records | append-only runtime records; no rewrite API |

“Root administrator” means an active account with role `owner` or `admin`.
There may be several administrators; every one sees every account's asset
plans, capsules, graphs, tasks and receipts. An ordinary `agent` account sees
only its own logical folder in those four pools and cannot enumerate or open
another account's objects. This is logical partitioning by stored ownership,
not a requirement to split the data into separate on-disk databases.

These pools are local-root objects. Selecting a compute target for a run does
not change the management scope: no cross-root call lists another root's
asset-plan, capsule, graph, library, slot or receipt pool, and no pool is
uploaded or deployed to a peer. A peer receives only the capsule supplied by
the initiator of a `remote.run` execution.

## 2. Asset plans are account-managed on their local root

Every authenticated account can extract an asset plan from an installed
operator library or from a capsule into its local root. Extraction creates a
plan owned by that authenticated account on that root. It must not require
administrator status merely to create a plan. The ordinary account can query
whether its own plan's resources are complete.

An ordinary account sees and uses only its own plans. Root administrators see
every account's plans as well as their own. For asset plans, visibility is
editability: anyone who can see a plan can modify it. Saving an edited version
or deleting a plan follows the same boundary; edits must not forge authorship.
`created_by`, capsule origin and plan digest remain the saved plan's
provenance. Task and receipt attribution always records the account that
submitted the operation.

The right to order completion of missing resources is local to that root:

- An ordinary account may extract and query completeness on its local root,
  but cannot command an administrator-only asset completion/deployment path.
- A root administrator on this root may also command completion of missing
  resources.
- Administrator status is scoped to its own root and is never inherited by a
  peer. A peer root never accepts an asset plan as part of a cross-root run.

A cross-root run transfers an executable capsule, never an asset plan or a
resource deployment. Any missing requirement is reported by target preflight
in the receipt. Repair happens only on the target by a local administrator;
the initiator may then retry the run.

## 3. Non-pool control and runtime records

Accounts, sessions, MCP tokens, remote profiles, tickets, the module catalog,
run journals and the private input workspace are not additional domain
resource pools. They remain in dedicated control-plane or runtime storage
with their existing per-command authorization. A root-wide catalog is
read-visible where needed for use; it does not grant mutation rights.

## 4. Required checks

- An owner and a second administrator both see the same capsule, graph and
  receipt belonging to either account; one ordinary account cannot see
  another ordinary account's.
- Administrator receipt detail includes real task progress and console; an
  ordinary account receives no cross-account records.
- Agent A's asset plans are extractable from a library or capsule on the
  local root; Agent B cannot list, load, overwrite or delete Agent A's plans
  there, while a local root administrator can see and modify them.
- A plan owned by an ordinary account can query local resource completeness;
  the ordinary account cannot invoke completion/deploy. The same flow with a
  local administrator of that root can proceed to completion.
- Root-administrator status is scoped to its own root and grants no
  management authority on a peer. No asset-plan pool operation crosses roots.

## 5. Delegated records are native originals on both roots

Delegation is a relation between first-class records, not a transfer or a
primary/secondary hierarchy. When work is delegated to another root, the
initiating and executing roots each keep native original records: the
initiator has the original request and its locally visible capsule, task and
receipt view; the executor has the original record of the execution it
actually performed. Neither side is called a copy, primary, or derivative.

The shared `delegation_id` (also exposed as `correlation_id`) links the two
records without changing immutable IDs or content hashes. The read-only sidecar
under `data/delegations/<kind>/<item_id>.json` (`schema: delegation/1`)
records the initiating account/root, the executing account/root, the related
local item and receipt/revision references. Its provenance describes the
origin of a native record and who ran it; it does not transfer logical
ownership. The initiating account remains the owner/requester, the executor
is the entrusted runner, and both records remain visible according to the
per-account rules of the root that owns that record.
