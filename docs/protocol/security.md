# OperonSI security protocol

This protocol applies to every root and every account. Read it with the
[identity](identity.md) and [remote connection](remote-connection.md)
protocols. Enforce permissions at the service accepting each operation.
The client, a displayed menu, a local address and a forwarded connection
cannot grant authority. Never accept a role, username or workspace boundary
from a request as proof of ownership.

## Identity and scope

Require a live account on the serving root for workspace operations.
For HTTP, return 401 for missing or invalid authentication and 403 for
denied access. A successful login authorizes only the operations of that
account. Check the active role, account creation identity, root identity,
credential scope and required confirmation again when committing a change.
Revoke stale sessions when required by the identity protocol. A recreated
name receives a fresh workspace, fresh settings and unlimited initial limits.
An MCP credential including `@all` cannot enlarge the account's authority.

| Resource or action | User | Admin | Admin with ownership |
| --- | --- | --- | --- |
| Manage the caller's private workspace | Yes | Yes | Yes |
| Open another account's workspace or read its files | No | No | No |
| Manage the root workspace shared by maintainers | No | Yes | Yes |
| Inspect the caller's usage and five limits | Yes | Yes | Yes |
| Set ordinary account limits | No | Yes | Yes |
| Read service secrets or browse the host through the workspace | No | No | No |
| Install libraries, deploy an asset plan or update the root | No | Yes | Yes |
| Manage administrator accounts and their limits | No | No | Yes |
| Uninstall through the application | No | No | No |

The [identity protocol](identity.md) defines the complete list of management
actions and the separate confirmation rules. Never expose another account's
file names or contents through usage reports, task messages or receipts.

## File access

Resolve each personal workspace under `<data>/workspaces` using the verified
account creation identity. Keep the shared maintenance directory at
`<data>/root-workspace`. It is a sibling of private workspace storage.
Neither directory grants access to its parent, the installation, internal
account records, tokens, service configuration or arbitrary host paths.
An authorized OS operator may stage offline packages in the shared directory.
Reading a package, saving a plan or uploading a file never installs or executes it.
Apply ordinary package verification, approval and installation rules separately.

Apply the same checks to GUI actions, typed paths, CLI, API, MCP, graph
bindings, queued work, reviewed material and repeated execution.
Check each path component before use. Reject parent traversal outside the
authorized tree, aliases across roots, device names, alternate data streams,
symbolic links, junctions, reparse points and unexpected hard links. Pin
directories and check the opened file's identity. The controlled asset
publisher may verify an existing hard link to the same digest in the managed
asset store. This exception grants no general file access. Never use stale bindings as authority. Require the user to bind a permitted
file again if the old path falls outside the workspace.

The graphical manager lists names, types and sizes. It has no content preview.
Only the workspace command view previews text. It follows the serving OS's
file command conventions. Map supported commands to checked file operations.
Do not execute a system shell, programs, scripts, pipelines or substitutions.
Both views share the same workspace boundaries. The OS may further deny an
operation. These rules govern application access. An operator with independent
OS access must protect the service account and installation separately.

## Protected directories and selection

Create the following skeleton on provisioning and fill missing directories
on existing accounts. Fail on collisions with files or unsafe filesystem
objects. Never delete, replace, move or rename a skeleton directory.

| Address | Protected directories |
| --- | --- |
| Personal `~/` | `graphs`, `capsules`, `receipts`, `data`, `mailbox` |
| `~/mailbox/` | `inbox`, `sent`, `drafts`, `notifications`, `trash` |
| Administrator `@root/` | `operator-packages`, `capsules`, `root-packages`, `asset-plans` |

Use local pickers only for explicit transfers. Graphs, reader inputs,
capsules for execution, results and mail use personal paths. Administrators
select only the matching shared directory for library installation, capsule
extraction, updates and asset deployment. Enforce both extension and format
at the service. Authorize typed addresses identically. Return virtual paths.
Recheck the approved digest before committing installation or deployment.
No direct personal-to-shared transfer or installation from mail is permitted.

Support multiple selection, search, ordering, copy, cut, paste, move and rename.
Keep the source until paste succeeds. Refuse overwrites, stale edits and
recursive deletion. Require explicit removal. Only specialized operations
maintain mail, receipts and managed plans. Never use file operations to
export a plan, alter a receipt, forge a notice or edit an installed asset.

## Transfers and changes

Use explicit, bounded, dynamically scheduled parallel blocks. Pin source
identity and verify offsets, lengths and digests before publication. Stop
on disconnect. Resume only after rechecking identity, permissions, source
and verified blocks. Expire inactive temporary data within 24 hours.
Clean staging on cancellation or terminal failure. Recheck capacity, target
and integrity before atomic publication. Download with an authorized handle
as an uncached attachment. Clear personal data, command history and pending edits on account
change. Ignore delayed replies from the previous account.

Each creation identity shares storage bytes, upload and download bytes per
second, and upload and download bytes per calendar month across all clients.
Direction is relative to the client, including loopback. Use the configured
root time zone (UTC by default). Count payload bytes actually transferred,
including retries. Zero or missing limits mean unlimited. Accept nonnegative
whole numbers only. Serialize reservations across concurrent requests.
Charge shared storage and transfers to the root, record the acting identity
and apply root scheduling without touching individual transfer allowances.

Count each stored copy of personal files, mail, drafts, graph revisions,
bindings, capsules, receipts, records and results once. Internal copies
consume only additional storage. Exclude installed assets, locks and
temporary staging. Serialize admission and publication per account. A limit
reduction preserves data and allows removal, reads within transfer limits
and edits without growth. Reject growth above capacity. If an admitted job
cannot store its results, discard oversized output, retain a bounded failure
record and count it toward subsequent usage.

## Connections and records

Treat forwarding as external transport. Apply the connection protocol before
sending credentials or content. Never log passwords, tokens, private keys,
raw file contents or command text in shared logs or reviews. Render user
text inertly. Maintain trusted implementation checks. Root virtualization,
run and build sandboxes and an integrated offline file firewall remain future
work. Do not rely on them or authorize arbitrary untrusted execution.

## Continuing review

Review these controls before a release and whenever authorization, storage,
package handling, command access or network boundaries change. Recheck after a
reported incident or remediation. Test both supported operating systems. Cover
both roles and the ownership grant, two different accounts of the same role, account name reuse,
revocation, concurrent tabs, interrupted transfers, quota reduction, role changes,
offline maintenance and denied paths. Include real Studio interactions and
independent CLI, HTTP and MCP checks. Verify recovery preserves existing data.

Record the candidate identity, platforms, tested scope, results, omissions,
reviewer and outstanding findings as machine-readable evidence. Distinguish
passed, failed, blocked and untested cases. A digest verifies the text under
review. It does not authorize release or constitute a reviewer's signature.
Report any unresolved loss of isolation or data integrity before acceptance.
Review changes with the project owner under the transition rules in the
[protocol index](README.md).
