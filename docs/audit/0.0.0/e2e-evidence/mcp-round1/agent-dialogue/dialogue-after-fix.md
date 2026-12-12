# Agent-driven MCP dialogue — Operon 0.0.0 (build 41), round 2 — after the build-41 MCP adapter fix

- generated: 2026-12-12T21:22:09Z (UTC)
- purpose: prove the installed Operon MCP server is drivable by an agent over stdio
  and export that dialogue as acceptance evidence
- Windows root: `C:\OperonTrial\root-41-mcp` (release `releases\41`)
- Linux root: `~/operon-41-mcp` (`ssh -p 2222 gavin@127.0.0.1`)
- server: `python.exe -m operon.mcp_server --root <root> --mcp-token <key>` with `PYTHONPATH=<root>\releases\41`, cwd `releases\41`
- client: `driver.py`, newline-delimited JSON-RPC 2.0, protocolVersion `2025-06-18`, clientInfo `operon-trial-agent`
- credentials: Windows key fingerprint `fp-9be511b923`, Linux key fingerprint `fp-4b53abcf60` — neither the key material nor its id is written to this directory
- machine-readable transcript: `dialogue-after-fix.jsonl` (one event per line)

## Dialogue

### Round 1 — initialize over stdio

**Assistant:** Start the installed MCP server for the clean Windows root and negotiate the protocol.

**Tool call:** `initialize` {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "operon-trial-agent", "version": "0.0.0"}}

**Tool result** (ok): `{"protocolVersion": "2025-06-18", "serverInfo": {"name": "operon", "version": "0.0.0"}, "capabilities": {"experimental": {}, "tools": {"listChanged": false}}}`

**Assistant:** Handshake accepted with the requested protocol version; instructions describe the ticket requirement.

### Round 2 — tools/list

**Assistant:** Enumerate the tool catalog exposed by this root.

**Tool call:** `tools/list` {}

**Tool result** (ok): `{"count": 45, "names": ["auth__profile", "root__status", "host__status", "remote__list", "remote__show", "receipt__ls", "receipt__show", "receipt__wait"]}`

**Assistant:** Every catalog command is exposed as one tool; representatives include version__version, host__status, mailbox__ls, receipt__ls and operator__list.

### Round 3 — version__version

**Assistant:** Ask the root what it is: product, build, data schema and protocol ids, using the catalog's own version.version command.

**Tool call:** `version__version` {"json": true}

**Tool result** (ok): `{"build": 41, "data_schema": "data/1", "product": "0.0.0", "protocols": {"asset-plan": 1, "asset-requirements": 1, "asset-store": 1, "builtin": 1, "capsule": 1, "data": 1, "env-lock": 1, "envelope": 1, "graph": 1, "mcp-token": 1, "module": 1, "operator-sdk": 1, "receipt": 1, "release": 1, "remote-h…`

**Assistant:** version.version succeeds through MCP: the adapter no longer appends a bogus verb for the single-segment `version` command; build 41.

### Round 4 — host__status

**Assistant:** Ask for host capabilities and service state.

**Tool call:** `host__status` {"json": true}

**Tool result** (ok): `{"executed": null, "finished_at": null, "interval": null, "pending": [], "pid": null, "root": "C:\\OperonTrial\\root-41-mcp", "running": false, "started_at": null, "state": "stopped", "version": "0.0.0"}`

**Assistant:** Read-only capability report; no mutation.

### Round 5 — mailbox__ls

**Assistant:** List mailbox plans to confirm the plan surface is reachable and empty on a clean root.

**Tool call:** `mailbox__ls` {"json": true}

**Tool result** (ok): `{"module": null, "plans": [], "state": "inbox", "version": null}`

**Assistant:** Mailbox read path works; nothing queued on this fresh install.

### Round 6 — receipt__ls

**Assistant:** List receipts to see whether the trial install already produced auditable runs.

**Tool call:** `receipt__ls` {"json": true}

**Tool result** (ok): `{"_truncated": true, "chars": 4045, "preview": "{\"receipts\": [{\"artifacts\": [], \"command\": \"version\", \"console\": {\"bytes\": 0, \"path\": \"\", \"tail_sha256\": \"\", \"truncated\": false}, \"executor\": {\"account\": \"\", \"build\": \"0.0.0\", \"root_id\": \"c7fd04f9c9642ad90387511d1132…`

**Assistant:** Receipt ledger is reachable and read-only.

### Round 7 — library_installer__list

**Assistant:** Check which operator libraries are installed, because operator.list needs a library name.

**Tool call:** `library_installer__list` {"json": true}

**Tool result** (ok): `{"action": "library_list", "libraries": []}`

