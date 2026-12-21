# One-Process Gateway, Assets and the Canvas

Operon 1.0.0 build 55 ships three capabilities that this page explains in
operator terms: the single-process gateway (CLI + UI + MCP), the Assets page
that materialises a library's `asset-plan/1`, and the graph Canvas.

## 1. One process, three surfaces

```
operon host serve --host 127.0.0.1 --port 8775 --mcp-token <token>
```

`host serve` listens on one port and serves:

- `GET /` — the Studio shell (same origin as the API);
- `GET /api/*` — the Studio JSON API (`/api/status`, `/api/catalog`, ...);
- `POST /mcp` — the Model Context Protocol endpoint (JSON-RPC over HTTP,
  Streamable HTTP transport) using the same 46-tool catalog.

The MCP endpoint requires `Authorization: Bearer <token>`. MCP tokens are
issued with `operon mcp-token issue --account U --scope '*'`; the token used at
startup is the only one accepted by the endpoint in build 55 (re-issue the
token and restart, or start without `--mcp-token` and authenticate with the
token file). The `operon mcp serve` command remains the stdio transport for
local clients.

## 2. Assets: deploy a library's plan

A library ships `asset-plan/1` entries with downloadable sources (URLs, sha256
and size when known). The Assets page (`/#/assets`) and the CLI deploy them
into the store without hand-written paths:

```
operon elevated issue --purpose library-installer.deploy-assets --password-stdin
operon --ticket <token> --json library-installer deploy-assets --library operon-seed
```

Flags: `--dry-run` (probe sources, no download), `--budget-bytes N` (stop when
the declared total would exceed N), `--store DIR`, `--mode auto|link|copy`,
`--allow-unverified` (sources without sha256; the observed digest is recorded).
Every downloaded entry reports `recorded_sha256`, so unverified payloads are
traceable after the fact.

Source selection: when an entry lists several URLs, Operon probes each one and
starts with the fastest reachable mirror, falling back to the next on failure.
The plan may omit sha256/size entirely; the downloader records the observed
digest and streams unknown-size payloads.

## 3. Canvas

`/#/canvas` is the graph editor: add operator nodes, connect outputs to inputs,
edit parameters as JSON in the inspector, run **Auto layout** for a layered
layout, undo/redo, and **Save** to create an immutable graph revision. Node
positions are stored in the graph document's `layout.nodes` map, so a saved
layout is restored on open; the runtime and capsule builder ignore layout.
