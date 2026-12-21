# Remote execution model — 1.0.0

Status: normative design, 2026-12-17. This supersedes remote administration
behaviour from earlier 1.0.0 builds. Implementation and acceptance evidence
must be rebuilt for this model.

## Boundary

A root owns its slots, operator libraries, assets, plans, graphs, capsules and
receipts. Cross-root management is not a feature. Each root is administered
only by a local account signed in to that root. The cross-root transport is a
compute-execution protocol; its only user capability is running a capsule
supplied by the initiating root.

The initiating root alone packs capsules. The receiving root does not expose
its slot/library/asset inventories, plans, graphs, capsule pool or files to the
initiator. Any internal compatibility check during preassembly returns only a
boolean/reason and receipt data, never an inventory dump or asset plan.

## Run

Explicit target: check capsule slot references against the target, preassemble
its environment, upload the initiating root's capsule, execute, and record the
run and receipt on each side with one delegation_id.

No target: evaluate candidate roots for slot compatibility and preassembly,
then choose among ready candidates by compute score and run there.

## Missing resources

Preassembly records missing requirements in the receipt. It never returns or
transfers an asset plan and never installs or deploys on the target. An admin
who wants to repair the target receives the capsule out of band, logs in to the
target directly, generates an asset plan from that capsule in the target's
local Studio and installs it there.

## Receipt is the operation log

A receipt is not a summary written after the fact. It is the operation log,
started and written at the initiating root during preflight before any remote
execution begins. The same log records which roots were checked, which slot
and asset requirements matched, and which resources were missing. If execution
continues on a target root, that root continues the same log with its own
preflight and execution entries. A preflight that stops before execution still
leaves the real, readable receipt. Transferring the log does not transfer an
asset plan, inventory or other root-owned management data. A `run.start` log
must name the requested capsule; a caller-supplied log naming another capsule
is rejected with `operation_log_identity_mismatch` before it is saved.

The `origin_root_id` recorded in the operation log is caller-flow context
bound to the account and capsule. A remote receiver cannot independently
authenticate an arbitrary origin root ID. It is not cryptographic proof of
origin and must not be described as independently authenticated identity.

## Studio

Every management page is local-root only. Assets supports library-derived and
capsule-derived plans, viewing/editing, item deletion, local comparison and
installation. Slots, operator libraries, graphs and capsules show local data
only. The target selector during a run is an execution location, not a
management scope.