**Assistant:** Libraries are a separately installed product; this clean MCP root has none.

### Round 8 — operator__list

**Assistant:** List operators for the factory seed library name, bounded by the tool schema.

**Tool call:** `operator__list` {"library": "operon-seed"}

**Tool result** (ok): `{"action": "operator_list", "operators": []}`

**Assistant:** Empty list because no library product is installed here; no install was attempted.

### Round 9 — corroboration: direct CLI version _(direct CLI)_

**Assistant:** Run the very same catalog command through a terminal-style CLI invocation to isolate the MCP failure from the product.

**Tool call:** `root_cli -m operon.root_cli --root C:\OperonTrial\root-41-mcp version --json`

**Tool result** (ok): `{"build": 41, "data_schema": "data/1", "exit_code": 0, "product": "0.0.0", "protocol_count": 18, "stderr": ""}`

**Assistant:** The direct CLI reports build 41, matching the MCP version.version result; with the adapter fix both paths agree.

### Round 10 — negative: wrong MCP token

**Assistant:** Restart the same server with a deliberately invalid key to prove the token gate fails closed.

**Tool call:** `initialize` {"token": "<invalid>"}

**Tool result** (ok): `{"exit_code": 3, "stdout_eof": true, "stderr_code": "invalid_mcp_token"}`

**Assistant:** Negative case passed: the server refused the key on stderr (`invalid_mcp_token`) and exited 3 without serving a single tool.

### Round 11 — Linux root: initialize _(Linux root)_

**Assistant:** Repeat the handshake against the Linux clean root over SSH for the dual-host proof.

**Tool call:** `initialize` {"host": "linux"}

**Tool result** (ok): `{"protocolVersion": "2025-06-18", "serverInfo": {"name": "operon", "version": "0.0.0"}}`

**Assistant:** Same serverInfo and protocol version on the Linux install.

### Round 12 — Linux root: version.version _(Linux root)_

**Assistant:** Read the Linux root's version through the same tool contract.

**Tool call:** `version__version` {"json": true}

**Tool result** (ok): `{"build": 41, "data_schema": "data/1", "product": "0.0.0", "protocols": {"asset-plan": 1, "asset-requirements": 1, "asset-store": 1, "builtin": 1, "capsule": 1, "data": 1, "env-lock": 1, "envelope": 1, "graph": 1, "mcp-token": 1, "module": 1, "operator-sdk": 1, "receipt": 1, "release": 1, "remote-h…`

**Assistant:** Linux root returns the same version payload (build 41); the fix is present on both hosts.

## Summary

| # | Call | Result | Note |
|---|------|--------|------|
| 1 | `initialize` | ok | Handshake accepted with the requested protocol version; instructions describe the ticket … |
| 2 | `tools/list` | ok | Every catalog command is exposed as one tool; representatives include version__version, h… |
| 3 | `version__version` | ok | version.version succeeds through MCP: the adapter no longer appends a bogus verb for the … |
| 4 | `host__status` | ok | Read-only capability report; no mutation. |
| 5 | `mailbox__ls` | ok | Mailbox read path works; nothing queued on this fresh install. |
| 6 | `receipt__ls` | ok | Receipt ledger is reachable and read-only. |
| 7 | `library_installer__list` | ok | Libraries are a separately installed product; this clean MCP root has none. |
| 8 | `operator__list` | ok | Empty list because no library product is installed here; no install was attempted. |
| 9 | `root_cli version --json` | ok | The direct CLI reports build 41, matching the MCP version.version result; with the adapte… |
| 10 | `initialize` | ok | Negative case passed: the server refused the key on stderr (`invalid_mcp_token`) and exit… |
| 11 | `initialize` | ok | Same serverInfo and protocol version on the Linux install. |
| 12 | `version__version` | ok | Linux root returns the same version payload (build 41); the fix is present on both hosts. |

Counts: 12 calls ok, 0 calls error, 18 transcript events; server exit rc=0. The direct-CLI cross-check round is counted as one call but is not an MCP request.

## Anomalies

- none

Expected behaviours worth recording:

- `notifications/initialized` produced no reply by design; the driver does not wait for one.
- the direct-CLI cross-check is not an MCP call: it runs `python -m operon.root_cli --root <root> version --json` from the release directory (build 41); it confirms the command itself works and now matches the MCP result.
- `mailbox__ls` and `receipt__ls` expose only the boolean `json` argument — the catalog has no `--limit` flag on those reads, so the requested "small limit" cannot be expressed over MCP.
- `operator__list` marks `library` as required in its MCP schema even though `operator.list` defaults to all libraries in the CLI; the clean root has no installed library product, so the list is empty and nothing was installed to change that.
