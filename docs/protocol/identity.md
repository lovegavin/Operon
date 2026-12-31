# OperonSI identity protocol

An account belongs to one root. Match the verified root, account name and
account creation identity. A username alone cannot establish ownership.
Recreating a deleted name creates a new identity. A change of password
invalidates the old login credentials and saved remote sessions.

## Authority

Every new account begins as `user`. The only other role is `admin`. Exactly
one administrator has the ownership grant on a claimed root. Use a one-time local authorization to promote the first ordinary account
and confer ownership. The operating system user
controls installation and the instance lifecycle without implicit access to
application data. Application credentials cannot uninstall the root.

| Authority | Permitted operations |
| --- | --- |
| Every active account | Its private workspace, graphs, runs, results, mail, settings, credentials, personal usage and service status |
| Administrators | Manage ordinary users, their limits, resets and removal. Manage shared materials, review submissions, manage libraries and apply verified updates |
| Administrator holding ownership | Additionally manage administrator accounts and limits, promote users, demote administrators and transfer ownership |

Transfer ownership atomically to an active administrator. Reject disabling,
removing or demoting the holder until transfer succeeds. A change of role
preserves private data. Revoked rights are lost immediately. Neither
administrator authority nor ownership grants access to someone else's files.
Confirm sensitive management operations, including limit changes, with
the acting administrator's own password. Restrict usage and management
responses to the required identity, status, usage and limit fields.

Every account may change its own password. Resolve the account on the serving root at request and commit time,
including queued work. A client, credential, confirmation or approval can
only narrow authority. Keep private appearance, language, initial page and
credential selections per creation identity. Check initial page permissions.
Store credentials separately. Issue independently revocable, named API and
MCP credentials with explicit scopes and expiration. Default to limited
access. Explicit `@all` follows current permissions. No restricted credential
can issue a broader one. Follow [connection](remote-connection.md) and
[security](security.md) checks on every surface.

## Mail and adoption

Deliver standard MIME messages as `.eml` inside the same root. Authenticate
the sender, actual credential and recipients by creation identity. Snapshot
the text and permitted personal attachments on send. Maintain drafts, sent,
inbox, notifications and trash independently. Imported headers confer no
identity. Only the service creates notices and review records. Warn before
sending capsules containing private inputs or redistributable source.
Receiving a file never authorizes forwarding, installation or execution.

An account may verify and bind its external mailbox. For incoming mail
send only the sender's identity and the fact of receipt. Exclude the
subject, body, attachment names, files and links. Monitor delivery capability
for permitted domains, record actual failures and bounces, and distinguish
delivery attempts from reading. Do not impose personal notification quotas.
External delivery failure cannot affect internal mail.

Users may submit capsules and operator packages to administrators by mail.
Review the exact attachment snapshot before adopting it to the corresponding
shared directory. Record reviewer, source, content digest and decision.
Rejection writes no shared material. Review never installs a package.

## Local instance control

Start and stop are distinct from installation, update, uninstall, account
sign-out and closing a client. Start and stop apply to the entire process
described by the [remote connection protocol](remote-connection.md).
Verify the local account and password against the selected installation
even when the server is offline. Only active, unlocked `admin`
accounts can start or stop it. Neither a saved role string, a remote role,
a Studio or URL CLI session, an API key nor an MCP credential including `@all` is sufficient.
All roles may inspect service status. A status query must not start a
service or expose credentials.

Complete the local bootstrap before starting an unclaimed root. Missing
or unreadable account data must not allow unauthenticated startup or
shutdown. Any approval passed between local processes is single-use,
expires, is tied to the account creation identity and operation and must
be checked again by the receiving process. A stop approval is additionally
bound to the exact running instance. Never accept a PID or a stop file
alone as approval. An OS-level process kill cannot be governed by an
application role.

## Scheduled root removal

Only the local system user responsible for the installation may schedule,
inspect or cancel its removal with `uninstall.sh` or `uninstall.cmd`. Use
the installation containing the tool. Require explicit confirmation of its
identity and permanent data loss when scheduling. No application role,
approval vote, remote command, API or MCP credential can perform this action.
Do not modify client trust settings.

Notify all accounts through their personal mailboxes and show the pending
deadline. Keep the service available during the 60-day notice period.
Persist one deadline in UTC across restarts. Repeating the request cannot
move the deadline. The initiating system user may cancel before removal
begins. Notify accounts of cancellation. Do not require another approval.

At or after the deadline verify the same request, system user and original
installation again. Stop accepting new work, drain active work and acquire
the service lock before removal. Never force-kill a process. Recover missed
deadlines after downtime. Only remove the verified installation and its
own workspace. Never follow aliases, remove another installation or delete
unrelated files. A stale scheduled action has no authority.

## Root updates

Only administrators can apply a verified portable update selected from
`@root/root-packages/`. Use a staged `.zip` or `.tar.gz` and never a personal
file, a client path or a URL. Only a strictly greater three-component product
version qualifies. Build numbers cannot confer eligibility.

Show the package origin and digest before confirmation. Verify the
confirmed bytes and authority again before switching. Switch in place
only after the new service is healthy on the same root. Keep the serving
process, listener, workspace, sessions, in-flight requests and running
computations intact. A failed preparation leaves the current service active.
