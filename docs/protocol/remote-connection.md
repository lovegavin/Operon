# OperonSI remote connection protocol

## One serving root

A root owns a single HTTPS service URL and one listening port. Route Studio,
the HTTP API, MCP at `/mcp` and file transfers by path. Separate transfer
scheduling from interactive requests. Share the same account, canvas,
catalog, workspace and run state across simultaneous clients. No client
keeps the service alive or implicitly authenticates another.

| Client | Authentication |
| --- | --- |
| Studio | Account login and private browser session |
| Product CLI | Account login at the selected URL |
| HTTP API | Individually issued personal API credential |
| MCP | Individually issued personal MCP credential |

Users can sign in through Studio or the CLI and issue named credentials for
programs and local agents. Enforce purpose, expiry, revocation and scopes
independently on each call. Keep the UI session separate from API tokens.
Login, bootstrap and local service control have their own limited scope.
No client needs a local root for application work. The CLI may open local
user files only for explicit uploads and downloads. To exchange files
between roots the client downloads and then uploads under separate logins.
Do not connect roots to delegate computations or manage remote accounts.

Use the [graph protocol](graph.md) for concurrent edits and the
[run protocol](capsule-run.md) for durable submissions. Loss of transport
interrupts transfers. It never cancels an accepted computation. Reconcile
an interrupted submission using its original request identity before retry.
Losing power or stopping the execution process can interrupt computation.

## Local service control

The installation supplies `service.cmd` on Windows and `service.sh` on
Linux. Run the script from the installation whose workspace is to be
controlled. It uses that installation's embedded Python. The same actions
apply to the single listener. Both `start` and `stop` require a fresh check
of an active, unlocked local administrator under the [identity
protocol](identity.md). The foreground entry `host serve` has the same
startup check. Promote the first ordinary account locally before the first start.
Prompt without echoing the password. For unattended input use `--user NAME
--password-stdin` and a protected pipe. Do not supply a password on the
command line. A start or stop request is local to the installation. Never
accept one via a browser or CLI session, API key or MCP key.

| Action | Meaning |
| --- | --- |
| `start` | Start the root in the background without opening a browser. Report readiness only after the bind succeeds. Accept the deployment options of `host serve`. |
| `status` or no argument | Report the state without starting a root. When ready, report the active process and its service URL. |
| `stop` | Request normal shutdown of this instance, stop taking work and allow active work to drain. Report incomplete shutdown on timeout. Do not force-kill the process. |

A root holds an exclusive operating-system lock on its data directory
through startup, hot updates, draining and shutdown. Direct `host serve`,
a desktop launch and the background scripts obey the same lock. Repeating
`start` on a running root reports the current instance and never replaces
its configuration. A second foreground server for that root must fail even
if given a different port. Repeating `stop` on an inactive root is harmless.
Bind each stop request to one service generation. Never terminate a process
by a stale PID, a process name or a matching port. Operating-system access to the installation alone grants no application
role. System shutdown and forced process termination are outside OperonSI's
authorization boundary. Do not publish a shutdown API, an extra listener or remote host lifecycle controls.

The default port is 8765. Separate installations with distinct data
and ports may coexist. A background process does not imply automated
startup after a reboot. A job manager may end processes on logout.

## Studio on a server

At normal start detect active private LAN addresses on the server, prefer
the primary route and serve the same instance on those interfaces and
loopback using one port. Report the actual LAN URL. Never use wildcard
or public addresses automatically. If no LAN address is available, clearly
report local-only service. Network policy and host firewall settings remain
under the system operator's control. Use an explicit `--host` to select
a specific bind. A wildcard requires an explicit reachable HTTPS origin
and a matching supplied server certificate and key.

Use `--port` before `OPERONSI_STUDIO_PORT` before the default. Reject
zero, invalid and busy ports. Changing the bind requires a restart after
draining work. Status shows the actual service and the separately configured
client-facing URL consistently in authenticated Studio, CLI, API and MCP
status responses. Never infer a trusted origin from request headers.
Public host configuration can supply a DNS name or IP. An explicit public
URL takes precedence. Preserve the externally routed origin and path
when deriving the MCP endpoint. Forwarding must reach the same root over
HTTPS and confers no local privileges. Never allocate a port per client.

## HTTPS and first use

Require HTTPS even locally. Do not start a plaintext service, accept a
plaintext client URL or fall back to HTTP. Verify the chain and address
before sending credentials. Keep the Streamable HTTP transport for MCP.
Allow administrators to supply their own certificate chain and matching
private key together. Keep their material separate from automatic issuance.

Otherwise create one private signing authority for this installation after
local authorization. Issue a server certificate for its selected LAN IP
addresses and local use. Reuse the same authority across restarts, address
changes, service certificate renewal and program updates. Check addresses
at startup and renew the server certificate before expiry. Never silently
replace damaged or expired authority material. Protect both private keys
outside all workspaces. Do not distribute them with an installation or
expose them to application clients.

Make only the public trust certificate available for local distribution as
`OperonSI-Trust.cer`. Display its SHA-256 fingerprint over the DER certificate
for independent verification. Require explicit user consent for trust on
each client. Support a verified public certificate file for the CLI without
changing system trust. An independently configured client may need the
same certificate in its own trust settings.

Use the [security protocol](security.md) for all file selections. Binding
a reader input selects the exact permitted personal file. Do not transfer
its contents to the client or accept pasted data. Show and enforce each
port's allowed extensions for typed paths and directory browsing. TSV
selection imposes no column limit.
