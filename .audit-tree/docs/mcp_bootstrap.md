# MCP bootstrap prompt

Operon's MCP server injects a compact operating guide into every client session.
The same text is served through three channels, so an agent that can only see one
of them still receives the tool inventory, the graph and delivery contracts, and
the known pitfalls before it calls a tool.

## Channels

| Channel | How a client gets it |
| --- | --- |
| `initialize` handshake | The server returns the guide in `instructions` (about 8 KB). Most MCP clients surface this automatically at connect time. |
| Prompt `bootstrap` | `prompts/get` with `name="bootstrap"`. Useful when a client discards `instructions` or when the operator wants to re-read it mid-session. |
| Resource `operon://bootstrap` | `resources/read` with `uri="operon://bootstrap"` (`text/markdown`). |

The canonical source is `operon/guides/bootstrap.md`; `operon/guidance.py` exposes it
as the `bootstrap` topic and `operon/mcp_server.py` registers the prompt and the
resource. `operon help bootstrap` prints the same Markdown.

## What it contains

1. Tool inventory grouped by purpose (status, assembly and validation, jobs,
   artifacts, library and environments, remote hosts, canvas, file helpers).
2. Graph contract: nested `source` node, `kind` instead of `type`, edge ids with
   camelCase `sourceHandle`/`targetHandle`, `input_count`, unique `params.output`,
   local inputs declared with `"location": {"kind": "local"}`.
3. Delivery contract: `graphs/`, `results/`, `tables/`, `figures/`, `evidence/`,
   `coverage.json`, `datasets.json`, `deliverables/`, and the receipt fields.
4. Verdict taxonomy with tolerances (`ok`, `algorithm_limit`, `defect`,
   `input_limited`) and the six failure classes.
5. Pitfalls learned from real runs: one in-flight job at a time, no bare job list,
   `operon_operator_describe` as the only source of truth for parameters, slow
   remote uploads, float32 storage in the engine, and platform-specific quoting.

## Refreshing the text

Edit `operon/guides/bootstrap.md`, then update the installed copy under
`<install>/runtime/python/Lib/site-packages/operon/guides/bootstrap.md` (and
`guidance.py`/`mcp_server.py` if the wiring changed). Each MCP session starts its
own server process, so a new session picks up the new text without restarting the
application.

## Client setup

See `prompt/MCP-CLIENT-SETUP.md` in the workspace for drop-in configuration
snippets for Claude Desktop, Claude Code, Cursor, Codex, VS Code and DSH.
